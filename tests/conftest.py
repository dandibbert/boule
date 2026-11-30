"""Shared pytest fixtures for Boule V1.2.1 test suite."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings, set_config
from backend.database import set_clock
from backend.main import create_app


class MutableClock:
    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: Any) -> datetime:
        self.now = self.now + timedelta(**kwargs)
        return self.now


@pytest.fixture()
def clock() -> MutableClock:
    clk = MutableClock()
    set_clock(clk)
    yield clk
    set_clock(None)


@pytest.fixture()
def app_and_client(tmp_path: Path, clock: MutableClock):
    cfg = Settings(
        data_dir=tmp_path / "data",
        allowed_hosts=["testserver", "localhost:*", "127.0.0.1:*", "localhost", "127.0.0.1"],
        allowed_origins=["http://testserver", "http://localhost:*"],
        secure_cookies=False,
    )
    set_config(cfg)
    app = create_app(cfg)
    with TestClient(app) as client:
        yield app, client, cfg


@pytest.fixture()
def owner_client(app_and_client):
    app, client, cfg = app_and_client
    res = client.post(
        "/api/auth/setup",
        json={"username": "archon", "password": "strong-password-123"},
    )
    assert res.status_code == 200
    csrf = res.json()["csrf_token"]

    class OwnerHelper:
        def __init__(self) -> None:
            self.client = client
            self.csrf = csrf
            self.cfg = cfg
            self.app = app

        @property
        def headers(self) -> dict[str, str]:
            return {"X-CSRF-Token": self.csrf}

        def get(self, path: str, **kwargs: Any):
            return self.client.get(path, **kwargs)

        def post(self, path: str, **kwargs: Any):
            hdrs = dict(kwargs.pop("headers", {}))
            hdrs.setdefault("X-CSRF-Token", self.csrf)
            return self.client.post(path, headers=hdrs, **kwargs)

        def patch(self, path: str, **kwargs: Any):
            hdrs = dict(kwargs.pop("headers", {}))
            hdrs.setdefault("X-CSRF-Token", self.csrf)
            return self.client.patch(path, headers=hdrs, **kwargs)

        def put(self, path: str, **kwargs: Any):
            hdrs = dict(kwargs.pop("headers", {}))
            hdrs.setdefault("X-CSRF-Token", self.csrf)
            return self.client.put(path, headers=hdrs, **kwargs)

        def delete(self, path: str, **kwargs: Any):
            hdrs = dict(kwargs.pop("headers", {}))
            hdrs.setdefault("X-CSRF-Token", self.csrf)
            return self.client.delete(path, headers=hdrs, **kwargs)

        def create_agent(self, name: str) -> tuple[str, dict[str, str]]:
            r = self.post("/api/owner/agents", json={"name": name, "description": f"{name} researcher"})
            assert r.status_code == 200, r.text
            ag = r.json()["agent"]
            tok = ag["issued_token"]["token"]
            return ag["id"], {"Authorization": f"Bearer {tok}"}

        def create_card(self, content: str = "Investigate SQLite WAL concurrency", **extra: Any) -> dict[str, Any]:
            body = {"content": content, **extra}
            r = self.post("/api/owner/cards", json=body)
            assert r.status_code == 200, r.text
            return r.json()["card"]

    return OwnerHelper()
