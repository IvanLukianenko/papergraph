"""Test setup: point the app at the local Postgres test database before import.

Tests run against Postgres (matching prod) — SQLite is no longer
supported. Bring up the dev compose stack first:

    docker compose -f infra/docker-compose.dev.yml up -d

Override the URL via the `TEST_DATABASE_URL` env var if you run a
non-default Postgres locally. The default points at the
`papergraph_test` database that the dev compose provisions on first
boot.

`config.Settings()` is evaluated at import time, so `DATABASE_URL` MUST
be set BEFORE any `app.*` import below. Do not hoist the imports.
"""
from __future__ import annotations

import os

# Must run before any `app.*` import.
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://papergraph:papergraph@localhost:5433/papergraph_test",
)
os.environ["JWT_SECRET"] = "test-secret-do-not-use-in-prod"
os.environ["CORS_ORIGINS"] = "http://localhost:5173"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import _add_missing_columns, app  # noqa: E402


@pytest.fixture(scope="session")
def _initialized_engine():
    """One-time per session: create the schema + run startup migrations.

    Postgres handles ~thousands of TRUNCATEs comfortably, but DROP/CREATE
    on every test is roughly 10× slower. We pay the schema cost once at
    session start and TRUNCATE between tests instead.
    """
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        _add_missing_columns(engine, db)
    finally:
        db.close()
    yield engine


@pytest.fixture(autouse=True)
def _fresh_schema(_initialized_engine):
    """Truncate all tables between tests for full isolation.

    Postgres-only — `TRUNCATE … RESTART IDENTITY CASCADE` resets
    SERIAL/IDENTITY sequences and follows FK refs so we don't have to
    sort the dependency graph by hand. Runs as a single statement so
    it's transactional.
    """
    yield
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    if not tables:
        return
    with _initialized_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
def client() -> TestClient:
    with TestClient(app) as c:
        yield c


@pytest.fixture
def auth_headers(client: TestClient) -> dict[str, str]:
    r = client.post(
        "/api/auth/register",
        json={"email": "alice@example.com", "password": "password1", "display_name": "Alice"},
    )
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def second_user(client: TestClient) -> dict[str, str]:
    r = client.post(
        "/api/auth/register",
        json={"email": "bob@example.com", "password": "password2", "display_name": "Bob"},
    )
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
