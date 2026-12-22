from __future__ import annotations

from pathlib import Path

import pytest

from alideals.config import Settings
from alideals.db import Database
from alideals.duty.engine import DutyEngine
from alideals.main import create_app


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path,
        db_path=tmp_path / "alideals.db",
        secret_key_path=tmp_path / "secret.key",
        admin_user="admin",
        admin_password="testpass",
        port=8796,
        scheduler_enabled=False,
        testing=True,
    )


@pytest.fixture
def db(settings: Settings) -> Database:
    database = Database(settings.db_path)
    database.init()
    return database


@pytest.fixture
def engine(db: Database) -> DutyEngine:
    with db.connection() as conn:
        return DutyEngine.from_connection(conn)


@pytest.fixture
def app(settings: Settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    from fastapi.testclient import TestClient

    with TestClient(app) as test_client:
        yield test_client


def login(client, username: str = "admin", password: str = "testpass") -> str:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    token = response.json()["csrf_token"]
    client.headers.update({"X-CSRF-Token": token})
    return token


@pytest.fixture
def auth_client(client):
    login(client)
    return client
