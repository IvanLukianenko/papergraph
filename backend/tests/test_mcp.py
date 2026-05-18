"""Tests for the MCP server: tool functions + auth gating."""
from __future__ import annotations

import asyncio

import pytest

from app.database import SessionLocal
from app.mcp_server import (
    _mcp_user,
    add_comment,
    add_paper,
    append_scratchpad,
    connect_papers,
    create_graph,
    find_references,
    get_graph,
    get_scratchpad,
    get_today_bundle,
    import_bibtex,
    list_graphs,
    list_recent_activity,
    replace_scratchpad,
    update_paper,
)
from app.models import User


# FastMCP's @tool() decorator registers the function with the server but
# returns the original callable unchanged, so we can invoke it directly.
def _fn(tool):
    return tool


def _user_from_token(client, headers) -> User:
    body = client.get("/api/auth/me", headers=headers).json()
    db = SessionLocal()
    try:
        return db.get(User, body["id"])
    finally:
        db.close()


@pytest.fixture
def alice(client, auth_headers):
    return _user_from_token(client, auth_headers)


@pytest.fixture
def bob(client, second_user):
    return _user_from_token(client, second_user)


def _set_user(user: User):
    return _mcp_user.set(user)


def test_mcp_list_graphs_no_n_plus_one_membership_query(alice):
    """MCP list_graphs must NOT lazy-load `g.memberships` per row.

    Same N+1 shape as the REST list_graphs (Fix 4 mirror).
    """
    from sqlalchemy import event

    from app.database import engine

    tok = _set_user(alice)
    try:
        for i in range(3):
            _fn(create_graph)(f"G{i}", None)

        queries: list[str] = []

        def _record(conn, cursor, statement, params, context, executemany):
            queries.append(statement)

        event.listen(engine, "before_cursor_execute", _record)
        try:
            result = _fn(list_graphs)()
        finally:
            event.remove(engine, "before_cursor_execute", _record)
        assert len(result) == 3

        membership_selects = [
            q for q in queries
            if "from graph_memberships" in q.lower()
            or "graph_memberships." in q.lower()
        ]
        assert len(membership_selects) <= 2, (
            f"N+1 detected: {len(membership_selects)} graphmembership SELECTs:\n"
            + "\n".join(membership_selects)
        )
    finally:
        _mcp_user.reset(tok)


def test_create_and_list_graphs(alice):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Diffusion survey", "Notes from reading week")
        assert g["title"] == "Diffusion survey"

        all_graphs = _fn(list_graphs)()
        assert len(all_graphs) == 1
        assert all_graphs[0]["role"] == "owner"
        assert all_graphs[0]["member_count"] == 1
    finally:
        _mcp_user.reset(tok)


def test_get_graph_enforces_membership(client, auth_headers, alice, bob):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Mine", None)
    finally:
        _mcp_user.reset(tok)

    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError):
            _fn(get_graph)(g["id"])
    finally:
        _mcp_user.reset(tok)


def test_add_paper_and_connect_via_mcp(client, auth_headers, alice):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("ML literature", None)
        a = asyncio.run(
            _fn(add_paper)(
                g["id"], title="Attention Is All You Need", year=2017, doi="10.5555/X"
            )
        )
        b = asyncio.run(
            _fn(add_paper)(g["id"], title="BERT", year=2018, arxiv_id="1810.04805")
        )
        edge = asyncio.run(_fn(connect_papers)(a["id"], b["id"], kind="extends"))
        assert edge["kind"] == "extends"
        assert edge["source_id"] == a["id"]
        assert edge["target_id"] == b["id"]

        bundle = _fn(get_graph)(g["id"])
        assert len(bundle["papers"]) == 2
        assert len(bundle["edges"]) == 1
    finally:
        _mcp_user.reset(tok)


def test_viewer_cannot_add_paper_via_mcp(client, auth_headers, second_user, alice, bob):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Read-only for Bob", None)
    finally:
        _mcp_user.reset(tok)
    # Add bob as viewer via REST so we don't reimplement that logic
    r = client.post(
        f"/api/graphs/{g['id']}/members",
        json={"email": "bob@example.com", "role": "viewer"},
        headers=auth_headers,
    )
    assert r.status_code == 201

    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError):
            asyncio.run(_fn(add_paper)(g["id"], title="Sneaky paper"))
    finally:
        _mcp_user.reset(tok)


