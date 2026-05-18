# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2024-2026 Ivan Lukianenko
# This file is part of PaperGraph. See LICENSE for terms.
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .config import settings
from .database import Base, SessionLocal, engine
from .mcp_server import mcp_app
from .models import Graph, GraphMembership
from .routers import (
    agents,
    api_tokens,
    auth,
    comments,
    edges,
    fetch,
    graphs,
    imports,
    members,
    papers,
    share,
    sync,
)

logger = logging.getLogger(__name__)

app = FastAPI(title="PaperGraph API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        _add_missing_columns(engine, db)
    finally:
        db.close()
    _backfill_owner_memberships()


# Columns added in newer code that may be absent on pre-existing production
# DBs. Each tuple is (table, column, sql_type). All four are nullable, so
# ALTER TABLE ADD COLUMN is safe — pre-existing rows just get NULL.
#
# JSON is the SQL type SQLAlchemy emits in the model definitions
# (``mapped_column(JSON)``). Both SQLite (>= 3.9, accepts the JSON keyword as
# a column-type alias for TEXT) and Postgres accept ``JSON`` here, so we use
# the same DDL on both dialects.
_MISSING_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("graphs", "scratchpad", "TEXT"),
    ("papers", "methodology_summary", "TEXT"),
    ("papers", "result_quotes", "JSON"),
    ("papers", "connects_to_hypotheses", "JSON"),
)


# Indexes that exist in models.py via ``index=True`` but won't be created on
# pre-existing tables (Base.metadata.create_all only emits CREATE INDEX for
# net-new tables). Each tuple is (index_name, table, column).
_MISSING_INDEXES: tuple[tuple[str, str, str], ...] = (
    ("idx_papers_created_at", "papers", "created_at"),
    ("idx_papers_updated_at", "papers", "updated_at"),
    # Both filtered by `>= cutoff` on every Today bundle fetch — without an
    # index this becomes a full table scan as the graph grows.
    ("idx_comments_created_at", "comments", "created_at"),
    ("idx_edges_created_at", "edges", "created_at"),
)


def _add_missing_columns(engine: Engine, db: Session) -> None:
    """Add columns/indexes added after the initial schema, if absent.

    SQLAlchemy's ``Base.metadata.create_all`` only creates **tables that do
    not exist** — it does not add new columns to existing tables, nor does
    it add new indexes on existing tables. On any production deployment with
    a pre-existing DB, columns/indexes added in newer code are silently
    absent until we explicitly ``ALTER TABLE`` them in.

    Idempotent: skips columns/indexes already present per ``inspect(engine)``.
    Cross-DB: ``ALTER TABLE … ADD COLUMN`` and
    ``CREATE INDEX IF NOT EXISTS`` are accepted by both SQLite and Postgres.
    """
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())

    for table, column, sql_type in _MISSING_COLUMNS:
        if table not in existing_tables:
            # Net-new table; create_all already handled it with the full
            # column set, so nothing for us to backfill.
            continue
        present = {c["name"] for c in inspector.get_columns(table)}
        if column in present:
            continue
        ddl = f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"
        logger.info("backfill: %s", ddl)
        with engine.begin() as conn:
            conn.execute(text(ddl))

    # Refresh the inspector after column adds so index introspection sees the
    # current shape of each table.
    inspector = inspect(engine)
    for index_name, table, column in _MISSING_INDEXES:
        if table not in existing_tables:
            continue
        present_indexes = {ix["name"] for ix in inspector.get_indexes(table)}
        if index_name in present_indexes:
            continue
        ddl = (
            f"CREATE INDEX IF NOT EXISTS {index_name} ON {table} ({column})"
        )
        logger.info("backfill: %s", ddl)
        with engine.begin() as conn:
            conn.execute(text(ddl))


def _backfill_owner_memberships() -> None:
    """Ensure every existing graph has an owner-role membership for its creator.

    Runs every startup; idempotent. Cheap because it queries graphs without
    a matching membership row, not all graphs.
    """
    db = SessionLocal()
    try:
        graphs = (
            db.query(Graph)
            .outerjoin(
                GraphMembership,
                (GraphMembership.graph_id == Graph.id)
                & (GraphMembership.user_id == Graph.owner_id),
            )
            .filter(GraphMembership.id.is_(None))
            .all()
        )
        for g in graphs:
            db.add(GraphMembership(graph_id=g.id, user_id=g.owner_id, role="owner"))
        if graphs:
            db.commit()
    finally:
        db.close()


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(auth.router)
app.include_router(api_tokens.router)
app.include_router(graphs.router)
app.include_router(papers.router)
app.include_router(papers.paper_router)
app.include_router(edges.router)
app.include_router(edges.edge_router)
app.include_router(comments.router)
app.include_router(fetch.router)
app.include_router(share.router)
app.include_router(imports.router)
app.include_router(members.router)
app.include_router(agents.router)
app.include_router(sync.router)

# MCP server (HTTP+SSE) for AI agents — Bearer JWT auth, same role model.
app.mount("/mcp", mcp_app)
