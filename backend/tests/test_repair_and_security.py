from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.core.security import is_safe_relative_path, validate_outbound_host
from app.main import app
from app.models import Deployment
from app.services.pipeline import run_deployment_pipeline


@pytest.fixture()
def repair_client(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "repair_test.db"
    workspace_dir = tmp_path / "workspaces"
    monkeypatch.setenv("WORKSPACE_ROOT", str(workspace_dir))
    get_settings.cache_clear()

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
    get_settings.cache_clear()


def test_ssrf_and_patch_path_traversal_guards(tmp_path: Path):
    assert validate_outbound_host("169.254.169.254")[0] is False
    assert validate_outbound_host("10.0.0.5")[0] is False
    assert validate_outbound_host("192.168.1.1")[0] is False
    assert validate_outbound_host("127.0.0.1")[0] is False
    assert validate_outbound_host("localhost")[0] is False
    assert validate_outbound_host("api.github.com")[0] is True

    assert is_safe_relative_path(tmp_path, "../../etc/passwd") is None
    assert is_safe_relative_path(tmp_path, "/etc/passwd") is None
    assert is_safe_relative_path(tmp_path, "server.js") == (tmp_path / "server.js").resolve()


def test_autonomous_repair_fixes_hardcoded_port_and_localhost_binding(repair_client):
    c, TestingSessionLocal = repair_client
    assert c.post("/api/auth/dev-login", json={"email": "fix@opryn.dev", "username": "fixer"}).status_code == 200

    # Intentionally broken app: binds 127.0.0.1 on hardcoded port 3999 instead of $PORT
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("package.json", '{"name":"broken-app","version":"1.0.0","scripts":{"start":"node server.js"}}')
        zf.writestr(
            "server.js",
            (
                "const http = require('http');\n"
                "const server = http.createServer((req, res) => {\n"
                "  res.writeHead(200, {'Content-Type': 'text/plain'});\n"
                "  res.end('Repaired by OPRYN');\n"
                "});\n"
                "server.listen(3999, '127.0.0.1', () => console.log('Bound localhost:3999'));\n"
            ),
        )
    buf.seek(0)

    proj = c.post(
        "/api/projects",
        json={
            "name": "Broken App",
            "subdomain": "broken-app-e2e",
            "source_type": "zip",
            "runtime": "Node.js 20",
            "framework": "Node.js",
            "start_command": "node server.js",
            "port": 3000,
        },
    ).json()

    assert c.post(f"/api/projects/{proj['id']}/upload-zip", files={"file": ("broken.zip", buf, "application/zip")}).status_code == 200

    with TestingSessionLocal() as db:
        dep = Deployment(project_id=proj["id"], version=1, status="QUEUED", verification_stage="PENDING")
        db.add(dep)
        db.commit()
        db.refresh(dep)
        dep_id = dep.id

    run_deployment_pipeline(dep_id, session_factory=TestingSessionLocal)

    detail = c.get(f"/api/deployments/{dep_id}").json()
    assert detail["status"] == "LIVE", detail
    assert detail["verification_stage"] == "VERIFIED"
    assert len(detail["repair_attempts"]) == 1
    ra = detail["repair_attempts"][0]
    assert ra["classification"] == "A"
    assert ra["verification_result"] == "RESOLVED"
    assert len(ra["patches"]) == 1
    assert "process.env.PORT" in ra["patches"][0]["diff"]
    assert "0.0.0.0" in ra["patches"][0]["diff"]

    preview = c.get("/preview/broken-app-e2e/")
    assert preview.status_code == 200
    assert "Repaired by OPRYN" in preview.text

    assert c.post(f"/api/projects/{proj['id']}/stop").status_code == 200