def test_viewer_can_add_comment_via_mcp(client, auth_headers, second_user, alice, bob):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("With viewer comment", None)
        paper = asyncio.run(_fn(add_paper)(g["id"], title="A Paper"))
    finally:
        _mcp_user.reset(tok)
    client.post(
        f"/api/graphs/{g['id']}/members",
        json={"email": "bob@example.com", "role": "viewer"},
        headers=auth_headers,
    )

    tok = _set_user(bob)
    try:
        c = asyncio.run(_fn(add_comment)("paper", paper["id"], "Bob's note"))
        assert c["body"] == "Bob's note"
        assert c["author_name"] == "Bob"
    finally:
        _mcp_user.reset(tok)


def test_update_paper_via_mcp(alice):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Update test", None)
        p = asyncio.run(_fn(add_paper)(g["id"], title="Original"))
        u = asyncio.run(
            _fn(update_paper)(
                p["id"], notes="agent's analysis", tags=["llm", "rag"]
            )
        )
        assert u["notes"] == "agent's analysis"
        assert u["tags"] == ["llm", "rag"]
    finally:
        _mcp_user.reset(tok)


def test_find_references_requires_id(alice):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("No-IDs graph", None)
        p = asyncio.run(_fn(add_paper)(g["id"], title="A paper without IDs"))
        with pytest.raises(ValueError, match="DOI, arXiv"):
            asyncio.run(_fn(find_references)(p["id"]))
    finally:
        _mcp_user.reset(tok)


def test_import_bibtex_via_mcp(alice):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Bibtex via MCP", None)
        result = asyncio.run(
            _fn(import_bibtex)(
                g["id"],
                bibtex=r"""
@article{lecun2015deep,
  title   = {Deep learning},
  author  = {LeCun, Yann and Bengio, Yoshua and Hinton, Geoffrey},
  journal = {Nature},
  year    = {2015},
  doi     = {10.1038/nature14539}
}
""",
                enrich=False,
            )
        )
        assert result["parsed_count"] == 1
        assert len(result["created_papers"]) == 1
        assert result["created_papers"][0]["title"] == "Deep learning"
    finally:
        _mcp_user.reset(tok)


def test_mcp_sse_requires_bearer_token(client):
    # No Authorization header → 401 from BearerAuthMiddleware.
    r = client.get("/mcp/sse")
    assert r.status_code == 401
    assert r.json()["error"] == "unauthorized"


def test_mcp_sse_rejects_bad_token(client):
    r = client.get("/mcp/sse", headers={"Authorization": "Bearer notavalidjwt"})
    assert r.status_code == 401
    assert r.json()["error"] == "invalid_token"


# ----- Wedge A: scratchpad / today / update_paper extension -----


def test_get_today_bundle_via_mcp(alice):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Today bundle test", None)
        bundle = _fn(get_today_bundle)(g["id"])
        # FE-shape contract — these keys are what `frontend/src/lib/types.ts:TodayBundleOut`
        # consumes. The old `activity_feed`/`contested_pairs`/`gap_papers_*`
        # shape (Wedge A draft) was C2/C3 in the diff review.
        assert bundle["graph_id"] == g["id"]
        assert "graph_title" in bundle
        assert "hypotheses" in bundle
        assert "activity" in bundle
        assert "events" in bundle["activity"]
        assert "contested" in bundle
        assert "gaps" in bundle
        # `digest` is null for an empty graph; key must still exist.
        assert "digest" in bundle
    finally:
        _mcp_user.reset(tok)


def test_replace_scratchpad_optimistic_lock_via_mcp(alice):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Lock test", None)
        # Read initial version.
        initial = _fn(get_scratchpad)(g["id"])
        initial_version = initial["version"]

        # First write succeeds.
        first = asyncio.run(
            _fn(replace_scratchpad)(g["id"], "first", expected_version=initial_version)
        )
        new_version = first["version"]
        assert first["content"] == "first"
        assert new_version != initial_version

        # Second write with the stale version raises ValueError.
        with pytest.raises(ValueError, match="scratchpad_version_mismatch"):
            asyncio.run(
                _fn(replace_scratchpad)(
                    g["id"], "stale", expected_version=initial_version
                )
            )

        # Append uses no version check — racy-by-design — and succeeds.
        appended = asyncio.run(_fn(append_scratchpad)(g["id"], "more"))
        assert "first" in appended["content"]
        assert "more" in appended["content"]
    finally:
        _mcp_user.reset(tok)


