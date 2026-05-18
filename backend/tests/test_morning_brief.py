"""Tests for build_brief_bundle and build_today_bundle.

These exercise the service layer directly (no HTTP / MCP) — the routers and
MCP tools are thin wrappers and their auth gating is covered elsewhere.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event

from app.database import SessionLocal, engine
from app.models import Comment, Edge, Graph, GraphMembership, Paper, User
# L11 — these classes are imported by services/morning_brief.py and so are
# part of the public schema surface. Importing without the underscore proves
# the rename took effect.
from app.schemas import BriefEdge, BriefPaper
from app.services.morning_brief import (
    _canonicalize_hypothesis,
    _extract_latest_digest,
    build_brief_bundle,
    build_today_bundle,
)


# ----- helpers -----


def _make_user(db, email="alice@example.com", name="Alice") -> User:
    u = User(email=email, display_name=name, password_hash="x")
    db.add(u)
    db.flush()
    return u


def _make_graph(db, owner: User, title="G", scratchpad: str | None = None) -> Graph:
    g = Graph(owner_id=owner.id, title=title, scratchpad=scratchpad)
    db.add(g)
    db.flush()
    db.add(GraphMembership(graph_id=g.id, user_id=owner.id, role="owner"))
    db.flush()
    return g


def _make_paper(
    db,
    graph: Graph,
    *,
    title="P",
    notes: str | None = None,
    methodology_summary: str | None = None,
    abstract: str | None = None,
    connects_to_hypotheses: list[dict] | None = None,
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> Paper:
    p = Paper(
        graph_id=graph.id,
        title=title,
        notes=notes,
        methodology_summary=methodology_summary,
        abstract=abstract,
        connects_to_hypotheses=connects_to_hypotheses,
    )
    if created_at is not None:
        p.created_at = created_at
    if updated_at is not None:
        p.updated_at = updated_at
    db.add(p)
    db.flush()
    return p


def _make_edge(
    db, graph: Graph, src: Paper, dst: Paper, *, kind="related"
) -> Edge:
    e = Edge(graph_id=graph.id, source_id=src.id, target_id=dst.id, kind=kind)
    db.add(e)
    db.flush()
    return e


# ----- build_brief_bundle -----


def test_brief_bundle_basic_shape():
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u)
        p1 = _make_paper(db, g, title="Recent paper")
        p2 = _make_paper(db, g, title="Other paper")
        _make_edge(db, g, p1, p2, kind="cites")
        db.commit()

        bundle = build_brief_bundle(db, g.id)
    finally:
        db.close()

    assert bundle.graph_id == g.id
    assert bundle.total_papers_in_graph == 2
    assert bundle.total_edges_in_graph == 1
    # Both papers are "recent" because we just created them.
    titles = {p.title for p in bundle.recent_papers}
    assert "Recent paper" in titles
    # Edges are attached to the source paper
    edges_for_p1 = next(p.edges for p in bundle.recent_papers if p.id == p1.id)
    assert len(edges_for_p1) == 1
    assert edges_for_p1[0].kind == "cites"


def test_brief_bundle_24h_window_filters_out_old_papers():
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u)
        old_ts = datetime.now(timezone.utc) - timedelta(hours=72)
        recent_ts = datetime.now(timezone.utc) - timedelta(hours=2)
        old = _make_paper(
            db, g, title="Old", created_at=old_ts, updated_at=old_ts
        )
        recent = _make_paper(
            db, g, title="Recent", created_at=recent_ts, updated_at=recent_ts
        )
        db.commit()

        bundle = build_brief_bundle(db, g.id)
    finally:
        db.close()

    recent_titles = {p.title for p in bundle.recent_papers}
    assert "Recent" in recent_titles
    assert "Old" not in recent_titles


def test_brief_bundle_7d_notes_window_picks_up_old_paper_with_recent_notes():
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u)
        ten_days_ago = datetime.now(timezone.utc) - timedelta(days=10)
        # Created 10 days ago BUT notes touched 3 days ago.
        notes_touched = datetime.now(timezone.utc) - timedelta(days=3)
        old_with_notes = _make_paper(
            db,
            g,
            title="Old but commented",
            notes="some thoughts",
            created_at=ten_days_ago,
            updated_at=notes_touched,
        )
        # Old, no recent activity.
        _make_paper(
            db,
            g,
            title="Truly old",
            notes="ancient",
            created_at=ten_days_ago,
            updated_at=ten_days_ago,
        )
        db.commit()

        bundle = build_brief_bundle(db, g.id)
    finally:
        db.close()

    notes_titles = {p.title for p in bundle.notes_papers}
    assert "Old but commented" in notes_titles
    assert "Truly old" not in notes_titles


def test_brief_bundle_dedups_paper_in_both_filters():
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u)
        # Created 2h ago AND notes touched 1h ago — qualifies for BOTH.
        ts = datetime.now(timezone.utc) - timedelta(hours=2)
        p = _make_paper(
            db, g, title="Both", notes="x", created_at=ts, updated_at=ts
        )
        db.commit()

        bundle = build_brief_bundle(db, g.id)
    finally:
        db.close()

    recent_ids = {pp.id for pp in bundle.recent_papers}
    notes_ids = {pp.id for pp in bundle.notes_papers}
    # Appears in `recent` but NOT in `notes` — dedup pulls it out of notes
    # so the agent never sees the same paper twice in one bundle.
    assert p.id in recent_ids
    assert p.id not in notes_ids


def test_brief_bundle_empty_graph_returns_reason():
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u)
        db.commit()

        bundle = build_brief_bundle(db, g.id)
    finally:
        db.close()

    assert bundle.recent_papers == []
    assert bundle.notes_papers == []
    assert bundle.reason == "empty_graph"
    assert bundle.missing_data is True


def test_brief_bundle_no_activity_returns_reason():
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u)
        old_ts = datetime.now(timezone.utc) - timedelta(days=30)
        _make_paper(db, g, title="Ancient", created_at=old_ts, updated_at=old_ts)
        db.commit()

        bundle = build_brief_bundle(db, g.id)
    finally:
        db.close()

    assert bundle.recent_papers == []
    assert bundle.notes_papers == []
    assert bundle.reason == "no_activity_in_window"


def test_brief_bundle_edges_use_single_query():
    """No-N+1 invariant: regardless of paper count, edges fetched in 1 SELECT.

    We attach a SQL event listener while invoking build_brief_bundle and
    count how many SELECT statements hit the `edges` table. Must be ≤ 1.
    """
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u)
        papers = [_make_paper(db, g, title=f"P{i}") for i in range(8)]
        # Wire each pair so the per-paper edge list isn't trivially empty.
        for i in range(len(papers) - 1):
            _make_edge(db, g, papers[i], papers[i + 1], kind="cites")
        db.commit()
        graph_id = g.id  # capture before close (expire_on_commit detaches g)
    finally:
        db.close()

    # Fresh session for the measurement so we're not counting setup queries.
    db = SessionLocal()
    edge_select_count = 0

    def _listen(conn, cursor, statement, params, context, executemany):
        nonlocal edge_select_count
        s = statement.lower()
        # Match any select that hits the edges table.
        if "from edges" in s and s.startswith("select"):
            edge_select_count += 1

    event.listen(engine, "before_cursor_execute", _listen)
    try:
        build_brief_bundle(db, graph_id)
    finally:
        event.remove(engine, "before_cursor_execute", _listen)
        db.close()

    # 1 query for total_edges_in_graph (count) + 1 for the bundle fetch.
    # Critically: NOT scaled by paper count.
    assert edge_select_count <= 2, (
        f"Expected ≤ 2 edge selects, got {edge_select_count} (N+1 regression)"
    )


def test_brief_bundle_edge_cap_prefers_high_priority_kinds():
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u)
        center = _make_paper(db, g, title="Center")
        # Build a star: 30 `related` edges + 5 `cites` edges + 5 `contradicts`.
        for i in range(30):
            other = _make_paper(db, g, title=f"R{i}")
            _make_edge(db, g, center, other, kind="related")
        cite_targets = []
        for i in range(5):
            other = _make_paper(db, g, title=f"C{i}")
            _make_edge(db, g, center, other, kind="cites")
            cite_targets.append(other.id)
        contra_targets = []
        for i in range(5):
            other = _make_paper(db, g, title=f"X{i}")
            _make_edge(db, g, center, other, kind="contradicts")
            contra_targets.append(other.id)
        db.commit()

        # 41 papers in the graph (1 center + 30 + 5 + 5); the default
        # max_papers=20 cap would evict the center paper (it's the oldest
        # by insertion order). Bump the cap so this test stays focused on
        # the edge-priority capping it actually exercises.
        bundle = build_brief_bundle(
            db, g.id, max_papers=50, max_edges_per_paper=10
        )
        center_id = center.id  # capture before close (expire_on_commit detaches center)
    finally:
        db.close()

    center_paper = next(p for p in bundle.recent_papers if p.id == center_id)
    assert len(center_paper.edges) == 10
    kinds = [e.kind for e in center_paper.edges]
    # All cites + all contradicts should fit into the top-10 (10 total) before
    # any `related` edge gets a slot.
    assert kinds.count("cites") == 5
    assert kinds.count("contradicts") == 5
    assert kinds.count("related") == 0


def test_brief_bundle_truncates_long_text_fields():
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u)
        long_notes = "x" * 1000
        long_method = "y" * 1000
        long_abs = "z" * 1000
        _make_paper(
            db,
            g,
            title="Verbose",
            notes=long_notes,
            methodology_summary=long_method,
            abstract=long_abs,
        )
        db.commit()

        bundle = build_brief_bundle(db, g.id, max_field_chars=500)
    finally:
        db.close()

    p = bundle.recent_papers[0]
    # 500 chars of payload + a 1-char ellipsis
    assert p.notes is not None and len(p.notes) <= 501
    assert p.notes.endswith("…")
    assert p.methodology_summary is not None and p.methodology_summary.endswith("…")
    assert p.abstract is not None and p.abstract.endswith("…")


# ----- build_today_bundle -----


def test_today_bundle_aggregates_hypotheses_with_canonicalization():
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u)
        _make_paper(
            db,
            g,
            title="A",
            connects_to_hypotheses=[
                {"hypothesis": "Dedup beats filtering", "relation": "supports"}
            ],
        )
        _make_paper(
            db,
            g,
            title="B",
            connects_to_hypotheses=[
                # same canonicalized key — different surface text
                {"hypothesis": "  dedup   beats filtering  ", "relation": "refutes"},
                {"hypothesis": "Quality scaling laws", "relation": "introduces"},
            ],
        )
        db.commit()

        bundle = build_today_bundle(db, g.id)
    finally:
        db.close()

    # Two distinct hypotheses after canonicalization.
    assert len(bundle.hypotheses) == 2
    by_key = {h.canonical: h for h in bundle.hypotheses}
    assert "dedup beats filtering" in by_key
    dedup = by_key["dedup beats filtering"]
    assert dedup.counts.supports == 1
    assert dedup.counts.refutes == 1


def test_today_bundle_extracts_latest_digest_heading():
    scratchpad = """\
