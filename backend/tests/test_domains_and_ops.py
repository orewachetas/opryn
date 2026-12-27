from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.main import app
from app.services.proxy_sync import build_caddy_route_payload


@pytest.fixture()
def ops_client(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "ops_test.db"
    monkeypatch.setenv("MAX_PROJECTS_PER_USER", "2")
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
        yield c
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def test_caddy_route_payload_generation():
    route = build_caddy_route_payload("xys.opryn.dev", "10.10.0.4", 8080)
    assert route["@id"] == "opryn-xys.opryn.dev"
    assert route["match"] == [{"host": ["xys.opryn.dev"]}]
    assert route["handle"][0]["upstreams"] == [{"dial": "10.10.0.4:8080"}]


def test_project_quota_suspend_and_prometheus_metrics(ops_client):
    c = ops_client
    assert c.post("/api/auth/dev-login", json={"email": "ops@opryn.dev", "username": "ops"}).status_code == 200

    p1 = c.post("/api/projects", json={"name": "App One"})
    assert p1.status_code == 201
    p2 = c.post("/api/projects", json={"name": "App Two"})
    assert p2.status_code == 201

    # 3rd project must hit quota (MAX_PROJECTS_PER_USER=2)
    p3 = c.post("/api/projects", json={"name": "App Three"})
    assert p3.status_code == 429

    # Suspend kill-switch
    susp = c.post(f"/api/projects/{p1.json()['id']}/suspend")
    assert susp.status_code == 200
    assert susp.json()["status"] == "suspended"

    # Prometheus metrics reflect 2 projects
    metrics = c.get("/api/metrics")
    assert metrics.status_code == 200
    assert "opryn_projects_total 2" in metrics.text