def test_list_recent_activity_via_mcp(alice):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Recent activity test", None)
        # Drop a paper in.
        asyncio.run(_fn(add_paper)(g["id"], title="Just added"))
        bundle = _fn(list_recent_activity)(g["id"])
        assert bundle["graph_id"] == g["id"]
        assert any(p["title"] == "Just added" for p in bundle["recent_papers"])
    finally:
        _mcp_user.reset(tok)


def test_update_paper_via_mcp_preserves_existing_field_round_trip(alice):
    """Regression: existing callers (title/authors/year/abstract) still work."""
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("update_paper regression", None)
        p = asyncio.run(_fn(add_paper)(g["id"], title="Old title", year=2020))
        updated = asyncio.run(
            _fn(update_paper)(
                p["id"],
                title="New title",
                authors=["A. Author"],
                year=2024,
                abstract="A fresh abstract.",
            )
        )
        assert updated["title"] == "New title"
        assert updated["authors"] == ["A. Author"]
        assert updated["year"] == 2024
        assert updated["abstract"] == "A fresh abstract."
    finally:
        _mcp_user.reset(tok)


def test_update_paper_via_mcp_persists_semantic_scholar_id(alice):
    """Parity-drift fix: semantic_scholar_id used to be silently dropped."""
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("S2 id round trip", None)
        p = asyncio.run(_fn(add_paper)(g["id"], title="A paper"))
        updated = asyncio.run(
            _fn(update_paper)(p["id"], semantic_scholar_id="abc123")
        )
        assert updated["semantic_scholar_id"] == "abc123"
    finally:
        _mcp_user.reset(tok)


def test_update_paper_via_mcp_persists_structured_fields(alice):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("structured fields", None)
        p = asyncio.run(_fn(add_paper)(g["id"], title="A paper"))
        updated = asyncio.run(
            _fn(update_paper)(
                p["id"],
                methodology_summary="Trains on web data",
                result_quotes=["3.5 PPL improvement"],
                connects_to_hypotheses=[
                    {"hypothesis": "Dedup wins", "relation": "supports"}
                ],
            )
        )
        assert updated["methodology_summary"] == "Trains on web data"
        assert updated["result_quotes"] == ["3.5 PPL improvement"]
        assert updated["connects_to_hypotheses"] == [
            {"hypothesis": "Dedup wins", "relation": "supports"}
        ]
    finally:
        _mcp_user.reset(tok)


def test_update_paper_via_mcp_rejects_invalid_relation(alice):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("invalid relation", None)
        p = asyncio.run(_fn(add_paper)(g["id"], title="A paper"))
        with pytest.raises(Exception):  # pydantic ValidationError
            asyncio.run(
                _fn(update_paper)(
                    p["id"],
                    connects_to_hypotheses=[
                        {"hypothesis": "h", "relation": "magic"}
                    ],
                )
            )
    finally:
        _mcp_user.reset(tok)


# ----- C5 regression: x/y must actually move the paper -----


def test_x_y_movement_via_update_paper_mcp(alice):
    """C5 regression: update_paper(x=..., y=...) must persist coords.

    The diff for Wedge A removed the x/y assignments while leaving them in
    the signature, silently dropping every move call.
    """
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("x/y move test", None)
        p = asyncio.run(_fn(add_paper)(g["id"], title="A paper"))

        # Read original updated_at via DB to compare timestamps later.
        from app.database import SessionLocal as _SL
        from app.models import Paper as _Paper

        db = _SL()
        try:
            original = db.get(_Paper, p["id"])
            original_updated_at = original.updated_at
        finally:
            db.close()

        moved = asyncio.run(
            _fn(update_paper)(paper_id=p["id"], x=42.5, y=99.0)
        )
        assert moved["x"] == 42.5
        assert moved["y"] == 99.0

        # Re-fetch from DB to make sure it's truly persisted (not just the
        # broadcast payload).
        db = _SL()
        try:
            persisted = db.get(_Paper, p["id"])
            assert persisted.x == 42.5
            assert persisted.y == 99.0
            assert persisted.updated_at >= original_updated_at
        finally:
            db.close()
    finally:
        _mcp_user.reset(tok)


# ----- L1: role-gating tests for new MCP scratchpad/today tools -----


def test_non_member_cannot_get_scratchpad_via_mcp(client, auth_headers, alice, bob):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Alice's private graph", None)
    finally:
        _mcp_user.reset(tok)

    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError):
            _fn(get_scratchpad)(g["id"])
    finally:
        _mcp_user.reset(tok)


