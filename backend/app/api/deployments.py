from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_owned_deployment, get_owned_project
from app.core.database import SessionLocal, get_db
from app.core.security import decrypt_secret, redact_secrets
from app.models import Deployment, DeploymentLog, Domain, EnvironmentVariable, Project, RepairAttempt, RuntimeInstance, User
from app.schemas.api import DeploymentDetailOut, DeploymentOut
from app.services.audit import record_audit
from app.services.pipeline import run_deployment_pipeline
from app.services.proxy_sync import remove_proxy_route, sync_proxy_route
from app.services.quotas import enforce_deployment_rate_limit
from app.services.runtime import find_free_port, is_runtime_alive, start_runtime_process, stop_runtime_process, verify_http_health
from app.services.storage import get_artifacts_dir

router = APIRouter(tags=["deployments"])


@router.get("/api/projects/{project_id}/deployments", response_model=list[DeploymentOut])
def list_deployments(
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
):
    return (
        db.query(Deployment)
        .filter(Deployment.project_id == project.id)
        .order_by(Deployment.version.desc())
        .all()
    )


@router.post("/api/projects/{project_id}/deployments", response_model=DeploymentOut, status_code=status.HTTP_201_CREATED)
def trigger_deployment(
    request: Request,
    background_tasks: BackgroundTasks,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    enforce_deployment_rate_limit(db, current_user.id)
    latest = (
        db.query(Deployment)
        .filter(Deployment.project_id == project.id)
        .order_by(Deployment.version.desc())
        .first()
    )
    next_version = (latest.version + 1) if latest else 1

    deployment = Deployment(
        project_id=project.id,
        version=next_version,
        status="QUEUED",
        verification_stage="PENDING",
        started_at=datetime.now(timezone.utc),
    )
    db.add(deployment)
    db.flush()

    project.status = "QUEUED"
    db.add(
        DeploymentLog(
            deployment_id=deployment.id,
            stream="build",
            level="info",
            message=redact_secrets(f"Deployment v{next_version} queued for {project.name} ({project.slug})."),
        )
    )
    record_audit(
        db,
        action="deployment.trigger",
        resource_type="deployment",
        resource_id=deployment.id,
        user_id=current_user.id,
        metadata={"project_id": project.id, "version": next_version},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(deployment)

    background_tasks.add_task(run_deployment_pipeline, deployment.id)
    return deployment


@router.get("/api/deployments/{deployment_id}", response_model=DeploymentDetailOut)
def get_deployment_detail(deployment: Deployment = Depends(get_owned_deployment)):
    return deployment


@router.get("/api/deployments/{deployment_id}/logs/stream")
async def stream_deployment_logs(
    deployment: Deployment = Depends(get_owned_deployment),
):
    """Stream deployment logs and status transitions over Server-Sent Events (SSE)."""
    deployment_id = deployment.id

    async def event_generator():
        seen_ids: set[str] = set()
        while True:
            with SessionLocal() as db:
                dep = db.query(Deployment).filter(Deployment.id == deployment_id).first()
                logs = (
                    db.query(DeploymentLog)
                    .filter(DeploymentLog.deployment_id == deployment_id)
                    .order_by(DeploymentLog.created_at.asc())
                    .all()
                )
                for log in logs:
                    if log.id not in seen_ids:
                        seen_ids.add(log.id)
                        payload = json.dumps({
                            "id": log.id,
                            "stream": log.stream,
                            "level": log.level,
                            "message": log.message,
                        })
                        yield f"event: log\ndata: {payload}\n\n"

                if dep and dep.status in {"LIVE", "FAILED", "CANCELLED"}:
                    yield f"event: done\ndata: {json.dumps({'status': dep.status})}\n\n"
                    break
            await asyncio.sleep(0.5)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.post("/api/deployments/{deployment_id}/cancel", response_model=DeploymentOut)
def cancel_deployment(
    deployment: Deployment = Depends(get_owned_deployment),
    db: Session = Depends(get_db),
):
    if deployment.status in {"LIVE", "FAILED", "CANCELLED"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Deployment is already finalized")
    deployment.status = "CANCELLED"
    deployment.finished_at = datetime.now(timezone.utc)
    db.add(
        DeploymentLog(
            deployment_id=deployment.id,
            stream="build",
            level="warn",
            message="Deployment cancelled by user.",
        )
    )
    db.commit()
    db.refresh(deployment)
    return deployment


@router.post("/api/deployments/{deployment_id}/rollback", response_model=DeploymentOut)
def rollback_deployment(
    request: Request,
    deployment: Deployment = Depends(get_owned_deployment),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not deployment.image_digest:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot rollback to a deployment without a verified immutable image digest.",
        )
    project = db.query(Project).filter(Project.id == deployment.project_id).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    project.active_deployment_id = deployment.id
    project.status = "LIVE"
    deployment.status = "LIVE"
    record_audit(
        db,
        action="deployment.rollback",
        resource_type="deployment",
        resource_id=deployment.id,
        user_id=current_user.id,
        metadata={"project_id": project.id, "image_digest": deployment.image_digest},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(deployment)
    return deployment


@router.post("/api/projects/{project_id}/stop")
def stop_project_runtime(
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
):
    instances = (
        db.query(RuntimeInstance)
        .filter(RuntimeInstance.project_id == project.id, RuntimeInstance.status == "RUNNING")
        .all()
    )
    for inst in instances:
        stop_runtime_process(inst.id)
        inst.status = "STOPPED"
    for dom in db.query(Domain).filter(Domain.project_id == project.id).all():
        remove_proxy_route(dom.hostname)
    project.status = "STOPPED"
    db.commit()
    return {"status": "stopped", "stopped_instances": len(instances)}


@router.post("/api/projects/{project_id}/start")
def start_project_runtime(
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
):
    """Start (or wake) the active verified deployment without rebuilding."""
    if not project.active_deployment_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No verified deployment to start")
    dep = db.query(Deployment).filter(Deployment.id == project.active_deployment_id).first()
    if not dep or not dep.image_digest or not project.start_command:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Active deployment has no runnable artifact")

    artifact_dir = get_artifacts_dir() / dep.image_digest.replace("sha256:", "")
    if not artifact_dir.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact directory missing; please redeploy")

    existing = (
        db.query(RuntimeInstance)
        .filter(RuntimeInstance.deployment_id == dep.id, RuntimeInstance.status == "RUNNING")
        .first()
    )
    if existing and is_runtime_alive(existing.id):
        project.status = "LIVE"
        db.commit()
        return {"status": "live", "port": existing.internal_port}

    env_rows = db.query(EnvironmentVariable).filter(EnvironmentVariable.project_id == project.id).all()
    runtime_env = {r.key: decrypt_secret(r.encrypted_value, r.nonce) for r in env_rows if r.scope != "build"}

    port = find_free_port()
    start_cmd = project.start_command.replace("$PORT", str(port)).replace("${PORT}", str(port))
    inst = RuntimeInstance(
        deployment_id=dep.id,
        project_id=project.id,
        sandbox_id=f"rt-{dep.id[:8]}",
        internal_host="127.0.0.1",
        internal_port=port,
        status="STARTING",
    )
    db.add(inst)
    db.commit()

    proc = start_runtime_process(inst.id, start_cmd, artifact_dir, port, runtime_env)
    ok, msg = verify_http_health(port, proc, timeout_seconds=10.0)
    if not ok:
        stop_runtime_process(inst.id)
        inst.status = "CRASHED"
        db.commit()
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=msg)

    inst.status = "RUNNING"
    project.status = "LIVE"
    for dom in db.query(Domain).filter(Domain.project_id == project.id).all():
        sync_proxy_route(dom.hostname, inst.internal_host, inst.internal_port)
    db.commit()
    return {"status": "live", "port": port}


@router.post("/api/projects/{project_id}/suspend")
def suspend_project(
    request: Request,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Emergency kill-switch: stop all runtime instances and remove *.opryn.dev proxy routes."""
    instances = (
        db.query(RuntimeInstance)
        .filter(RuntimeInstance.project_id == project.id, RuntimeInstance.status == "RUNNING")
        .all()
    )
    for inst in instances:
        stop_runtime_process(inst.id)
        inst.status = "STOPPED"
    for dom in db.query(Domain).filter(Domain.project_id == project.id).all():
        remove_proxy_route(dom.hostname)
    project.status = "SUSPENDED"
    record_audit(
        db,
        action="project.suspend",
        resource_type="project",
        resource_id=project.id,
        user_id=current_user.id,
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"status": "suspended", "stopped_instances": len(instances)}


@router.post("/api/deployments/{deployment_id}/repairs/{repair_id}/approve", response_model=DeploymentOut)
def approve_repair(
    deployment: Deployment = Depends(get_owned_deployment),
    repair_id: str = "",
    db: Session = Depends(get_db),
):
    ra = (
        db.query(RepairAttempt)
        .filter(RepairAttempt.id == repair_id, RepairAttempt.deployment_id == deployment.id)
        .first()
    )
    if not ra:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repair attempt not found")
    ra.status = "APPROVED"
    for patch in ra.patches:
        patch.approved = True
    db.commit()
    db.refresh(deployment)
    return deployment
