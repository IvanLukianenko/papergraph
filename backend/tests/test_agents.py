"""Agent users: creation, rotation, removal, role enforcement."""
from __future__ import annotations

import pytest
from starlette.websockets import WebSocketDisconnect


def _new_graph(client, headers, title="G"):
    return client.post("/api/graphs", json={"title": title}, headers=headers).json()


def test_owner_creates_agent_with_token(client, auth_headers):
    g = _new_graph(client, auth_headers)
    r = client.post(
        f"/api/graphs/{g['id']}/agents",
        json={
            "name": "Codex agent",
            "description": "Coding helper",
            "role": "editor",
        },
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["user"]["display_name"] == "Codex agent"
    assert body["user"]["kind"] == "agent"
    assert body["user"]["description"] == "Coding helper"
    assert body["membership"]["role"] == "editor"
    assert body["membership"]["kind"] == "agent"
    assert body["token"].startswith("pgrph_")


def test_agent_appears_in_member_list_with_kind(client, auth_headers):
    g = _new_graph(client, auth_headers)
    client.post(
        f"/api/graphs/{g['id']}/agents",
        json={"name": "Bot", "role": "viewer"},
        headers=auth_headers,
    )
    members = client.get(f"/api/graphs/{g['id']}/members", headers=auth_headers).json()
    kinds = [m["kind"] for m in members]
    assert kinds.count("agent") == 1
    assert kinds.count("human") == 1


def test_non_owner_cannot_create_agent(client, auth_headers, second_user):
    g = _new_graph(client, auth_headers)
    # Bob added as editor — still cannot mint agents (owner-only).
    client.post(
        f"/api/graphs/{g['id']}/members",
        json={"email": "bob@example.com", "role": "editor"},
        headers=auth_headers,
    )
    r = client.post(
        f"/api/graphs/{g['id']}/agents",
        json={"name": "Bob's bot", "role": "editor"},
        headers=second_user,
    )
    assert r.status_code == 403


def test_agent_cannot_be_owner_role(client, auth_headers):
    g = _new_graph(client, auth_headers)
    r = client.post(
        f"/api/graphs/{g['id']}/agents",
        json={"name": "Dictator-bot", "role": "owner"},
        headers=auth_headers,
    )
    assert r.status_code == 400


def test_agent_token_works_on_rest(client, auth_headers):
    g = _new_graph(client, auth_headers)
    body = client.post(
        f"/api/graphs/{g['id']}/agents",
        json={"name": "Edit-bot", "role": "editor"},
        headers=auth_headers,
    ).json()
    agent_headers = {"Authorization": f"Bearer {body['token']}"}

    # Agent can read the graph it's in
    bundle = client.get(f"/api/graphs/{g['id']}", headers=agent_headers)
    assert bundle.status_code == 200

    # Agent (editor) can create a paper
    r = client.post(
        f"/api/graphs/{g['id']}/papers",
        json={"title": "Paper added by bot"},
        headers=agent_headers,
    )
    assert r.status_code == 201


def test_agent_cannot_invite_humans_or_create_other_agents(client, auth_headers):
    g = _new_graph(client, auth_headers)
    body = client.post(
        f"/api/graphs/{g['id']}/agents",
        json={"name": "Edit-bot", "role": "editor"},
        headers=auth_headers,
    ).json()
    agent_headers = {"Authorization": f"Bearer {body['token']}"}

    # editor → not owner → cannot manage members
    r1 = client.post(
        f"/api/graphs/{g['id']}/members",
        json={"email": "x@y.com", "role": "viewer"},
        headers=agent_headers,
    )
    assert r1.status_code == 403

    r2 = client.post(
        f"/api/graphs/{g['id']}/agents",
        json={"name": "Sneaky", "role": "editor"},
        headers=agent_headers,
    )
    assert r2.status_code == 403


def test_inviting_agent_via_human_endpoint_rejected(client, auth_headers):
    g = _new_graph(client, auth_headers)
    body = client.post(
        f"/api/graphs/{g['id']}/agents",
        json={"name": "Bot", "role": "editor"},
        headers=auth_headers,
    ).json()
    agent_email = body["user"]["email"]
    # try to add the agent to another graph as if it were a human
    g2 = _new_graph(client, auth_headers, "G2")
    bad = client.post(
        f"/api/graphs/{g2['id']}/members",
        json={"email": agent_email, "role": "editor"},
        headers=auth_headers,
    )
    assert bad.status_code == 400
    assert "agent" in bad.json()["detail"].lower()


def test_rotate_token_invalidates_previous(client, auth_headers):
    g = _new_graph(client, auth_headers)
    body = client.post(
        f"/api/graphs/{g['id']}/agents",
        json={"name": "Rotater", "role": "editor"},
        headers=auth_headers,
    ).json()
    old_headers = {"Authorization": f"Bearer {body['token']}"}
    assert client.get(f"/api/graphs/{g['id']}", headers=old_headers).status_code == 200

    rot = client.post(
        f"/api/graphs/{g['id']}/agents/{body['user']['id']}/rotate-token",
        headers=auth_headers,
    )
    assert rot.status_code == 200
    new_headers = {"Authorization": f"Bearer {rot.json()['token']}"}

    # old token now rejected
    assert client.get(f"/api/graphs/{g['id']}", headers=old_headers).status_code == 401
    # new token works
    assert client.get(f"/api/graphs/{g['id']}", headers=new_headers).status_code == 200


def test_delete_agent_cascades_user_and_tokens(client, auth_headers):
    g = _new_graph(client, auth_headers)
    body = client.post(
        f"/api/graphs/{g['id']}/agents",
        json={"name": "Doomed", "role": "editor"},
        headers=auth_headers,
    ).json()
    agent_id = body["user"]["id"]
    agent_headers = {"Authorization": f"Bearer {body['token']}"}

    # Delete
    rm = client.delete(
        f"/api/graphs/{g['id']}/agents/{agent_id}", headers=auth_headers
    )
    assert rm.status_code == 204

    # Token no longer works
    assert client.get(f"/api/graphs/{g['id']}", headers=agent_headers).status_code == 401

    # Member list no longer contains the agent
    members = client.get(f"/api/graphs/{g['id']}/members", headers=auth_headers).json()
    assert all(m["user_id"] != agent_id for m in members)


def test_agent_ws_join_event_carries_kind(client, auth_headers):
    g = _new_graph(client, auth_headers)
    body = client.post(
        f"/api/graphs/{g['id']}/agents",
        json={"name": "Live-agent", "role": "editor"},
        headers=auth_headers,
    ).json()
    agent_token = body["token"]

    with client.websocket_connect(
        f"/api/graphs/{g['id']}/ws?token={agent_token}"
    ) as ws:
        join = ws.receive_json()
        assert join["type"] == "presence.joined"
        assert join["actor"]["kind"] == "agent"
        assert join["actor"]["display_name"] == "Live-agent"


def test_agent_revoked_token_websocket_rejected(client, auth_headers):
    g = _new_graph(client, auth_headers)
    body = client.post(
        f"/api/graphs/{g['id']}/agents",
        json={"name": "Soon-removed", "role": "editor"},
        headers=auth_headers,
    ).json()
    agent_id = body["user"]["id"]
    agent_token = body["token"]

    client.delete(
        f"/api/graphs/{g['id']}/agents/{agent_id}", headers=auth_headers
    )

    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(
            f"/api/graphs/{g['id']}/ws?token={agent_token}"
        ):
            pass
    assert exc.value.code == 1008