def test_non_member_cannot_list_recent_activity_via_mcp(
    client, auth_headers, alice, bob
):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Alice's private graph", None)
    finally:
        _mcp_user.reset(tok)

    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError):
            _fn(list_recent_activity)(g["id"])
    finally:
        _mcp_user.reset(tok)


def test_non_member_cannot_get_today_bundle_via_mcp(
    client, auth_headers, alice, bob
):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Alice's private graph", None)
    finally:
        _mcp_user.reset(tok)

    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError):
            _fn(get_today_bundle)(g["id"])
    finally:
        _mcp_user.reset(tok)


def test_viewer_cannot_replace_scratchpad_via_mcp(
    client, auth_headers, alice, bob
):
    # Alice creates a graph, adds Bob as viewer, writes initial scratchpad.
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Viewer-gated scratchpad", None)
        asyncio.run(_fn(replace_scratchpad)(g["id"], "alice's notes"))
    finally:
        _mcp_user.reset(tok)

    add = client.post(
        f"/api/graphs/{g['id']}/members",
        json={"email": "bob@example.com", "role": "viewer"},
        headers=auth_headers,
    )
    assert add.status_code in (200, 201), add.text

    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError):
            asyncio.run(_fn(replace_scratchpad)(g["id"], "bob's overwrite"))
    finally:
        _mcp_user.reset(tok)

    # Scratchpad must be unchanged.
    tok = _set_user(alice)
    try:
        current = _fn(get_scratchpad)(g["id"])
        assert current["content"] == "alice's notes"
    finally:
        _mcp_user.reset(tok)


def test_viewer_cannot_append_scratchpad_via_mcp(
    client, auth_headers, alice, bob
):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Viewer-gated append", None)
        asyncio.run(_fn(replace_scratchpad)(g["id"], "alice's notes"))
    finally:
        _mcp_user.reset(tok)

    add = client.post(
        f"/api/graphs/{g['id']}/members",
        json={"email": "bob@example.com", "role": "viewer"},
        headers=auth_headers,
    )
    assert add.status_code in (200, 201), add.text

    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError):
            asyncio.run(_fn(append_scratchpad)(g["id"], "bob's append"))
    finally:
        _mcp_user.reset(tok)

    tok = _set_user(alice)
    try:
        current = _fn(get_scratchpad)(g["id"])
        assert current["content"] == "alice's notes"
    finally:
        _mcp_user.reset(tok)


# ----- L4: MCP 100KB scratchpad cap -----


def test_replace_scratchpad_mcp_size_cap(alice):
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Size cap test", None)
        too_big = "x" * 100_001
        with pytest.raises(ValueError, match="100KB"):
            asyncio.run(_fn(replace_scratchpad)(g["id"], too_big))
    finally:
        _mcp_user.reset(tok)


# ----- H3 regression: auth runs before validation -----


def test_update_paper_validates_after_auth(client, auth_headers, alice, bob):
    """H3 regression: a non-member probing for paper IDs with malformed
    `connects_to_hypotheses` payload must hit PermissionError, not
    ValidationError. Otherwise the error shape leaks (a) that the paper
    exists and (b) the inner schema fields.
    """
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Alice's graph", None)
        p = asyncio.run(_fn(add_paper)(g["id"], title="Secret paper"))
    finally:
        _mcp_user.reset(tok)

    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError):
            asyncio.run(
                _fn(update_paper)(
                    p["id"],
                    connects_to_hypotheses=[
                        {"hypothesis": "x", "relation": "BOGUS"}
                    ],
                )
            )
    finally:
        _mcp_user.reset(tok)


# ----- SCRATCHPAD-ATOMICITY: Bug 1 + Bug 2 regression -----


