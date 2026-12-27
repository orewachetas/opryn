from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "OPRYN Control Plane"
    environment: str = "development"  # development | staging | production
    database_url: str = f"sqlite:///{Path(__file__).resolve().parents[2] / 'opryn_dev.db'}"
    opryn_base_domain: str = "opryn.dev"
    # 32-byte base64 key or dev passphrase; overridden via env in production
    opryn_master_key: str = os.getenv("OPRYN_MASTER_KEY", "dev-insecure-master-key-change-in-prod-32b")
    session_cookie_name: str = "opryn_session"
    session_ttl_hours: int = 168  # 7 days

    github_client_id: str = ""
    github_client_secret: str = ""
    github_redirect_uri: str = "http://localhost:8000/api/auth/github/callback"
    frontend_url: str = "http://localhost:5173"

    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    workspace_root: str = str(Path(__file__).resolve().parents[2] / "workspaces")
    max_zip_bytes: int = 50 * 1024 * 1024  # 50 MB

    sandbox_mode: str = "local_dev"  # local_dev | gvisor | firecracker
    max_repair_attempts: int = 3
    max_projects_per_user: int = 10
    max_deployments_per_hour: int = 30
    caddy_admin_url: str = ""
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"


@lru_cache
def get_settings() -> Settings:
    return Settings()
