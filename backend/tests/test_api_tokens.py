"""Long-lived API token CRUD + cross-surface auth (REST, MCP, WS)."""
from __future__ import annotations

import pytest
from starlette.websockets import WebSocketDisconnect


def _create_token(client, headers, name="agent-1"):
    r = client.post("/api/auth/api-tokens", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def test_create_list_revoke(client, auth_headers):
    created = _create_token(client, auth_headers, "Claude Desktop")
    assert created["token"].startswith("pgrph_")
    assert created["name"] == "Claude Desktop"
    # plaintext returned only at creation
    listing = client.get("/api/auth/api-tokens", headers=auth_headers).json()
    assert len(listing) == 1
    assert "token" not in listing[0]
    assert listing[0]["token_prefix"]
    # revoke
    rm = client.delete(
        f"/api/auth/api-tokens/{created['id']}", headers=auth_headers
    )
    assert rm.status_code == 204
    # listed but with revoked_at set
    after = client.get("/api/auth/api-tokens", headers=auth_headers).json()
    assert after[0]["revoked_at"] is not None


def test_token_works_for_rest_call(client, auth_headers):
    created = _create_token(client, auth_headers)
    headers = {"Authorization": f"Bearer {created['token']}"}
    # REST: create graph using API token
    r = client.post("/api/graphs", json={"title": "From agent"}, headers=headers)
    assert r.status_code == 201, r.text
    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200


def test_revoked_token_rejected_on_rest(client, auth_headers):
    created = _create_token(client, auth_headers)
    client.delete(f"/api/auth/api-tokens/{created['id']}", headers=auth_headers)
    headers = {"Authorization": f"Bearer {created['token']}"}
    r = client.get("/api/auth/me", headers=headers)
    assert r.status_code == 401


def test_token_updates_last_used(client, auth_headers):
    created = _create_token(client, auth_headers)
    listing = client.get("/api/auth/api-tokens", headers=auth_headers).json()
    assert listing[0]["last_used_at"] is None

    # use the API token
    headers = {"Authorization": f"Bearer {created['token']}"}
    client.get("/api/auth/me", headers=headers)

    listing2 = client.get("/api/auth/api-tokens", headers=auth_headers).json()
    assert listing2[0]["last_used_at"] is not None


def test_resolver_accepts_api_token_and_rejects_revoked(client, auth_headers):
    """Direct test of the unified resolver, which MCP, REST, and WS all use."""
    from app.auth import resolve_token_to_user
    from app.database import SessionLocal

    created = _create_token(client, auth_headers)
    db = SessionLocal()
    try:
        user = resolve_token_to_user(created["token"], db)
        assert user is not None
        assert user.email == "alice@example.com"
    finally:
        db.close()

    client.delete(f"/api/auth/api-tokens/{created['id']}", headers=auth_headers)
    db = SessionLocal()
    try:
        assert resolve_token_to_user(created["token"], db) is None
    finally:
        db.close()


def test_resolver_rejects_garbage_and_random_pgrph(client, auth_headers):
    from app.auth import resolve_token_to_user
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        assert resolve_token_to_user("not-a-real-token", db) is None
        assert resolve_token_to_user("pgrph_definitelyNotIssued", db) is None
        assert resolve_token_to_user(None, db) is None
    finally:
        db.close()


def test_token_works_for_websocket(client, auth_headers):
    created = _create_token(client, auth_headers)
    # build a graph the user owns
    g = client.post(
        "/api/graphs", json={"title": "WS via API token"}, headers=auth_headers
    ).json()
    # connect WS using the API token instead of the JWT
    with client.websocket_connect(
        f"/api/graphs/{g['id']}/ws?token={created['token']}"
    ) as ws:
        join = ws.receive_json()
        assert join["type"] == "presence.joined"


def test_revoked_token_rejected_on_websocket(client, auth_headers):
    created = _create_token(client, auth_headers)
    g = client.post(
        "/api/graphs", json={"title": "G"}, headers=auth_headers
    ).json()
    client.delete(f"/api/auth/api-tokens/{created['id']}", headers=auth_headers)
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(
            f"/api/graphs/{g['id']}/ws?token={created['token']}"
        ):
            pass
    assert exc.value.code == 1008


def test_other_user_cannot_revoke(client, auth_headers, second_user):
    created = _create_token(client, auth_headers)
    r = client.delete(
        f"/api/auth/api-tokens/{created['id']}", headers=second_user
    )
    assert r.status_code == 404