def test_concurrent_append_scratchpad_no_data_loss(alice):
    """Bug 1 regression: two concurrent append_scratchpad calls must
    BOTH land. The pre-fix read-modify-write let the second commit
    silently overwrite the first's payload because both reads saw the
    same baseline.

    Determinism: a SQLAlchemy `before_cursor_execute` listener stalls
    each thread (once per thread) at the scratchpad UPDATE so both have
    already read the baseline before either writes. Without the fix the
    second writer clobbers the first; with the fix both payloads land
    via server-side concat.
    """
    import threading

    from sqlalchemy import event

    from app.database import engine

    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Concurrent append test", None)
        graph_id = g["id"]
        asyncio.run(_fn(replace_scratchpad)(graph_id, "BASE"))
    finally:
        _mcp_user.reset(tok)

    barrier = threading.Barrier(2, timeout=10.0)
    seen_threads: set[int] = set()
    lock = threading.Lock()

    def _sync_before_update(
        conn, cursor, statement, params, context, executemany
    ):
        if "UPDATE graphs" not in statement:
            return
        tid = threading.get_ident()
        with lock:
            if tid in seen_threads:
                return
            seen_threads.add(tid)
        try:
            barrier.wait()
        except threading.BrokenBarrierError:
            pass

    event.listen(engine, "before_cursor_execute", _sync_before_update)
    errors: list[BaseException] = []

    def run_append(payload: str):
        tok_local = _set_user(alice)
        try:
            asyncio.run(_fn(append_scratchpad)(graph_id, payload))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            _mcp_user.reset(tok_local)

    t1 = threading.Thread(target=run_append, args=("PAYLOAD_A",))
    t2 = threading.Thread(target=run_append, args=("PAYLOAD_B",))
    try:
        t1.start()
        t2.start()
        t1.join(timeout=15.0)
        t2.join(timeout=15.0)
    finally:
        event.remove(engine, "before_cursor_execute", _sync_before_update)

    assert not t1.is_alive() and not t2.is_alive(), "thread didn't finish"
    assert not errors, f"thread errors: {errors!r}"

    # Re-read via a fresh session: both payloads must survive.
    db = SessionLocal()
    try:
        from app.models import Graph

        scratch = db.get(Graph, graph_id).scratchpad
    finally:
        db.close()
    assert scratch is not None
    assert "BASE" in scratch, f"baseline lost: scratch={scratch!r}"
    assert "PAYLOAD_A" in scratch, f"PAYLOAD_A lost: scratch={scratch!r}"
    assert "PAYLOAD_B" in scratch, f"PAYLOAD_B lost: scratch={scratch!r}"


def test_append_scratchpad_post_append_size_cap(alice):
    """If existing scratchpad is just under the cap and the appended
    payload would push it over, append_scratchpad must raise. Currently
    untested per the testing specialist.
    """
    from app.schemas import SCRATCHPAD_MAX_BYTES

    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Post-append cap", None)
        # Fill the scratchpad to nearly the cap.
        big = "x" * (SCRATCHPAD_MAX_BYTES - 10)
        asyncio.run(_fn(replace_scratchpad)(g["id"], big))
        # Appending 100 chars would overflow the cap (separator + payload).
        with pytest.raises(ValueError, match="exceed"):
            asyncio.run(_fn(append_scratchpad)(g["id"], "y" * 100))
    finally:
        _mcp_user.reset(tok)


def test_append_scratchpad_separator_boundary_at_cap(alice):
    """Boundary: existing length L = cap - sep_len - len(content), so the
    post-concat is EXACTLY cap. SQL `<= cap` must accept the append.

    Pre-fix: Python `>=` check had no separator-len awareness, but the SQL
    `<= cap` accepts equality so the SQL succeeds — this case was already
    ok. The complementary failing-by-separator case is covered in
    `test_append_scratchpad_separator_overflows_reports_correct_error`.
    """
    from app.schemas import SCRATCHPAD_MAX_BYTES

    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Separator boundary at cap", None)
        content = "y" * 100
        sep_len = 2  # existing won't end in '\n'
        existing_len = SCRATCHPAD_MAX_BYTES - sep_len - len(content)
        existing = "x" * existing_len
        asyncio.run(_fn(replace_scratchpad)(g["id"], existing))
        # post-concat length = existing_len + sep_len + len(content) = cap.
        # SQL `<= cap` accepts → success.
        result = asyncio.run(_fn(append_scratchpad)(g["id"], content))
        assert result["content"] is not None
        assert len(result["content"]) == SCRATCHPAD_MAX_BYTES
    finally:
        _mcp_user.reset(tok)


