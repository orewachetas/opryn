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
from app.main import app
from app.services.pipeline import run_deployment_pipeline


@pytest.fixture()
def pipeline_client(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "pipeline_test.db"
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


def test_end_to_end_zip_build_verify_preview_and_stop(pipeline_client):
    c, TestingSessionLocal = pipeline_client

    assert c.post("/api/auth/dev-login", json={"email": "e2e@opryn.dev", "username": "e2euser"}).status_code == 200

    # Create a real minimal Node.js web app ZIP
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "hello-app/package.json",
            '{"name":"hello-app","version":"1.0.0","scripts":{"start":"node server.js"}}',
        )
        zf.writestr(
            "hello-app/server.js",
            (
                "const http = require('http');\n"
                "const port = process.env.PORT || 3000;\n"
                "const server = http.createServer((req, res) => {\n"
                "  res.writeHead(200, {'Content-Type': 'text/plain'});\n"
                "  res.end('Hello from OPRYN');\n"
                "});\n"
                "server.listen(port, '0.0.0.0', () => console.log('Listening on', port));\n"
            ),
        )
    buf.seek(0)

    create_resp = c.post(
        "/api/projects",
        json={
            "name": "Hello Node App",
            "subdomain": "hello-node-e2e",
            "source_type": "zip",
            "runtime": "Node.js 20",
            "framework": "Node.js",
            "start_command": "node server.js",
            "port": 3000,
        },
    )
    assert create_resp.status_code == 201
    project = create_resp.json()

    upload_resp = c.post(
        f"/api/projects/{project['id']}/upload-zip",
        files={"file": ("hello-app.zip", buf, "application/zip")},
    )
    assert upload_resp.status_code == 200

    # Create deployment record and run pipeline synchronously in test
    from app.models import Deployment
    with TestingSessionLocal() as db:
        dep = Deployment(project_id=project["id"], version=1, status="QUEUED", verification_stage="PENDING")
        db.add(dep)
        db.commit()
        db.refresh(dep)
        dep_id = dep.id

    run_deployment_pipeline(dep_id, session_factory=TestingSessionLocal)

    detail = c.get(f"/api/deployments/{dep_id}")
    assert detail.status_code == 200
    data = detail.json()
    assert data["status"] == "LIVE", data
    assert data["verification_stage"] == "VERIFIED"
    assert data["image_digest"].startswith("sha256:")

    # Verify live HTTP preview proxy AND *.localhost host routing respond with the running app's output
    preview = c.get("/preview/hello-node-e2e/")
    assert preview.status_code == 200, preview.text
    assert "Hello from OPRYN" in preview.text

    host_routed = c.get("/", headers={"host": "hello-node-e2e.localhost:8000"})
    assert host_routed.status_code == 200
    assert "Hello from OPRYN" in host_routed.text

    # Cleanly stop the runtime process
    stop_resp = c.post(f"/api/projects/{project['id']}/stop")
    assert stop_resp.status_code == 200
    assert stop_resp.json()["stopped_instances"] == 1
