"""WebSocket auth, broadcast, and presence tests."""
from __future__ import annotations

import pytest
from starlette.websockets import WebSocketDisconnect


def _new_graph(client, headers, title="G"):
    return client.post("/api/graphs", json={"title": title}, headers=headers).json()


def _token_from_headers(headers: dict[str, str]) -> str:
    return headers["Authorization"].split(" ", 1)[1]


def test_ws_requires_token(client, auth_headers):
    g = _new_graph(client, auth_headers)
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/api/graphs/{g['id']}/ws"):
            pass
    assert exc.value.code == 1008


def test_ws_requires_membership(client, auth_headers, second_user):
    g = _new_graph(client, auth_headers)
    bob_token = _token_from_headers(second_user)
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/api/graphs/{g['id']}/ws?token={bob_token}"):
            pass
    assert exc.value.code == 1008


def test_ws_receives_paper_created_broadcast(client, auth_headers, second_user):
    g = _new_graph(client, auth_headers)
    # add bob as editor so he can subscribe
    client.post(
        f"/api/graphs/{g['id']}/members",
        json={"email": "bob@example.com", "role": "editor"},
        headers=auth_headers,
    )
    bob_token = _token_from_headers(second_user)

    with client.websocket_connect(f"/api/graphs/{g['id']}/ws?token={bob_token}") as ws:
        # Bob's own join event arrives first; drain it.
        join = ws.receive_json()
        assert join["type"] == "presence.joined"

        # Alice creates a paper via REST
        r = client.post(
            f"/api/graphs/{g['id']}/papers",
            json={"title": "From Alice", "x": 0.0, "y": 0.0},
            headers=auth_headers,
        )
        assert r.status_code == 201

        event = ws.receive_json()
        assert event["type"] == "paper.created"
        assert event["graph_id"] == g["id"]
        assert event["paper"]["title"] == "From Alice"


def test_ws_broadcast_member_added(client, auth_headers, second_user):
    g = _new_graph(client, auth_headers)
    # subscribe Alice's session as the owner
    alice_token = _token_from_headers(auth_headers)
    with client.websocket_connect(f"/api/graphs/{g['id']}/ws?token={alice_token}") as ws:
        ws.receive_json()  # presence.joined
        r = client.post(
            f"/api/graphs/{g['id']}/members",
            json={"email": "bob@example.com", "role": "viewer"},
            headers=auth_headers,
        )
        assert r.status_code == 201
        event = ws.receive_json()
        assert event["type"] == "member.added"
        assert event["member"]["email"] == "bob@example.com"
        assert event["member"]["role"] == "viewer"