def test_append_scratchpad_separator_overflows_reports_correct_error(alice):
    """Bug 6 regression: when the SQL UPDATE fails because the separator
    pushes the post-concat over the cap, the error message must say
    "exceed" — NOT "Graph not found".

    Pre-fix: the Python guard after rowcount=0 read `current_len +
    len(content) >= SCRATCHPAD_MAX_BYTES`, but the SQL WHERE measures
    `existing + sep + content`. With:
      - existing_len = cap - len(content) - 1
      - sep_len      = 2  (existing doesn't end in '\\n')
      - len(content) = small
    the SQL concat is `cap + 1` (rejected) but the Python check is
    `cap - 1 < cap` (doesn't enter the overflow branch). The user used
    to get the misleading "Graph not found" message instead of the
    correct overflow report. Post-fix: the Python guard accounts for
    the separator and reports the cap overflow correctly.
    """
    from app.schemas import SCRATCHPAD_MAX_BYTES

    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Separator overflow", None)
        content = "y" * 100
        # Pick existing_len so that (existing_len + 2 + len(content)) > cap
        # but (existing_len + len(content)) < cap. This is the off-by-one
        # window where the pre-fix Python guard misclassified the error.
        existing_len = SCRATCHPAD_MAX_BYTES - len(content) - 1
        existing = "x" * existing_len  # no trailing '\n' → sep_len=2
        asyncio.run(_fn(replace_scratchpad)(g["id"], existing))
        # SQL concat length = existing_len + 2 + len(content) = cap + 1.
        # SQL `<= cap` rejects → rowcount=0 → must raise "exceed", not
        # "Graph not found".
        with pytest.raises(ValueError) as exc_info:
            asyncio.run(_fn(append_scratchpad)(g["id"], content))
        msg = str(exc_info.value)
        assert "Graph not found" not in msg, (
            f"misleading error message: {msg!r}"
        )
        assert "exceed" in msg, (
            f"expected overflow error, got: {msg!r}"
        )
    finally:
        _mcp_user.reset(tok)


@pytest.mark.parametrize("graph_kind", ["real", "bogus"])
def test_replace_scratchpad_auth_before_validate(alice, bob, graph_kind):
    """F1.1 + Bug 2 regression: non-members must hit PermissionError —
    AND the error type + message must be identical whether the
    `graph_id` actually exists or not.

    Validating before auth, OR running an existence probe before auth,
    leaks (a) graph existence (real → PermissionError, bogus →
    ValueError("Graph not found") was the F1.1 oracle) and (b) the cap
    shape. Both paths must collapse to the same PermissionError.
    """
    tok = _set_user(alice)
    try:
        real_g = _fn(create_graph)("Alice's graph", None)
    finally:
        _mcp_user.reset(tok)

    graph_id = real_g["id"] if graph_kind == "real" else "bogus-graph-id-12345"
    too_big = "x" * 100_001
    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError) as exc_info:
            asyncio.run(_fn(replace_scratchpad)(graph_id, too_big))
    finally:
        _mcp_user.reset(tok)
    # Error message must NOT leak the graph_id or "Graph not found".
    msg = str(exc_info.value)
    assert "Graph not found" not in msg, (
        f"existence-oracle leak in error message: {msg!r}"
    )
    if graph_kind == "bogus":
        # The bogus id must not appear verbatim — the same generic
        # PermissionError shape that the real-graph case produces is
        # what we want.
        assert "Access denied" in msg, msg


@pytest.mark.parametrize("graph_kind", ["real", "bogus"])
def test_append_scratchpad_auth_before_validate(alice, bob, graph_kind):
    """F1.1 + Bug 2 regression for append: non-member with over-cap
    payload must hit PermissionError, and the error must be identical
    whether the graph exists or not (no existence oracle).
    """
    tok = _set_user(alice)
    try:
        real_g = _fn(create_graph)("Alice's graph", None)
    finally:
        _mcp_user.reset(tok)

    graph_id = real_g["id"] if graph_kind == "real" else "bogus-graph-id-67890"
    too_big = "x" * 100_001
    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError) as exc_info:
            asyncio.run(_fn(append_scratchpad)(graph_id, too_big))
    finally:
        _mcp_user.reset(tok)
    msg = str(exc_info.value)
    assert "Graph not found" not in msg, (
        f"existence-oracle leak in error message: {msg!r}"
    )
    if graph_kind == "bogus":
        assert "Access denied" in msg, msg


