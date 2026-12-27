from __future__ import annotations

import io
import shutil
import tempfile
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_owned_project
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import encrypt_secret, mask_secret, decrypt_secret
from app.models import (
    Domain,
    EnvironmentVariable,
    GitHubRepository,
    Organization,
    OrganizationMembership,
    Project,
    User,
)
from app.schemas.api import (
    AnalysisResultOut,
    EnvVarOut,
    EnvVarUpsertRequest,
    ProjectCreateRequest,
    ProjectOut,
    ProjectUpdateRequest,
)
from app.services.analyzer import analyze_workspace
from app.services.audit import record_audit
from app.services.domains import allocate_unique_subdomain, build_hostname, validate_subdomain

router = APIRouter(prefix="/api/projects", tags=["projects"])


def _to_project_out(project: Project) -> ProjectOut:
    primary_domain = next((d for d in project.domains if d.is_primary), project.domains[0] if project.domains else None)
    latest_dep = project.deployments[0] if project.deployments else None
    return ProjectOut(
        id=project.id,
        name=project.name,
        slug=project.slug,
        source_type=project.source_type,
        runtime=project.runtime,
        framework=project.framework,
        package_manager=project.package_manager,
        build_command=project.build_command,
        start_command=project.start_command,
        port=project.port,
        status=project.status,
        url=f"https://{primary_domain.hostname}" if primary_domain else None,
        last_deployment=latest_dep.created_at if latest_dep else None,
        created_at=project.created_at,
    )


def _get_user_org_id(db: Session, user: User) -> str:
    membership = db.query(OrganizationMembership).filter(OrganizationMembership.user_id == user.id).first()
    if membership:
        return membership.organization_id
    org = Organization(name=f"{user.username}'s Workspace", slug=f"ws-{user.id[:8]}", owner_id=user.id)
    db.add(org)
    db.flush()
    db.add(OrganizationMembership(organization_id=org.id, user_id=user.id, role="owner"))
    return org.id


