from __future__ import annotations

import re

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app.api import auth, deployments, domains, github, metrics, projects
from app.core.config import get_settings
from app.core.database import get_db
from app.models import Project, RuntimeInstance

settings = get_settings()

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
