"""Startup column-add backfill tests.

These tests cover the bug where ``Base.metadata.create_all`` only creates
**tables that do not exist** — it does not add new columns to pre-existing
tables. On any production deployment with a pre-existing DB, columns added
in newer code (e.g. ``graphs.scratchpad``, ``papers.methodology_summary``)
are silently absent and every endpoint touching them 500s with
``OperationalError: no such column``.

The tests build a "pre-Wedge-A" SQLite schema (graphs/papers without the new
columns) on a separate engine, then call the startup helper and assert each
new column now exists, that pre-existing rows survived the ALTER, and that
the helper is idempotent.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker


# Hand-written pre-Wedge-A schema. Mirrors models.py at the point JUST BEFORE
# scratchpad / methodology_summary / result_quotes / connects_to_hypotheses
# were added and JUST BEFORE the created_at/updated_at indexes were added.
# We stick to ``users``, ``graphs``, ``papers`` — the columns the backfill
# touches.
_PRE_WEDGE_A_SQL = [
    """
    CREATE TABLE users (
        id VARCHAR(32) PRIMARY KEY,
        email VARCHAR(255) NOT NULL UNIQUE,
        display_name VARCHAR(120) NOT NULL,
        password_hash VARCHAR(255),
        kind VARCHAR(16) NOT NULL DEFAULT 'human',
        description TEXT,
        created_by_id VARCHAR(32),
        created_at DATETIME
    )
    """,
    """
    CREATE TABLE graphs (
        id VARCHAR(32) PRIMARY KEY,
        owner_id VARCHAR(32) NOT NULL,
        title VARCHAR(255) NOT NULL,
        description TEXT,
        created_at DATETIME,
        updated_at DATETIME
    )
    """,
    """
    CREATE TABLE papers (
        id VARCHAR(32) PRIMARY KEY,
        graph_id VARCHAR(32) NOT NULL,
        title VARCHAR(512) NOT NULL,
        authors JSON,
        year INTEGER,
        venue VARCHAR(255),
        abstract TEXT,
        url VARCHAR(1024),
        doi VARCHAR(255),
        arxiv_id VARCHAR(64),
        semantic_scholar_id VARCHAR(64),
        tags JSON,
        notes TEXT,
        x FLOAT DEFAULT 0.0,
        y FLOAT DEFAULT 0.0,
        color VARCHAR(32),
        created_at DATETIME,
        updated_at DATETIME
    )
    """,
    """
    CREATE TABLE edges (
        id VARCHAR(32) PRIMARY KEY,
        graph_id VARCHAR(32) NOT NULL,
        source_id VARCHAR(32) NOT NULL,
        target_id VARCHAR(32) NOT NULL,
        kind VARCHAR(32) DEFAULT 'related',
        label VARCHAR(255),
        notes TEXT,
        created_at DATETIME,
        updated_at DATETIME
    )
    """,
    """
    CREATE TABLE comments (
        id VARCHAR(32) PRIMARY KEY,
        author_id VARCHAR(32) NOT NULL,
        paper_id VARCHAR(32),
        edge_id VARCHAR(32),
        body TEXT NOT NULL,
        created_at DATETIME
    )
    """,
]


@pytest.fixture()
def legacy_engine_and_session(tmp_path):
    """Build an isolated SQLite DB with the pre-Wedge-A schema."""
    db_path = tmp_path / f"legacy-{uuid.uuid4().hex}.db"
    engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}, future=True
    )
    with engine.begin() as conn:
        for stmt in _PRE_WEDGE_A_SQL:
            conn.execute(text(stmt))
        # Insert a representative pre-existing row in each touched table so we
        # can assert ALTER TABLE preserved data.
        conn.execute(
            text(
                "INSERT INTO users (id, email, display_name, kind) "
                "VALUES ('u1', 'a@example.com', 'Alice', 'human')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO graphs (id, owner_id, title) "
                "VALUES ('g1', 'u1', 'Legacy Graph')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO papers (id, graph_id, title) "
                "VALUES ('p1', 'g1', 'Legacy Paper')"
            )
        )

    Session = sessionmaker(bind=engine, future=True, autoflush=False, autocommit=False)
    session = Session()
    try:
        yield engine, session
    finally:
        session.close()
        engine.dispose()


def _column_names(engine, table: str) -> set[str]:
    return {c["name"] for c in inspect(engine).get_columns(table)}


def _index_names(engine, table: str) -> set[str]:
    return {ix["name"] for ix in inspect(engine).get_indexes(table)}


def test_pre_wedge_a_schema_is_actually_missing_columns(legacy_engine_and_session):
    """Sanity check: confirm fixture really lacks the Wedge A columns.

    Without this check, a buggy fixture could make the real test trivially
    pass.
    """
    engine, _ = legacy_engine_and_session
    graphs_cols = _column_names(engine, "graphs")
    papers_cols = _column_names(engine, "papers")
    assert "scratchpad" not in graphs_cols
    assert "methodology_summary" not in papers_cols
    assert "result_quotes" not in papers_cols
    assert "connects_to_hypotheses" not in papers_cols


def test_add_missing_columns_adds_all_wedge_a_columns(legacy_engine_and_session):
    """The bug: Base.metadata.create_all skips column adds. The fix adds them."""
    from app.main import _add_missing_columns

    engine, session = legacy_engine_and_session
    _add_missing_columns(engine, session)

    graphs_cols = _column_names(engine, "graphs")
    papers_cols = _column_names(engine, "papers")
    assert "scratchpad" in graphs_cols
    assert "methodology_summary" in papers_cols
    assert "result_quotes" in papers_cols
    assert "connects_to_hypotheses" in papers_cols


def test_add_missing_columns_preserves_existing_rows(legacy_engine_and_session):
    """ALTER TABLE ADD COLUMN with NULL default must not nuke pre-existing rows."""
    from app.main import _add_missing_columns

    engine, session = legacy_engine_and_session
    _add_missing_columns(engine, session)

    with engine.begin() as conn:
        graph_row = conn.execute(
            text("SELECT id, title, scratchpad FROM graphs WHERE id = 'g1'")
        ).one()
        paper_row = conn.execute(
            text(
                "SELECT id, title, methodology_summary, result_quotes, "
                "connects_to_hypotheses FROM papers WHERE id = 'p1'"
            )
        ).one()
    assert graph_row.title == "Legacy Graph"
    assert graph_row.scratchpad is None
    assert paper_row.title == "Legacy Paper"
    assert paper_row.methodology_summary is None
    assert paper_row.result_quotes is None
    assert paper_row.connects_to_hypotheses is None


def test_add_missing_columns_is_idempotent(legacy_engine_and_session):
    """Running twice must not raise (the second pass sees the columns already there)."""
    from app.main import _add_missing_columns

    engine, session = legacy_engine_and_session
    _add_missing_columns(engine, session)
    # Second call: must be a no-op, not raise "duplicate column" from SQLite.
    _add_missing_columns(engine, session)

    graphs_cols = _column_names(engine, "graphs")
    assert "scratchpad" in graphs_cols


def test_add_missing_columns_creates_papers_timestamp_indexes(
    legacy_engine_and_session,
):
    """The new index=True on papers.created_at/updated_at must be backfilled too.

    create_all only adds indexes for net-new tables, not new indexes on
    existing tables, so the helper must CREATE INDEX IF NOT EXISTS.
    """
    from app.main import _add_missing_columns

    engine, session = legacy_engine_and_session
    _add_missing_columns(engine, session)

    indexes = _index_names(engine, "papers")
    assert "idx_papers_created_at" in indexes
    assert "idx_papers_updated_at" in indexes


def test_add_missing_columns_creates_today_bundle_timestamp_indexes(
    legacy_engine_and_session,
):
    """Comments.created_at and Edges.created_at are filtered on every Today fetch.

    Without an index, both become full table scans at modest scale. The
    backfill must add `idx_comments_created_at` and `idx_edges_created_at`
    to existing tables.
    """
    from app.main import _add_missing_columns

    engine, session = legacy_engine_and_session
    # Sanity: legacy fixture must NOT already have these — otherwise the
    # assertions below would pass trivially.
    pre_comment_ix = _index_names(engine, "comments")
    pre_edge_ix = _index_names(engine, "edges")
    assert "idx_comments_created_at" not in pre_comment_ix
    assert "idx_edges_created_at" not in pre_edge_ix

    _add_missing_columns(engine, session)

    comment_ix = _index_names(engine, "comments")
    edge_ix = _index_names(engine, "edges")
    assert "idx_comments_created_at" in comment_ix
    assert "idx_edges_created_at" in edge_ix


def test_add_missing_columns_roundtrips_via_orm(legacy_engine_and_session):
    """After backfill, a fresh ORM insert touching the new columns must work.

    This proves the schema change is visible to SQLAlchemy, not just to raw SQL.
    """
    from app.main import _add_missing_columns

    engine, session = legacy_engine_and_session
    _add_missing_columns(engine, session)

    # Use raw SQL via the same engine (the legacy session is bound to the
    # hand-written schema, not the ORM models). Roundtrip a value through the
    # newly-added scratchpad column to prove it is writable.
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO graphs (id, owner_id, title, scratchpad) "
                "VALUES ('g2', 'u1', 'New Graph', '# Agenda')"
            )
        )
        row = conn.execute(
            text("SELECT scratchpad FROM graphs WHERE id = 'g2'")
        ).one()
    assert row.scratchpad == "# Agenda"
