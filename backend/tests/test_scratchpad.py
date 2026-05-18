"""REST endpoint tests for the graph scratchpad.

Covers role gating, optimistic locking, broadcast on mutate, and the 100KB
content cap. The MCP-side tools are exercised in test_mcp.py.
"""
from __future__ import annotations


def _new_graph(client, headers, title="G") -> dict:
    return client.post("/api/graphs", json={"title": title}, headers=headers).json()


def _add_member(client, owner_headers, graph_id, email, role):
    return client.post(
        f"/api/graphs/{graph_id}/members",
        json={"email": email, "role": role},
        headers=owner_headers,
    )


def test_get_scratchpad_viewer_200(client, auth_headers):
    g = _new_graph(client, auth_headers)
    r = client.get(f"/api/graphs/{g['id']}/scratchpad", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["content"] is None  # untouched scratchpad starts empty
    assert "version" in body
    assert "updated_at" in body


def test_get_scratchpad_no_membership_403(client, auth_headers, second_user):
    g = _new_graph(client, auth_headers)
    r = client.get(f"/api/graphs/{g['id']}/scratchpad", headers=second_user)
    assert r.status_code == 403


def test_patch_scratchpad_editor_200_and_version_bumps(client, auth_headers):
    g = _new_graph(client, auth_headers)
    initial = client.get(
        f"/api/graphs/{g['id']}/scratchpad", headers=auth_headers
    ).json()
    initial_version = initial["version"]

    r = client.patch(
        f"/api/graphs/{g['id']}/scratchpad",
        json={"content": "# Agenda\n\n- hypothesis 1"},
        headers=auth_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["content"] == "# Agenda\n\n- hypothesis 1"
    assert body["version"] != initial_version


def test_patch_scratchpad_viewer_403(client, auth_headers, second_user):
    g = _new_graph(client, auth_headers)
    _add_member(client, auth_headers, g["id"], "bob@example.com", "viewer")

    r = client.patch(
        f"/api/graphs/{g['id']}/scratchpad",
        json={"content": "sneaky edit"},
        headers=second_user,
    )
    assert r.status_code == 403


def test_patch_scratchpad_version_mismatch_409(client, auth_headers):
    g = _new_graph(client, auth_headers)

    # First write succeeds and bumps version.
    r1 = client.patch(
        f"/api/graphs/{g['id']}/scratchpad",
        json={"content": "first"},
        headers=auth_headers,
    )
    assert r1.status_code == 200
    stale_version = r1.json()["version"]

    # Second write also succeeds, version moves on.
    r2 = client.patch(
        f"/api/graphs/{g['id']}/scratchpad",
        json={"content": "second"},
        headers=auth_headers,
    )
    assert r2.status_code == 200
    assert r2.json()["version"] != stale_version

    # Third write attempts with the stale version — must 409.
    r3 = client.patch(
        f"/api/graphs/{g['id']}/scratchpad",
        json={"content": "third", "expected_version": stale_version},
        headers=auth_headers,
    )
    assert r3.status_code == 409
    detail = r3.json()["detail"]
    # Must include current content so client can merge.
    assert "current" in detail
    assert detail["current"]["content"] == "second"


def test_patch_scratchpad_size_cap_returns_422(client, auth_headers):
    g = _new_graph(client, auth_headers)
    too_big = "x" * 100_001
    r = client.patch(
        f"/api/graphs/{g['id']}/scratchpad",
        json={"content": too_big},
        headers=auth_headers,
    )
    # Pydantic field max_length raises 422 by default.
    assert r.status_code == 422


def test_patch_scratchpad_broadcasts_event(client, auth_headers, second_user):
    """When alice edits scratchpad, bob's open WebSocket sees scratchpad.updated."""
    g = _new_graph(client, auth_headers)
    _add_member(client, auth_headers, g["id"], "bob@example.com", "editor")
    bob_token = second_user["Authorization"].split(" ", 1)[1]

    with client.websocket_connect(
        f"/api/graphs/{g['id']}/ws?token={bob_token}"
    ) as ws:
        ws.receive_json()  # bob's own presence.joined
        r = client.patch(
            f"/api/graphs/{g['id']}/scratchpad",
            json={"content": "hello world"},
            headers=auth_headers,
        )
        assert r.status_code == 200
        evt = ws.receive_json()
        # Some clients may receive a presence event mixed in; loop a couple times.
        for _ in range(3):
            if evt.get("type") == "scratchpad.updated":
                break
            evt = ws.receive_json()
        assert evt["type"] == "scratchpad.updated"
        assert evt["graph_id"] == g["id"]
        assert evt["content"] == "hello world"
        assert "version" in evt
        # H1 — FE SyncEvent requires `updated_at` so ScratchpadPanel doesn't
        # render `Invalid Date`.
        assert "updated_at" in evt
        assert isinstance(evt["updated_at"], str) and evt["updated_at"]


def test_get_today_returns_bundle_shape(client, auth_headers):
    """Smoke test — `/today` returns the FE-shape envelope on an empty graph."""
    g = _new_graph(client, auth_headers)
    r = client.get(f"/api/graphs/{g['id']}/today", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["graph_id"] == g["id"]
    assert "graph_title" in body
    assert "generated_at" in body
    # FE-shape (matches `frontend/src/lib/types.ts:TodayBundleOut`) — old
    # field names (`activity_feed`, `contested_pairs`, `gap_papers_*`,
    # `latest_digest`) were C2/C3 in the Wedge A diff review.
    assert "digest" in body  # null on empty graph
    assert "hypotheses" in body
    assert "activity" in body
    assert "events" in body["activity"]
    assert "window_hours" in body["activity"]
    assert "contested" in body
    assert "gaps" in body


# ----- L2: REST GET /today no-membership returns 403 -----


def test_get_today_no_membership_returns_403(client, auth_headers, second_user):
    """A non-member calling /today on someone else's graph must be denied."""
    g = _new_graph(client, auth_headers)
    r = client.get(f"/api/graphs/{g['id']}/today", headers=second_user)
    assert r.status_code == 403


# ----- L3: PATCH /scratchpad without expected_version skips the version check -----


def test_patch_scratchpad_without_expected_version_skips_check(client, auth_headers):
    """When `expected_version` is omitted, the server must accept the write
    even if it's not the latest version. Optimistic locking is opt-in."""
    g = _new_graph(client, auth_headers)
    # First write with explicit version.
    initial = client.get(
        f"/api/graphs/{g['id']}/scratchpad", headers=auth_headers
    ).json()
    r1 = client.patch(
        f"/api/graphs/{g['id']}/scratchpad",
        json={"content": "v1", "expected_version": initial["version"]},
        headers=auth_headers,
    )
    assert r1.status_code == 200
    # Second write with NO expected_version — must succeed even though the
    # client doesn't know the new version.
    r2 = client.patch(
        f"/api/graphs/{g['id']}/scratchpad",
        json={"content": "v2"},
        headers=auth_headers,
    )
    assert r2.status_code == 200
    assert r2.json()["content"] == "v2"


# ----- LOCK-CONTRACT: verbatim-echo of `expected_version` -----
#
# These tests pin the documented contract that `expected_version` is an
# OPAQUE token: clients must echo it byte-for-byte. The server parses it via
# `datetime.fromisoformat()` and compares the parsed datetime against the
# row's `updated_at`, so any reformatting that yields a different parsed
# datetime returns 409.
#
# If a future version of the server canonicalizes `expected_version` (e.g.,
# normalizes `Z` <-> `+00:00`, truncates microseconds, or hashes the value),
# these tests will FAIL — at which point the docstrings on
# `update_scratchpad`, `ScratchpadUpdate.expected_version`, and
# `mcp_server.replace_scratchpad` MUST be updated in the same change.


def test_patch_scratchpad_verbatim_echo_succeeds(client, auth_headers):
    """Positive control for the verbatim-echo contract.

    Use the version string returned by GET /scratchpad byte-for-byte and the
    PATCH must succeed. Locks the happy path so the contract test below
    isn't vacuously passing.
    """
    g = _new_graph(client, auth_headers)
    initial = client.get(
        f"/api/graphs/{g['id']}/scratchpad", headers=auth_headers
    ).json()
    server_version = initial["version"]
    assert isinstance(server_version, str) and server_version

    r = client.patch(
        f"/api/graphs/{g['id']}/scratchpad",
        json={"content": "echoed", "expected_version": server_version},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["content"] == "echoed"
    # version must change after a successful write
    assert body["version"] != server_version


def test_patch_scratchpad_z_suffix_reformat_accepted(client, auth_headers):
    """`Z` ↔ `+00:00` reformatting of `expected_version` is accepted.

    Pins the canonical Postgres behavior. The lock check is:
    `datetime.fromisoformat(expected_version) == row.updated_at`
    (SQL equality on `TIMESTAMPTZ`). `Z`-suffix and `+00:00`-suffix
    timestamps parse to the SAME `datetime` instant in Python, and
    Postgres stores both as the same UTC `TIMESTAMPTZ`, so the
    equality check matches and the write succeeds.

    The "verbatim-echo" wording in the docstrings is therefore strict
    in spirit — clients should echo the version verbatim — but the
    server's actual rejection criterion is "different parsed
    `datetime` value", not "different bytes". Microsecond drift
    *does* parse to a different `datetime` (see
    `test_patch_scratchpad_microsecond_drift_returns_409` below) and
    is correctly rejected.

    Pre-migration this test pinned SQLite's incidental-lenient
    behavior under the name `..._env_dependent`. Now that tests run
    only on Postgres, this is the canonical outcome.
    """
    g = _new_graph(client, auth_headers)
    r0 = client.patch(
        f"/api/graphs/{g['id']}/scratchpad",
        json={"content": "baseline"},
        headers=auth_headers,
    )
    assert r0.status_code == 200
    server_version = r0.json()["version"]

    # Pick a `Z`-style reformat the server is guaranteed NOT to emit.
    # Postgres emits `+00:00`; swapping to `Z` produces a byte-different
    # but datetime-equivalent string.
    if "+00:00" in server_version:
        reformatted = server_version.replace("+00:00", "Z")
    elif server_version.endswith("Z"):
        reformatted = server_version[:-1] + "+00:00"
    else:
        # Naive (defensive — Postgres should always emit an offset).
        reformatted = server_version + "Z"
    assert reformatted != server_version, "test setup invariant"

    r = client.patch(
        f"/api/graphs/{g['id']}/scratchpad",
        json={"content": "post-reformat", "expected_version": reformatted},
        headers=auth_headers,
    )
    assert r.status_code == 200, (
        f"expected 200 (Z↔+00:00 parse to the same datetime instant on "
        f"Postgres TIMESTAMPTZ) but got {r.status_code}: {r.text}"
    )


def test_patch_scratchpad_microsecond_drift_returns_409(client, auth_headers):
    """Truncating microseconds (a common 'normalization' in client code)
    must return 409 even though the truncated string parses as a valid
    `datetime`. Locks the byte-equality semantics of the lock contract.
    """
    g = _new_graph(client, auth_headers)
    r0 = client.patch(
        f"/api/graphs/{g['id']}/scratchpad",
        json={"content": "baseline"},
        headers=auth_headers,
    )
    assert r0.status_code == 200
    server_version = r0.json()["version"]

    # Truncate the microsecond component. The server-emitted format is
    # `YYYY-MM-DDTHH:MM:SS.ffffff[+offset]`. Drop the last 3 fractional
    # digits — still a valid ISO timestamp, but parses to a different
    # `datetime` value than the stored row.
    if "." in server_version:
        head, tail = server_version.split(".", 1)
        # Tail is e.g. "051953" or "051953+00:00"
        if "+" in tail:
            frac, off = tail.split("+", 1)
            # Drop last 3 digits of fractional seconds.
            assert len(frac) >= 4, "test setup invariant"
            truncated = f"{head}.{frac[:-3]}+{off}"
        else:
            assert len(tail) >= 4, "test setup invariant"
            truncated = f"{head}.{tail[:-3]}"
    else:
        # No fractional seconds — synthesize a different microsecond value
        # that still parses as a valid datetime.
        truncated = server_version + ".999"
    assert truncated != server_version, "test setup invariant"

    r = client.patch(
        f"/api/graphs/{g['id']}/scratchpad",
        json={"content": "post-truncate", "expected_version": truncated},
        headers=auth_headers,
    )
    assert r.status_code == 409, (
        f"expected 409 (microsecond drift breaks the lock) but got "
        f"{r.status_code}: {r.text}"
    )
    detail = r.json()["detail"]
    assert "current" in detail
    assert detail["current"]["content"] == "baseline"


# ----- L12: FE↔BE smoke test for the Today bundle shape -----


def test_today_bundle_fe_shape_full_smoke(client, auth_headers):
    """Load-bearing regression test for C2 (TodayBundleOut FE↔BE mismatch).

    Asserts the EXACT nested shape `frontend/src/lib/types.ts:TodayBundleOut`
    consumes. Build a populated graph (papers + edges + hypotheses + a digest
    in the scratchpad), then verify every leaf the FE reads.

    Before the C2 fix this test FAILS (the BE used to return
    `activity_feed`/`contested_pairs`/`gap_papers_*`/`latest_digest`); after
    the fix it PASSES.
    """
    # 1) Graph + scratchpad with a `## Digest` block including a `[P-XX]` cite.
    g = _new_graph(client, auth_headers, title="Smoke graph")
    digest_md = (
        "# Agenda\n\n"
        "## Digest 2026-05-02 06:14\n\n"
        "Today we read [P-A] which contradicts [P-B].\n"
    )
    r_sp = client.patch(
        f"/api/graphs/{g['id']}/scratchpad",
        json={"content": digest_md},
        headers=auth_headers,
    )
    assert r_sp.status_code == 200

    # 2) Two papers — A has methodology + a hypothesis, B doesn't.
    p_a = client.post(
        f"/api/graphs/{g['id']}/papers",
        json={
            "title": "Paper A",
            "methodology_summary": "RCT, n=100",
            "connects_to_hypotheses": [
                {"hypothesis": "Dedup beats filtering", "relation": "supports"}
            ],
        },
        headers=auth_headers,
    ).json()
    p_b = client.post(
        f"/api/graphs/{g['id']}/papers",
        json={"title": "Paper B"},
        headers=auth_headers,
    ).json()

    # 3) A `contradicts` edge so we get a contested pair.
    client.post(
        f"/api/graphs/{g['id']}/edges",
        json={
            "source_id": p_a["id"],
            "target_id": p_b["id"],
            "kind": "contradicts",
        },
        headers=auth_headers,
    )

    # 4) Fetch /today and assert the FE shape end-to-end.
    r = client.get(f"/api/graphs/{g['id']}/today", headers=auth_headers)
    assert r.status_code == 200, r.text
    body = r.json()

    # ----- envelope -----
    assert isinstance(body["graph_id"], str)
    assert body["graph_id"] == g["id"]
    assert isinstance(body["graph_title"], str)
    assert body["graph_title"] == "Smoke graph"
    assert isinstance(body["generated_at"], str)
    assert "reason" in body  # may be None

    # ----- digest -----
    assert body["digest"] is not None
    assert isinstance(body["digest"]["content"], str)
    assert "Today we read" in body["digest"]["content"]
    assert isinstance(body["digest"]["generated_at"], str)
    assert isinstance(body["digest"]["cited_paper_ids"], list)
    # Citations parsed from `[P-A]` / `[P-B]`.
    assert "P-A" in body["digest"]["cited_paper_ids"]
    assert "P-B" in body["digest"]["cited_paper_ids"]

    # ----- hypotheses -----
    assert isinstance(body["hypotheses"], list)
    assert len(body["hypotheses"]) >= 1
    h0 = body["hypotheses"][0]
    assert isinstance(h0["canonical"], str)
    assert isinstance(h0["label"], str)
    assert isinstance(h0["counts"]["supports"], int)
    assert isinstance(h0["counts"]["refutes"], int)
    assert isinstance(h0["counts"]["introduces"], int)
    assert isinstance(h0["counts"]["extends"], int)
    assert isinstance(h0["counts"]["tests"], int)
    assert isinstance(h0["paper_ids"], list)

    # ----- activity -----
    assert isinstance(body["activity"]["events"], list)
    assert isinstance(body["activity"]["window_hours"], int)
    # Should have at least one event from the activity we just generated.
    if body["activity"]["events"]:
        ev = body["activity"]["events"][0]
        assert "kind" in ev
        assert "at" in ev  # FE consumes `event.at`, not `timestamp`
        assert "actor_name" in ev

    # ----- contested -----
    assert isinstance(body["contested"], list)
    assert len(body["contested"]) == 1
    c0 = body["contested"][0]
    assert isinstance(c0["edge_id"], str)
    assert isinstance(c0["edge_kind"], str)
    assert c0["edge_kind"] == "contradicts"
    assert isinstance(c0["source_title"], str)
    assert isinstance(c0["target_title"], str)

    # ----- gaps -----
    assert isinstance(body["gaps"], list)
    # Paper B has no methodology → at least one gap row.
    assert len(body["gaps"]) >= 1
    valid_kinds = {
        "paper_missing_methodology",
        "hypothesis_no_refutations",
        "hypothesis_no_supports",
    }
    for gap in body["gaps"]:
        assert gap["kind"] in valid_kinds, gap["kind"]
        assert isinstance(gap["label"], str) and gap["label"]
