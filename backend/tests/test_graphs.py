def test_graph_crud(client, auth_headers):
    r = client.post("/api/graphs", json={"title": "Diffusion"}, headers=auth_headers)
    assert r.status_code == 201
    gid = r.json()["id"]

    r = client.get("/api/graphs", headers=auth_headers)
    assert r.status_code == 200
    assert len(r.json()) == 1
    assert r.json()[0]["title"] == "Diffusion"

    r = client.get(f"/api/graphs/{gid}", headers=auth_headers)
    assert r.status_code == 200
    bundle = r.json()
    assert bundle["graph"]["title"] == "Diffusion"
    assert bundle["papers"] == [] and bundle["edges"] == [] and bundle["comments"] == []

    r = client.patch(
        f"/api/graphs/{gid}",
        json={"title": "Diffusion v2", "description": "Survey notes"},
        headers=auth_headers,
    )
    assert r.status_code == 200
    assert r.json()["title"] == "Diffusion v2"

    r = client.delete(f"/api/graphs/{gid}", headers=auth_headers)
    assert r.status_code == 204
    assert client.get("/api/graphs", headers=auth_headers).json() == []


def test_graph_isolation_between_users(client, auth_headers, second_user):
    r = client.post("/api/graphs", json={"title": "Mine"}, headers=auth_headers)
    gid = r.json()["id"]

    # Bob can't see or touch Alice's graph
    assert client.get(f"/api/graphs/{gid}", headers=second_user).status_code == 403
    assert (
        client.patch(f"/api/graphs/{gid}", json={"title": "x"}, headers=second_user).status_code
        == 403
    )
    assert client.delete(f"/api/graphs/{gid}", headers=second_user).status_code == 403
    assert client.get("/api/graphs", headers=second_user).json() == []


# ----- F1.1 oracle on REST surface (Fix 3) -----


import pytest


@pytest.mark.parametrize("graph_kind", ["real", "bogus"])
def test_get_graph_no_existence_oracle(client, auth_headers, second_user, graph_kind):
    """REST F1.1 fix: GET /graphs/{id} must return 403 for non-members
    regardless of whether the graph exists.

    Pre-fix, `_require_role` returned 404 "Graph not found" for missing
    graphs and 403 "Insufficient access to this graph" for non-members,
    creating a graph_id enumeration oracle by status code. After fix,
    both paths return 403 and the body must NOT contain "not found".
    """
    r = client.post("/api/graphs", json={"title": "Mine"}, headers=auth_headers)
    real_gid = r.json()["id"]
    gid = real_gid if graph_kind == "real" else "bogus-graph-id-rest-12345"

    resp = client.get(f"/api/graphs/{gid}", headers=second_user)
    assert resp.status_code == 403, (
        f"expected 403 for graph_kind={graph_kind} but got {resp.status_code}: {resp.text}"
    )
    body_text = resp.text.lower()
    assert "not found" not in body_text, (
        f"existence-oracle leak in 403 body for {graph_kind}: {resp.text!r}"
    )


@pytest.mark.parametrize("graph_kind", ["real", "bogus"])
def test_patch_graph_no_existence_oracle(client, auth_headers, second_user, graph_kind):
    """REST F1.1 fix: PATCH /graphs/{id} must return 403 for non-members
    regardless of whether the graph exists.
    """
    r = client.post("/api/graphs", json={"title": "Mine"}, headers=auth_headers)
    real_gid = r.json()["id"]
    gid = real_gid if graph_kind == "real" else "bogus-graph-id-rest-67890"

    resp = client.patch(
        f"/api/graphs/{gid}", json={"title": "x"}, headers=second_user
    )
    assert resp.status_code == 403, (
        f"expected 403 for graph_kind={graph_kind} but got {resp.status_code}: {resp.text}"
    )
    body_text = resp.text.lower()
    assert "not found" not in body_text, (
        f"existence-oracle leak in 403 body for {graph_kind}: {resp.text!r}"
    )


@pytest.mark.parametrize("graph_kind", ["real", "bogus"])
def test_get_scratchpad_rest_no_existence_oracle(
    client, auth_headers, second_user, graph_kind
):
    """REST F1.1 fix: GET /graphs/{id}/scratchpad must return 403 for
    non-members regardless of whether the graph exists.
    """
    r = client.post("/api/graphs", json={"title": "Mine"}, headers=auth_headers)
    real_gid = r.json()["id"]
    gid = real_gid if graph_kind == "real" else "bogus-graph-id-rest-aaa"

    resp = client.get(f"/api/graphs/{gid}/scratchpad", headers=second_user)
    assert resp.status_code == 403, (
        f"expected 403 for graph_kind={graph_kind} but got {resp.status_code}: {resp.text}"
    )
    body_text = resp.text.lower()
    assert "not found" not in body_text, (
        f"existence-oracle leak in 403 body for {graph_kind}: {resp.text!r}"
    )


@pytest.mark.parametrize("graph_kind", ["real", "bogus"])
def test_get_today_rest_no_existence_oracle(
    client, auth_headers, second_user, graph_kind
):
    """REST F1.1 fix: GET /graphs/{id}/today must return 403 for non-members
    regardless of whether the graph exists.
    """
    r = client.post("/api/graphs", json={"title": "Mine"}, headers=auth_headers)
    real_gid = r.json()["id"]
    gid = real_gid if graph_kind == "real" else "bogus-graph-id-rest-bbb"

    resp = client.get(f"/api/graphs/{gid}/today", headers=second_user)
    assert resp.status_code == 403, (
        f"expected 403 for graph_kind={graph_kind} but got {resp.status_code}: {resp.text}"
    )
    body_text = resp.text.lower()
    assert "not found" not in body_text, (
        f"existence-oracle leak in 403 body for {graph_kind}: {resp.text!r}"
    )


# ----- Fix 4: N+1 query in list_graphs -----


def test_list_graphs_no_n_plus_one_membership_query(client, auth_headers):
    """list_graphs must NOT issue one membership-count SELECT per graph.

    Pre-fix: `len(g.memberships)` in the response loop triggered a lazy
    SELECT against `graphmemberships` for each graph row → N+1.
    Post-fix: a single eager-load (selectinload) covers all rows.

    Asserts at most ONE additional SELECT against `graphmemberships`
    beyond the initial join used to filter the list. We accept up to 2
    to be lenient — the join itself counts as one query — but anything
    proportional to N (3 graphs created here) means the lazy load is
    back.
    """
    from sqlalchemy import event

    from app.database import engine

    # Create three graphs so any per-graph SELECT is detectable.
    for i in range(3):
        client.post(
            "/api/graphs", json={"title": f"G{i}"}, headers=auth_headers
        )

    queries: list[str] = []

    def _record(conn, cursor, statement, params, context, executemany):
        queries.append(statement)

    event.listen(engine, "before_cursor_execute", _record)
    try:
        r = client.get("/api/graphs", headers=auth_headers)
    finally:
        event.remove(engine, "before_cursor_execute", _record)
    assert r.status_code == 200
    assert len(r.json()) == 3

    membership_selects = [
        q for q in queries
        if "from graph_memberships" in q.lower()
        or "graph_memberships." in q.lower()
    ]
    # 3 graphs → with N+1 we'd see ~4 (the join + 3 lazy loads). With a
    # single eager-load, ≤ 2 (the listing join + the eager-load
    # selectin SELECT for memberships).
    assert len(membership_selects) <= 2, (
        f"N+1 detected: {len(membership_selects)} graphmembership SELECTs for 3 graphs:\n"
        + "\n".join(membership_selects)
    )