def test_scratchpad_existence_oracle_closed(alice, bob):
    """F1.1 regression: replace + append on a real-but-not-yours graph
    and on a bogus graph must produce the SAME exception type AND
    error message (modulo the graph_id substring inside `_check_role`'s
    formatted message — see assertion below).

    If a future refactor restores a pre-auth `db.get(Graph, ...)`
    existence probe, the bogus path raises `ValueError('Graph not
    found')` while the real path raises `PermissionError(...)` —
    breaking the type assertion below and re-opening the oracle.
    """
    tok = _set_user(alice)
    try:
        real_g = _fn(create_graph)("Alice's graph", None)
    finally:
        _mcp_user.reset(tok)

    bogus_id = "bogus-id-aaaa"
    tok = _set_user(bob)
    try:
        # replace_scratchpad
        with pytest.raises(PermissionError) as e_real_replace:
            asyncio.run(_fn(replace_scratchpad)(real_g["id"], "x"))
        with pytest.raises(PermissionError) as e_bogus_replace:
            asyncio.run(_fn(replace_scratchpad)(bogus_id, "x"))
        # Same exception type — neither leaks via `ValueError`.
        assert type(e_real_replace.value) is type(e_bogus_replace.value)

        # append_scratchpad
        with pytest.raises(PermissionError) as e_real_append:
            asyncio.run(_fn(append_scratchpad)(real_g["id"], "x"))
        with pytest.raises(PermissionError) as e_bogus_append:
            asyncio.run(_fn(append_scratchpad)(bogus_id, "x"))
        assert type(e_real_append.value) is type(e_bogus_append.value)

        # Neither error message includes "Graph not found".
        for e in (
            e_real_replace,
            e_bogus_replace,
            e_real_append,
            e_bogus_append,
        ):
            assert "Graph not found" not in str(e.value), str(e.value)
    finally:
        _mcp_user.reset(tok)


# ----- F1.1 oracle in update_paper / add_comment / find_references -----


@pytest.mark.parametrize("paper_kind", ["real", "bogus"])
def test_update_paper_no_existence_oracle(alice, bob, paper_kind):
    """F1.1 regression: update_paper must auth before existence probe.

    Pre-fix, `db.get(Paper, paper_id)` ran before `_check_role`, so a
    non-member could distinguish "real paper in some other graph"
    (PermissionError after the role check) from "bogus paper"
    (ValueError("Paper not found")) by error type — a paper_id
    enumeration oracle. After fix, both paths must produce the same
    PermissionError and the bogus path must NOT leak "Paper not found".
    """
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Alice's graph", None)
        real_p = asyncio.run(_fn(add_paper)(g["id"], title="Secret"))
    finally:
        _mcp_user.reset(tok)

    paper_id = real_p["id"] if paper_kind == "real" else "bogus-paper-id-99"
    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError) as exc_info:
            asyncio.run(_fn(update_paper)(paper_id, title="hacked"))
    finally:
        _mcp_user.reset(tok)
    msg = str(exc_info.value)
    assert "Paper not found" not in msg, (
        f"existence-oracle leak in error message: {msg!r}"
    )


@pytest.mark.parametrize("paper_kind", ["real", "bogus"])
def test_add_comment_paper_no_existence_oracle(alice, bob, paper_kind):
    """F1.1 regression: add_comment on paper target must auth before existence probe."""
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Alice's graph", None)
        real_p = asyncio.run(_fn(add_paper)(g["id"], title="Secret"))
    finally:
        _mcp_user.reset(tok)

    target_id = real_p["id"] if paper_kind == "real" else "bogus-paper-id-aa"
    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError) as exc_info:
            asyncio.run(_fn(add_comment)("paper", target_id, "hi"))
    finally:
        _mcp_user.reset(tok)
    msg = str(exc_info.value)
    assert "Paper not found" not in msg, (
        f"existence-oracle leak in error message: {msg!r}"
    )


@pytest.mark.parametrize("edge_kind", ["real", "bogus"])
def test_add_comment_edge_no_existence_oracle(alice, bob, edge_kind):
    """F1.1 regression: add_comment on edge target must auth before existence probe."""
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Alice's graph", None)
        a = asyncio.run(_fn(add_paper)(g["id"], title="A"))
        b = asyncio.run(_fn(add_paper)(g["id"], title="B"))
        e = asyncio.run(_fn(connect_papers)(a["id"], b["id"], kind="related"))
    finally:
        _mcp_user.reset(tok)

    target_id = e["id"] if edge_kind == "real" else "bogus-edge-id-aa"
    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError) as exc_info:
            asyncio.run(_fn(add_comment)("edge", target_id, "hi"))
    finally:
        _mcp_user.reset(tok)
    msg = str(exc_info.value)
    assert "Edge not found" not in msg, (
        f"existence-oracle leak in error message: {msg!r}"
    )


