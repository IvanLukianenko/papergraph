"""Membership CRUD and role-based authorization."""
from __future__ import annotations


def _new_graph(client, headers, title="G"):
    return client.post("/api/graphs", json={"title": title}, headers=headers).json()


def _new_paper(client, headers, graph_id, title="P"):
    return client.post(
        f"/api/graphs/{graph_id}/papers",
        json={"title": title, "x": 0.0, "y": 0.0},
        headers=headers,
    ).json()


def test_list_graphs_includes_role_and_member_count(client, auth_headers, second_user):
    g = _new_graph(client, auth_headers, "Mine")
    # Add bob as editor
    r = client.post(
        f"/api/graphs/{g['id']}/members",
        json={"email": "bob@example.com", "role": "editor"},
        headers=auth_headers,
    )
    assert r.status_code == 201

    alice_list = client.get("/api/graphs", headers=auth_headers).json()
    assert len(alice_list) == 1
    assert alice_list[0]["role"] == "owner"
    assert alice_list[0]["member_count"] == 2

    bob_list = client.get("/api/graphs", headers=second_user).json()
    assert len(bob_list) == 1
    assert bob_list[0]["role"] == "editor"
    assert bob_list[0]["id"] == g["id"]


def test_add_member_requires_existing_account(client, auth_headers):
    g = _new_graph(client, auth_headers)
    r = client.post(
        f"/api/graphs/{g['id']}/members",
        json={"email": "ghost@example.com", "role": "viewer"},
        headers=auth_headers,
    )
    assert r.status_code == 404


def test_only_owner_can_add_member(client, auth_headers, second_user):
    g = _new_graph(client, auth_headers)
    # add bob as editor
    client.post(
        f"/api/graphs/{g['id']}/members",
        json={"email": "bob@example.com", "role": "editor"},
        headers=auth_headers,
    )
    # bob now exists; but a third user — Eve — must register and try to invite herself.
    eve = client.post(
        "/api/auth/register",
        json={"email": "eve@example.com", "password": "password3", "display_name": "Eve"},
    ).json()
    eve_h = {"Authorization": f"Bearer {eve['access_token']}"}
    bob_tries = client.post(
        f"/api/graphs/{g['id']}/members",
        json={"email": "eve@example.com", "role": "viewer"},
        headers=second_user,
    )
    assert bob_tries.status_code == 403
    eve_tries = client.get(f"/api/graphs/{g['id']}", headers=eve_h)
    assert eve_tries.status_code == 403


def test_editor_can_create_paper_viewer_cannot(client, auth_headers, second_user):
    g = _new_graph(client, auth_headers)

    # Bob as viewer can read but can't add papers
    client.post(
        f"/api/graphs/{g['id']}/members",
        json={"email": "bob@example.com", "role": "viewer"},
        headers=auth_headers,
    )
    bundle = client.get(f"/api/graphs/{g['id']}", headers=second_user)
    assert bundle.status_code == 200
    fail = client.post(
        f"/api/graphs/{g['id']}/papers",
        json={"title": "Bob's idea"},
        headers=second_user,
    )
    assert fail.status_code == 403

    # Promote Bob to editor
    bob_id = client.get(f"/api/graphs/{g['id']}/members", headers=auth_headers).json()
    bob_user_id = next(m["user_id"] for m in bob_id if m["email"] == "bob@example.com")
    promote = client.patch(
        f"/api/graphs/{g['id']}/members/{bob_user_id}",
        json={"role": "editor"},
        headers=auth_headers,
    )
    assert promote.status_code == 200
    ok = client.post(
        f"/api/graphs/{g['id']}/papers",
        json={"title": "Bob's idea"},
        headers=second_user,
    )
    assert ok.status_code == 201


def test_viewer_can_comment_but_not_edit_paper(client, auth_headers, second_user):
    g = _new_graph(client, auth_headers)
    paper = _new_paper(client, auth_headers, g["id"], "P")
    client.post(
        f"/api/graphs/{g['id']}/members",
        json={"email": "bob@example.com", "role": "viewer"},
        headers=auth_headers,
    )

    # Viewer can comment
    c = client.post(
        "/api/comments",
        json={"paper_id": paper["id"], "body": "I disagree."},
        headers=second_user,
    )
    assert c.status_code == 201, c.text

    # Viewer cannot rename the paper
    nope = client.patch(
        f"/api/papers/{paper['id']}",
        json={"title": "Renamed by Bob"},
        headers=second_user,
    )
    assert nope.status_code == 403


def test_owner_cannot_be_demoted_or_removed(client, auth_headers):
    g = _new_graph(client, auth_headers)
    me = client.get("/api/auth/me", headers=auth_headers).json()
    demote = client.patch(
        f"/api/graphs/{g['id']}/members/{me['id']}",
        json={"role": "editor"},
        headers=auth_headers,
    )
    assert demote.status_code == 400
    remove = client.delete(
        f"/api/graphs/{g['id']}/members/{me['id']}",
        headers=auth_headers,
    )
    assert remove.status_code == 400


def test_member_can_leave(client, auth_headers, second_user):
    g = _new_graph(client, auth_headers)
    client.post(
        f"/api/graphs/{g['id']}/members",
        json={"email": "bob@example.com", "role": "editor"},
        headers=auth_headers,
    )
    leave = client.delete(f"/api/graphs/{g['id']}/members/me/leave", headers=second_user)
    assert leave.status_code == 204
    assert client.get(f"/api/graphs/{g['id']}", headers=second_user).status_code == 403


def test_owner_cannot_leave(client, auth_headers):
    g = _new_graph(client, auth_headers)
    r = client.delete(f"/api/graphs/{g['id']}/members/me/leave", headers=auth_headers)
    assert r.status_code == 400