@router.get("", response_model=list[ProjectOut])
def list_projects(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    projects = (
        db.query(Project)
        .filter(Project.owner_id == current_user.id)
        .order_by(Project.created_at.desc())
        .all()
    )
    return [_to_project_out(p) for p in projects]


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    org_id = _get_user_org_id(db, current_user)

    if payload.subdomain:
        valid, reason = validate_subdomain(payload.subdomain)
        if not valid:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)
        if db.query(Domain).filter(Domain.subdomain == payload.subdomain).first() is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Subdomain is already taken.")
        subdomain = payload.subdomain
    else:
        subdomain = allocate_unique_subdomain(db, payload.name)

    project = Project(
        organization_id=org_id,
        owner_id=current_user.id,
        name=payload.name,
        slug=subdomain,
        source_type=payload.source_type,
        runtime=payload.runtime,
        framework=payload.framework,
        package_manager=payload.package_manager,
        build_command=payload.build_command,
        start_command=payload.start_command,
        port=payload.port,
        root_directory=payload.root_directory,
        status="QUEUED",
    )
    db.add(project)
    db.flush()

    if payload.source_type == "github" and payload.repo_full_name:
        db.add(
            GitHubRepository(
                project_id=project.id,
                repo_full_name=payload.repo_full_name,
                default_branch=payload.branch,
                selected_branch=payload.branch,
            )
        )

    db.add(
        Domain(
            project_id=project.id,
            subdomain=subdomain,
            hostname=build_hostname(subdomain),
            is_primary=True,
            tls_status="PENDING",
            verified=False,
        )
    )
    record_audit(
        db,
        action="project.create",
        resource_type="project",
        resource_id=project.id,
        user_id=current_user.id,
        organization_id=org_id,
        metadata={"slug": subdomain, "source_type": payload.source_type},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(project)
    return _to_project_out(project)


@router.post("/analyze-zip", response_model=AnalysisResultOut)
async def analyze_zip_upload(
    file: UploadFile = File(...),
    _current_user: User = Depends(get_current_user),
):
    """Safely extract an uploaded ZIP archive into a temp workspace and analyze its stack."""
    settings = get_settings()
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only .zip archives are supported")

    raw = await file.read()
    if len(raw) > settings.max_zip_bytes:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="ZIP archive exceeds 50MB limit")

    tmp_dir = Path(tempfile.mkdtemp(prefix="opryn_analyze_"))
    try:
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw))
        except zipfile.BadZipFile as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid ZIP archive") from exc

        total_uncompressed = 0
        with zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                total_uncompressed += info.file_size
                if total_uncompressed > settings.max_zip_bytes * 4:
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Archive expands beyond safe limit")
                # Zip-slip protection
                target = (tmp_dir / info.filename).resolve()
                if not str(target).startswith(str(tmp_dir.resolve())):
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsafe path in ZIP archive")
                # Reject symlinks
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)

        # If archive has a single top-level directory, unwrap it for analysis
        entries = [p for p in tmp_dir.iterdir() if p.name != "__MACOSX"]
        analysis_root = entries[0] if len(entries) == 1 and entries[0].is_dir() else tmp_dir
        res = analyze_workspace(analysis_root)
        return AnalysisResultOut(**res.__dict__)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project: Project = Depends(get_owned_project)):
    return _to_project_out(project)


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(
    payload: ProjectUpdateRequest,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
):
    for field in ("name", "build_command", "start_command", "port"):
        val = getattr(payload, field)
        if val is not None:
            setattr(project, field, val)
    db.commit()
    db.refresh(project)
    return _to_project_out(project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    request: Request,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    record_audit(
        db,
        action="project.delete",
        resource_type="project",
        resource_id=project.id,
        user_id=current_user.id,
        ip_address=request.client.host if request.client else None,
    )
    db.delete(project)
    db.commit()


@router.get("/{project_id}/env", response_model=list[EnvVarOut])
def list_env_vars(
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(EnvironmentVariable)
        .filter(EnvironmentVariable.project_id == project.id)
        .order_by(EnvironmentVariable.key.asc())
        .all()
    )
    result = []
    for row in rows:
        plaintext = decrypt_secret(row.encrypted_value, row.nonce)
        result.append(
            EnvVarOut(
                id=row.id,
                key=row.key,
                masked_value=mask_secret(plaintext),
                scope=row.scope,
                updated_at=row.updated_at,
            )
        )
    return result


@router.put("/{project_id}/env", response_model=EnvVarOut)
def upsert_env_var(
    payload: EnvVarUpsertRequest,
    request: Request,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ciphertext, nonce = encrypt_secret(payload.value)
    row = (
        db.query(EnvironmentVariable)
        .filter(EnvironmentVariable.project_id == project.id, EnvironmentVariable.key == payload.key)
        .first()
    )
    if row:
        row.encrypted_value = ciphertext
        row.nonce = nonce
        row.scope = payload.scope
    else:
        row = EnvironmentVariable(
            project_id=project.id,
            key=payload.key,
            encrypted_value=ciphertext,
            nonce=nonce,
            scope=payload.scope,
        )
        db.add(row)

    record_audit(
        db,
        action="env.upsert",
        resource_type="project",
        resource_id=project.id,
        user_id=current_user.id,
        metadata={"key": payload.key, "scope": payload.scope},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    db.refresh(row)
    return EnvVarOut(
        id=row.id,
        key=row.key,
        masked_value=mask_secret(payload.value),
        scope=row.scope,
        updated_at=row.updated_at,
    )


@router.delete("/{project_id}/env/{key}", status_code=status.HTTP_204_NO_CONTENT)
def delete_env_var(
    key: str,
    project: Project = Depends(get_owned_project),
    db: Session = Depends(get_db),
):
    row = (
        db.query(EnvironmentVariable)
        .filter(EnvironmentVariable.project_id == project.id, EnvironmentVariable.key == key)
        .first()
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Environment variable not found")
    db.delete(row)
    db.commit()