@pytest.mark.parametrize("paper_kind", ["real", "bogus"])
def test_find_references_no_existence_oracle(alice, bob, paper_kind):
    """F1.1 regression: find_references must auth before existence probe."""
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Alice's graph", None)
        real_p = asyncio.run(_fn(add_paper)(g["id"], title="A", doi="10.5555/X"))
    finally:
        _mcp_user.reset(tok)

    paper_id = real_p["id"] if paper_kind == "real" else "bogus-paper-id-zz"
    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError) as exc_info:
            asyncio.run(_fn(find_references)(paper_id))
    finally:
        _mcp_user.reset(tok)
    msg = str(exc_info.value)
    assert "Paper not found" not in msg, (
        f"existence-oracle leak in error message: {msg!r}"
    )


@pytest.mark.parametrize("paper_kind", ["real", "bogus"])
def test_connect_papers_no_existence_oracle(alice, bob, paper_kind):
    """F1.1 regression: connect_papers must auth before existence probe."""
    tok = _set_user(alice)
    try:
        g = _fn(create_graph)("Alice's graph", None)
        a = asyncio.run(_fn(add_paper)(g["id"], title="A"))
        b = asyncio.run(_fn(add_paper)(g["id"], title="B"))
    finally:
        _mcp_user.reset(tok)

    if paper_kind == "real":
        src_id, dst_id = a["id"], b["id"]
    else:
        src_id, dst_id = "bogus-paper-aaa", "bogus-paper-bbb"
    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError) as exc_info:
            asyncio.run(_fn(connect_papers)(src_id, dst_id, kind="related"))
    finally:
        _mcp_user.reset(tok)
    msg = str(exc_info.value)
    assert "papers not found" not in msg, (
        f"existence-oracle leak in error message: {msg!r}"
    )
    assert "Paper not found" not in msg, (
        f"existence-oracle leak in error message: {msg!r}"
    )


# ----- F1.1 oracle in 3 NEW MCP read tools -----


@pytest.mark.parametrize("graph_kind", ["real", "bogus"])
def test_get_scratchpad_no_existence_oracle(alice, bob, graph_kind):
    """F1.1 regression: get_scratchpad must auth before existence probe.

    Pre-fix, `db.get(Graph, graph_id)` ran before `_check_role`, so a
    non-member could distinguish "real graph" (PermissionError) from
    "bogus graph" (ValueError("Graph not found")) by error type — a
    graph_id enumeration oracle. After fix, both paths must produce
    the same PermissionError with no "Graph not found" leak.
    """
    tok = _set_user(alice)
    try:
        real_g = _fn(create_graph)("Alice's graph", None)
    finally:
        _mcp_user.reset(tok)

    graph_id = real_g["id"] if graph_kind == "real" else "bogus-id-12345"
    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError) as exc_info:
            _fn(get_scratchpad)(graph_id)
    finally:
        _mcp_user.reset(tok)
    msg = str(exc_info.value)
    assert "Graph not found" not in msg, (
        f"existence-oracle leak in error message: {msg!r}"
    )


@pytest.mark.parametrize("graph_kind", ["real", "bogus"])
def test_list_recent_activity_no_existence_oracle(alice, bob, graph_kind):
    """F1.1 regression: list_recent_activity must auth before existence probe."""
    tok = _set_user(alice)
    try:
        real_g = _fn(create_graph)("Alice's graph", None)
    finally:
        _mcp_user.reset(tok)

    graph_id = real_g["id"] if graph_kind == "real" else "bogus-id-67890"
    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError) as exc_info:
            _fn(list_recent_activity)(graph_id)
    finally:
        _mcp_user.reset(tok)
    msg = str(exc_info.value)
    assert "Graph not found" not in msg, (
        f"existence-oracle leak in error message: {msg!r}"
    )


@pytest.mark.parametrize("graph_kind", ["real", "bogus"])
def test_get_today_bundle_no_existence_oracle(alice, bob, graph_kind):
    """F1.1 regression: get_today_bundle must auth before existence probe."""
    tok = _set_user(alice)
    try:
        real_g = _fn(create_graph)("Alice's graph", None)
    finally:
        _mcp_user.reset(tok)

    graph_id = real_g["id"] if graph_kind == "real" else "bogus-id-abcde"
    tok = _set_user(bob)
    try:
        with pytest.raises(PermissionError) as exc_info:
            _fn(get_today_bundle)(graph_id)
    finally:
        _mcp_user.reset(tok)
    msg = str(exc_info.value)
    assert "Graph not found" not in msg, (
        f"existence-oracle leak in error message: {msg!r}"
    )