# Team agenda

Some prose.

## Digest 2026-04-30 06:14

This is the older digest.
- bullet

## Digest 2026-05-02 06:14

This is the LATEST digest content.
- another bullet

## Other section

ignore
"""
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u, scratchpad=scratchpad)
        db.commit()

        bundle = build_today_bundle(db, g.id)
    finally:
        db.close()

    assert bundle.digest is not None
    assert "LATEST digest content" in bundle.digest.content
    assert "another bullet" in bundle.digest.content
    # Older digest body should NOT be in the latest block.
    assert "older digest" not in bundle.digest.content
    # The "Other section" header that ENDS the digest must not be included.
    assert "Other section" not in bundle.digest.content
    assert bundle.digest.generated_at.year == 2026
    assert bundle.digest.generated_at.month == 5
    assert bundle.digest.generated_at.day == 2


def test_today_bundle_no_digest_returns_null():
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u, scratchpad="just some notes, no digest heading")
        db.commit()

        bundle = build_today_bundle(db, g.id)
    finally:
        db.close()

    assert bundle.digest is None


def test_today_bundle_contested_pairs_from_contradicts_edges():
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u)
        a = _make_paper(db, g, title="Pro-A")
        b = _make_paper(db, g, title="Pro-B")
        _make_edge(db, g, a, b, kind="contradicts")
        # `related` should NOT show up.
        c = _make_paper(db, g, title="C")
        _make_edge(db, g, a, c, kind="related")
        db.commit()

        bundle = build_today_bundle(db, g.id)
    finally:
        db.close()

    assert len(bundle.contested) == 1
    pair = bundle.contested[0]
    assert pair.source_title == "Pro-A"
    assert pair.target_title == "Pro-B"
    assert pair.edge_kind == "contradicts"


def test_canonicalize_hypothesis_helper():
    assert _canonicalize_hypothesis("Hello WORLD") == "hello world"
    assert _canonicalize_hypothesis("  multi    space  ") == "multi space"
    assert _canonicalize_hypothesis("\tTabs\nand\nnewlines") == "tabs and newlines"


# ----- M2: malformed hypothesis entries are dropped AND logged -----


def test_aggregate_hypotheses_logs_warning_for_malformed_entry(caplog):
    """M2 — Silent ValidationError swallow.

    Inject a malformed `connects_to_hypotheses` row directly (bypassing the
    Pydantic validator on the API layer, mirroring legacy/corrupt rows in the
    DB). The valid sibling entry MUST still aggregate; the malformed one MUST
    be dropped AND surface a logger.warning so we have observability.
    """
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u)
        # Mix one valid + one malformed (relation isn't in the Literal set).
        _make_paper(
            db,
            g,
            title="P",
            connects_to_hypotheses=[
                {"hypothesis": "Real H1", "relation": "supports"},
                {"hypothesis": "Bad H2", "relation": "not-a-real-relation"},
            ],
        )
        db.commit()

        with caplog.at_level(logging.WARNING, logger="app.services.morning_brief"):
            bundle = build_today_bundle(db, g.id)
    finally:
        db.close()

    # Valid entry survived.
    keys = {h.canonical for h in bundle.hypotheses}
    assert "real h1" in keys
    # Malformed entry dropped.
    assert "bad h2" not in keys
    # And logged — observability over silence.
    assert any(
        "morning_brief.dropped_malformed_hypothesis" in rec.message
        for rec in caplog.records
    ), f"expected dropped_malformed_hypothesis warning; got {[r.message for r in caplog.records]}"


# ----- M3: Unicode-aware canonicalization -----


def test_canonicalize_hypothesis_treats_nbsp_as_whitespace():
    """M3 — NBSP (U+00A0) must collapse like ASCII space after NFKC."""
    assert _canonicalize_hypothesis("H1: dedup") == _canonicalize_hypothesis(
        "H1: dedup"
    )


def test_canonicalize_hypothesis_strips_bom():
    """M3 — leading BOM (U+FEFF) must not produce a different key."""
    assert _canonicalize_hypothesis("﻿H1: dedup") == _canonicalize_hypothesis(
        "H1: dedup"
    )


def test_canonicalize_hypothesis_uses_casefold_not_lower():
    """M3 — casefold handles edge cases .lower() doesn't.

    German `ß` is the canonical proof: `"ß".lower() == "ß"` (no change)
    but `"ß".casefold() == "ss"`. So if the canonicalizer is using
    casefold, "STRAßE" and "strasse" must produce identical keys; with
    plain .lower() they would NOT.
    """
    # Baseline: prove the two helpers diverge on this character.
    assert "ß".casefold() != "ß".lower()
    a = _canonicalize_hypothesis("STRAßE")
    b = _canonicalize_hypothesis("strasse")
    assert a == b, f"casefold expected to merge ß → ss; got {a!r} vs {b!r}"


def test_canonicalize_hypothesis_strips_zero_width_space():
    """M3 — ZWSP (U+200B) inserted mid-text must not split the key."""
    assert _canonicalize_hypothesis("H1​: dedup") == _canonicalize_hypothesis(
        "H1: dedup"
    )


# ----- L5: digest regex must skip Markdown code fences -----


def test_extract_latest_digest_ignores_fenced_code_blocks():
    """L5 — `## Digest` inside a triple-backtick fence is NOT a real heading."""
    scratchpad = """\
