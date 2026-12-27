from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.core.security import redact_secrets
from app.main import app
from app.models import EnvironmentVariable


@pytest.fixture()
def client(tmp_path: Path):
    db_path = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c, TestingSessionLocal
    app.dependency_overrides.clear()


def _login(client: TestClient, email: str, username: str) -> None:
    resp = client.post("/api/auth/dev-login", json={"email": email, "username": username})
    assert resp.status_code == 200, resp.text


def test_health(client):
    c, _ = client
    resp = c.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_auth_lifecycle_and_unauthenticated_guard(client):
    c, _ = client
    assert c.get("/api/projects").status_code == 401

    _login(c, "alice@opryn.dev", "alice")
    me = c.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "alice@opryn.dev"

    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/auth/me").status_code == 401


def test_tenant_isolation_prevents_idor(client):
    c, _ = client
    _login(c, "alice@opryn.dev", "alice")
    created = c.post("/api/projects", json={"name": "Alice App", "subdomain": "alice-app"})
    assert created.status_code == 201
    project_id = created.json()["id"]

    # Switch to Bob
    c.post("/api/auth/logout")
    _login(c, "bob@opryn.dev", "bob")

    assert c.get(f"/api/projects/{project_id}").status_code == 404
    assert c.delete(f"/api/projects/{project_id}").status_code == 404
    assert c.get(f"/api/projects/{project_id}/env").status_code == 404
    assert c.post(f"/api/projects/{project_id}/deployments").status_code == 404


def test_domain_validation_and_reserved_subdomains(client):
    c, _ = client
    _login(c, "alice@opryn.dev", "alice")

    reserved = c.get("/api/domains/check?subdomain=api")
    assert reserved.status_code == 200
    assert reserved.json()["available"] is False

    ok = c.get("/api/domains/check?subdomain=My Cool App!")
    assert ok.status_code == 200
    assert ok.json()["subdomain"] == "my-cool-app"
    assert ok.json()["hostname"] == "my-cool-app.opryn.dev"
    assert ok.json()["available"] is True

    # Create project taking that subdomain
    p = c.post("/api/projects", json={"name": "My Cool App", "subdomain": "my-cool-app"})
    assert p.status_code == 201
    assert p.json()["url"] == "https://my-cool-app.opryn.dev"

    taken = c.get("/api/domains/check?subdomain=my-cool-app")
    assert taken.json()["available"] is False


def test_env_var_encryption_and_redaction(client):
    c, SessionLocal = client
    _login(c, "alice@opryn.dev", "alice")
    p = c.post("/api/projects", json={"name": "Secret App"}).json()

    secret_val = "sk-supersecret1234567890"
    put_resp = c.put(f"/api/projects/{p['id']}/env", json={"key": "OPENAI_API_KEY", "value": secret_val})
    assert put_resp.status_code == 200
    assert secret_val not in put_resp.text
    assert put_resp.json()["masked_value"].endswith("7890")

    # Verify DB does not store plaintext
    with SessionLocal() as db:
        row = db.query(EnvironmentVariable).filter(EnvironmentVariable.project_id == p["id"]).first()
        assert row is not None
        assert row.encrypted_value != secret_val
        assert secret_val not in row.encrypted_value

    redacted = redact_secrets(f"Using key {secret_val} and ghp_abcdefghijklmnop", [secret_val])
    assert secret_val not in redacted
    assert "ghp_abcdefghijklmnop" not in redacted
    assert "[REDACTED]" in redacted


def test_zip_analysis_fastapi_and_zip_slip_blocked(client):
    c, _ = client
    _login(c, "alice@opryn.dev", "alice")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("myapi/requirements.txt", "fastapi==0.115.0\nuvicorn==0.30.0\n")
        zf.writestr("myapi/main.py", "import os\nfrom fastapi import FastAPI\nKEY = os.getenv('STRIPE_KEY')\napp = FastAPI()\n")
    buf.seek(0)

    resp = c.post("/api/projects/analyze-zip", files={"file": ("myapi.zip", buf, "application/zip")})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["runtime"] == "Python 3.12"
    assert data["framework"] == "FastAPI"
    assert "STRIPE_KEY" in data["detected_env_keys"]

    # Zip-slip attempt must be rejected
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        zf.writestr("../../etc/evil", "pwned")
    bad_buf.seek(0)
    bad_resp = c.post("/api/projects/analyze-zip", files={"file": ("evil.zip", bad_buf, "application/zip")})
    assert bad_resp.status_code == 400


def test_deployment_trigger_and_cancel(client):
    c, _ = client
    _login(c, "alice@opryn.dev", "alice")
    p = c.post("/api/projects", json={"name": "Deployable App"}).json()

    dep = c.post(f"/api/projects/{p['id']}/deployments")
    assert dep.status_code == 201
    dep_id = dep.json()["id"]
    assert dep.json()["status"] == "QUEUED"
    assert dep.json()["version"] == 1

    detail = c.get(f"/api/deployments/{dep_id}")
    assert detail.status_code == 200
    assert len(detail.json()["logs"]) >= 1

    cancelled = c.post(f"/api/deployments/{dep_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
