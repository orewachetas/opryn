from __future__ import annotations

from pathlib import Path
import re

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app.api import auth, deployments, domains, github, metrics, projects
from app.core.config import get_settings
from app.core.database import Base, SessionLocal, engine, get_db
from app.core.security import decrypt_secret
from app.models import Deployment, EnvironmentVariable, Project, RuntimeInstance
from app.services.runtime import find_free_port, start_runtime_process, stop_runtime_process, verify_http_health
from app.services.storage import get_artifacts_dir

settings = get_settings()
Base.metadata.create_all(bind=engine)

app = FastAPI(
    title=settings.app_name,
    version="0.3.0",
    docs_url="/api/docs" if settings.environment == "development" else None,
    redoc_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(projects.router)
app.include_router(deployments.router)
app.include_router(domains.router)
app.include_router(github.router)
app.include_router(metrics.router)


@app.middleware("http")
async def subdomain_preview_middleware(request: Request, call_next):
    """Route <slug>.localhost (or <slug>.opryn.dev) directly to the live runtime instance."""
    host_header = request.headers.get("host", "").split(":")[0].lower()
    base_domain = settings.opryn_base_domain.lower()
    slug: str | None = None
    if host_header.endswith(".localhost") and host_header != "localhost":
        slug = host_header[: -len(".localhost")]
    elif host_header.endswith(f".{base_domain}") and host_header not in {base_domain, f"api.{base_domain}"}:
        slug = host_header[: -(len(base_domain) + 1)]

    if slug:
        db_gen = app.dependency_overrides.get(get_db, get_db)()
        db = next(db_gen)
        try:
            project = db.query(Project).filter(Project.slug == slug).first()
            if not project or not project.active_deployment_id:
                return Response(content="No live deployment for this project", status_code=404)
            instance = (
                db.query(RuntimeInstance)
                .filter(
                    RuntimeInstance.deployment_id == project.active_deployment_id,
                    RuntimeInstance.status == "RUNNING",
                )
                .first()
            )
            if not instance:
                return Response(content="Runtime instance is not running", status_code=503)
            async def _forward(inst: RuntimeInstance) -> Response:
                target_url = f"http://{inst.internal_host}:{inst.internal_port}{request.url.path}"
                if request.url.query:
                    target_url = f"{target_url}?{request.url.query}"
                body = await request.body()
                hop_by_hop = {"host", "content-length", "connection", "keep-alive", "transfer-encoding"}
                fwd_headers = {k: v for k, v in request.headers.items() if k.lower() not in hop_by_hop}
                async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
                    upstream = await client.request(
                        request.method,
                        target_url,
                        content=body if body else None,
                        headers=fwd_headers,
                    )
                resp_hop = {"content-length", "transfer-encoding", "content-encoding", "connection"}
                resp_headers = [(k, v) for k, v in upstream.headers.multi_items() if k.lower() not in resp_hop]
                out = Response(
                    content=upstream.content,
                    status_code=upstream.status_code,
                    media_type=upstream.headers.get("content-type"),
                )
                for k, v in resp_headers:
                    if k.lower() != "content-type":
                        out.headers.append(k, v)
                return out

            try:
                return await _forward(instance)
            except httpx.ConnectError:
                # Auto-wake the verified artifact if the local runtime process stopped
                dep = db.query(Deployment).filter(Deployment.id == project.active_deployment_id).first()
                if not dep or not dep.image_digest or not project.start_command:
                    return Response(content="Runtime process is offline and cannot auto-restart.", status_code=502)
                artifact_dir = get_artifacts_dir() / dep.image_digest.replace("sha256:", "")
                if not artifact_dir.exists():
                    return Response(content="Artifact missing; please redeploy.", status_code=502)
                instance.status = "STOPPED"
                env_rows = db.query(EnvironmentVariable).filter(EnvironmentVariable.project_id == project.id).all()
                runtime_env = {r.key: decrypt_secret(r.encrypted_value, r.nonce) for r in env_rows if r.scope != "build"}
                port = find_free_port()
                start_cmd = project.start_command.replace("$PORT", str(port)).replace("${PORT}", str(port))
                new_inst = RuntimeInstance(
                    deployment_id=dep.id,
                    project_id=project.id,
                    sandbox_id=f"rt-{dep.id[:8]}",
                    internal_host="127.0.0.1",
                    internal_port=port,
                    status="STARTING",
                )
                db.add(new_inst)
                db.commit()
                proc = start_runtime_process(new_inst.id, start_cmd, artifact_dir, port, runtime_env)
                ok, msg = verify_http_health(port, proc, timeout_seconds=10.0)
                if not ok:
                    stop_runtime_process(new_inst.id)
                    new_inst.status = "CRASHED"
                    db.commit()
                    return Response(content=f"Failed to wake runtime: {msg}", status_code=502)
                new_inst.status = "RUNNING"
                db.commit()
                return await _forward(new_inst)
            except httpx.HTTPError as exc:
                return Response(content=f"Upstream error: {exc}", status_code=502)
        finally:
            try:
                next(db_gen)
            except StopIteration:
                pass

    return await call_next(request)


@app.get("/health")
def health():
    return {"status": "ok", "service": "opryn-control-plane"}


@app.api_route("/preview/{slug}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@app.api_route("/preview/{slug}/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def preview_proxy(slug: str, request: Request, path: str = "", db: Session = Depends(get_db)):
    """Local development reverse proxy forwarding /preview/<slug>/* to the live runtime port."""
    project = db.query(Project).filter(Project.slug == slug).first()
    if not project or not project.active_deployment_id:
        raise HTTPException(status_code=404, detail="No live deployment for this project")

    instance = (
        db.query(RuntimeInstance)
        .filter(
            RuntimeInstance.deployment_id == project.active_deployment_id,
            RuntimeInstance.status == "RUNNING",
        )
        .first()
    )
    if not instance:
        raise HTTPException(status_code=503, detail="Runtime instance is not running")

    target_url = f"http://{instance.internal_host}:{instance.internal_port}/{path}"
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"

    body = await request.body()
    hop_by_hop = {"host", "content-length", "connection", "keep-alive", "transfer-encoding"}
    fwd_headers = {k: v for k, v in request.headers.items() if k.lower() not in hop_by_hop}
    async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
        upstream = await client.request(
            request.method,
            target_url,
            content=body if body else None,
            headers=fwd_headers,
        )
    content = upstream.content
    ctype = upstream.headers.get("content-type", "")
    if "text/html" in ctype.lower():
        html = content.decode("utf-8", errors="ignore")
        html = re.sub(
            r'((?:src|href)=["\'])/(?!/)',
            rf'\1/preview/{slug}/',
            html,
        )
        content = html.encode("utf-8")
    return Response(content=content, status_code=upstream.status_code, media_type=ctype or None)


# Serve built React frontend (dist/) when present on the server (single-origin production mode)
_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "dist"
if not _FRONTEND_DIST.is_dir():
    _FRONTEND_DIST = Path(__file__).resolve().parents[1] / "dist"

if _FRONTEND_DIST.is_dir():
    _assets_dir = _FRONTEND_DIST / "assets"
    if _assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(_assets_dir)), name="frontend-assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        candidate = (_FRONTEND_DIST / full_path).resolve()
        if full_path and str(candidate).startswith(str(_FRONTEND_DIST.resolve())) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_FRONTEND_DIST / "index.html")
