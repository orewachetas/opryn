from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, Field


class UserOut(BaseModel):
    id: str
    email: str
    username: str
    avatar_url: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class DevLoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    username: str = Field(..., min_length=2, max_length=120)


class ProjectCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    subdomain: str | None = Field(default=None, max_length=63)
    source_type: str = Field(default="zip", pattern="^(github|zip)$")
    runtime: str = Field(default="unknown", max_length=64)
    framework: str = Field(default="unknown", max_length=64)
    package_manager: str | None = Field(default=None, max_length=32)
    build_command: str | None = Field(default=None, max_length=500)
    start_command: str | None = Field(default=None, max_length=500)
    port: int = Field(default=8000, ge=1, le=65535)
    root_directory: str = Field(default=".", max_length=255)
    repo_full_name: str | None = Field(default=None, max_length=255)
    branch: str = Field(default="main", max_length=120)


class ProjectUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    build_command: str | None = Field(default=None, max_length=500)
    start_command: str | None = Field(default=None, max_length=500)
    port: int | None = Field(default=None, ge=1, le=65535)


class DomainOut(BaseModel):
    id: str
    hostname: str
    subdomain: str
    is_primary: bool
    tls_status: str
    verified: bool

    model_config = {"from_attributes": True}


class ProjectOut(BaseModel):
    id: str
    name: str
    slug: str
    source_type: str
    runtime: str
    framework: str
    package_manager: str | None
    build_command: str | None
    start_command: str | None
    port: int
    status: str
    url: str | None = None
    last_deployment: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class EnvVarUpsertRequest(BaseModel):
    key: str = Field(..., min_length=1, max_length=128, pattern="^[A-Za-z_][A-Za-z0-9_]*$")
    value: str = Field(..., max_length=10000)
    scope: str = Field(default="runtime", pattern="^(runtime|build)$")


class EnvVarOut(BaseModel):
    id: str
    key: str
    masked_value: str
    scope: str
    updated_at: datetime


class DeploymentLogOut(BaseModel):
    id: str
    stream: str
    level: str
    message: str
    created_at: datetime

    model_config = {"from_attributes": True}


class PatchOut(BaseModel):
    id: str
    file_path: str
    diff: str
    explanation: str
    approved: bool
    applied: bool

    model_config = {"from_attributes": True}


class RepairAttemptOut(BaseModel):
    id: str
    attempt_number: int
    error_description: str
    root_cause: str
    classification: str
    status: str
    verification_result: str | None
    confidence: float
    patches: list[PatchOut] = []

    model_config = {"from_attributes": True}


class DeploymentOut(BaseModel):
    id: str
    project_id: str
    version: int
    status: str
    commit_sha: str | None
    image_digest: str | None
    verification_stage: str
    error_summary: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime

    model_config = {"from_attributes": True}


class DeploymentDetailOut(DeploymentOut):
    logs: list[DeploymentLogOut] = []
    repair_attempts: list[RepairAttemptOut] = []


class DomainCheckOut(BaseModel):
    subdomain: str
    hostname: str
    available: bool
    reason: str | None = None


class AnalysisResultOut(BaseModel):
    runtime: str
    framework: str
    package_manager: str | None
    build_command: str | None
    start_command: str | None
    port: int
    detected_env_keys: list[str] = []
    has_dockerfile: bool = False
    warnings: list[str] = []
