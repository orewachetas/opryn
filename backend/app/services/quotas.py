from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Deployment, Project


def enforce_project_quota(db: Session, user_id: str) -> None:
    limit = get_settings().max_projects_per_user
    count = db.query(Project).filter(Project.owner_id == user_id).count()
    if count >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Project quota exceeded (max {limit} projects per account).",
        )


def enforce_deployment_rate_limit(db: Session, user_id: str) -> None:
    limit = get_settings().max_deployments_per_hour
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    count = (
        db.query(Deployment)
        .join(Project, Deployment.project_id == Project.id)
        .filter(Project.owner_id == user_id, Deployment.created_at >= since)
        .count()
    )
    if count >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Deployment rate limit exceeded (max {limit} deployments per hour).",
        )