## Digest 2026-05-02

Real digest body.

## Other

```
## Digest 2099-01-01
fenced — should not win
```
"""
    block, ts = _extract_latest_digest(scratchpad)
    assert block is not None
    assert "Real digest body" in block
    # The fenced 2099 date must NOT have been picked up as the "latest".
    assert ts is not None
    assert ts.year == 2026
    assert "fenced" not in block


# ----- L6: digest body terminates on level-1 heading -----


def test_extract_latest_digest_terminates_on_h1_heading():
    """L6 — a `# Other` heading must end the digest block, just like `## `."""
    scratchpad = "## Digest 2026-05-01\nReal body\n# Other\nNoise"
    block, ts = _extract_latest_digest(scratchpad)
    assert block is not None
    assert "Real body" in block
    assert "# Other" not in block
    assert "Noise" not in block


# ----- TODAY-PERF: N+1 on Comment.author -----


def test_today_bundle_does_not_n_plus_one_on_comment_author():
    """No-N+1 invariant: `c.author.display_name` access must not trigger a
    per-comment SELECT against `users`.

    The previous code path joined `User` only as a filter (`isouter=True`,
    no SELECT columns), then accessed `c.author.display_name` in a Python
    loop — which lazy-loads each User one at a time. With N comments that's
    1 + N SELECTs against `users`. The fix is `joinedload(Comment.author)`.

    We attach a SQL event listener while invoking build_today_bundle and
    count SELECTs that hit the `users` table. Must be ≤ 2 regardless of N.
    """
    db = SessionLocal()
    try:
        author = _make_user(db, email="author@example.com", name="Author")
        g = _make_graph(db, author)
        # 5 papers, each with one comment by `author` — enough that an N+1
        # would clearly exceed any reasonable bound.
        papers = [_make_paper(db, g, title=f"P{i}") for i in range(5)]
        for p in papers:
            db.add(
                Comment(author_id=author.id, paper_id=p.id, body=f"comment on {p.title}")
            )
        db.commit()
        graph_id = g.id
    finally:
        db.close()

    # Fresh session for measurement so we don't count setup queries.
    db = SessionLocal()
    users_select_count = 0

    def _listen(conn, cursor, statement, params, context, executemany):
        nonlocal users_select_count
        s = statement.lower()
        if "from users" in s and s.startswith("select"):
            users_select_count += 1

    event.listen(engine, "before_cursor_execute", _listen)
    try:
        build_today_bundle(db, graph_id)
    finally:
        event.remove(engine, "before_cursor_execute", _listen)
        db.close()

    # With joinedload, the User rows arrive on the same SELECT as Comment
    # via a JOIN — so the count of "from users" SELECTs stays bounded.
    # The Graph fetch + a few internal lookups give some slack; the
    # critical guarantee is that it does NOT scale with comment count.
    assert users_select_count <= 2, (
        f"Expected ≤ 2 SELECTs touching users, got {users_select_count} "
        f"(N+1 regression on Comment.author lazy-load)"
    )


# ----- TODAY-PERF: gap cap regression -----


def test_today_bundle_caps_missing_methodology_paper_ids_at_50():
    """Unbounded `gaps[].paper_ids` ships every method-less paper to the FE.

    With 60 papers all missing methodology, the gap row's `paper_ids` must
    cap at 50, but the label must still report the true total (60).
    """
    db = SessionLocal()
    try:
        u = _make_user(db)
        g = _make_graph(db, u)
        for i in range(60):
            _make_paper(db, g, title=f"NoMethod-{i}", methodology_summary=None)
        db.commit()

        bundle = build_today_bundle(db, g.id)
    finally:
        db.close()

    method_gaps = [
        gap for gap in bundle.gaps if gap.kind == "paper_missing_methodology"
    ]
    assert len(method_gaps) == 1
    gap = method_gaps[0]
    # Payload is bounded.
    assert len(gap.paper_ids) <= 50
    # Label still reports the true count.
    assert "60 papers without methodology" in gap.label
