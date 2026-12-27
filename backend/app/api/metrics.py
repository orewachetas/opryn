from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import Deployment, Project, RepairAttempt, RuntimeInstance

router = APIRouter(tags=["observability"])


@router.get("/api/metrics")
def prometheus_metrics(db: Session = Depends(get_db)):
    """Expose Prometheus-compatible platform metrics."""
    total_projects = db.query(Project).count()
    total_deployments = db.query(Deployment).count()
    live_deployments = db.query(Deployment).filter(Deployment.status == "LIVE").count()
    failed_deployments = db.query(Deployment).filter(Deployment.status == "FAILED").count()
    total_repairs = db.query(RepairAttempt).count()
    resolved_repairs = db.query(RepairAttempt).filter(RepairAttempt.verification_result == "RESOLVED").count()
    running_instances = db.query(RuntimeInstance).filter(RuntimeInstance.status == "RUNNING").count()

    lines = [
        "# HELP opryn_projects_total Total registered projects",
        "# TYPE opryn_projects_total counter",
        f"opryn_projects_total {total_projects}",
        "# HELP opryn_deployments_total Total deployments triggered",
        "# TYPE opryn_deployments_total counter",
        f"opryn_deployments_total {total_deployments}",
        "# HELP opryn_deployments_live Currently live deployments",
        "# TYPE opryn_deployments_live gauge",
        f"opryn_deployments_live {live_deployments}",
        "# HELP opryn_deployments_failed Failed deployments",
        "# TYPE opryn_deployments_failed counter",
        f"opryn_deployments_failed {failed_deployments}",
        "# HELP opryn_repairs_total Total autonomous repair attempts",
        "# TYPE opryn_repairs_total counter",
        f"opryn_repairs_total {total_repairs}",
        "# HELP opryn_repairs_resolved Successful autonomous repairs",
        "# TYPE opryn_repairs_resolved counter",
        f"opryn_repairs_resolved {resolved_repairs}",
        "# HELP opryn_runtime_instances_running Active runtime instances",
        "# TYPE opryn_runtime_instances_running gauge",
        f"opryn_runtime_instances_running {running_instances}",
    ]
    return Response(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")
