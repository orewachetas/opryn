from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_owned_deployment, get_owned_project
from app.core.database import get_db
from app.core.security import redact_secrets
from app.models import Deployment, DeploymentLog, Project, User
from app.schemas.api import DeploymentDetailOut, DeploymentOut
from app.services.audit import record_audit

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
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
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
    return deployment


@router.get("/api/deployments/{deployment_id}", response_model=DeploymentDetailOut)
def get_deployment_detail(deployment: Deployment = Depends(get_owned_deployment)):
    return deployment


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
