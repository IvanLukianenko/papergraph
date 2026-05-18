"""MCP server exposing PaperGraph operations as tools for AI agents.

Designed as a remote MCP server (HTTP+SSE transport) that any MCP-aware
client (Claude Desktop, Claude Code, Codex, Cursor, etc.) can connect to.
Authentication is via Bearer JWT — the agent acts as the user whose token
it holds, with that user's role-based permissions enforced.

Mutations broadcast through the same WebSocket layer that powers the web
UI, so when an agent edits a graph, every human collaborator sees the
change live in their canvas.
"""
from __future__ import annotations

import contextvars
import logging
from datetime import datetime, timezone
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.sse import SseServerTransport
from sqlalchemy import case, func, update
from sqlalchemy.orm import Session, selectinload
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.types import ASGIApp, Receive, Scope, Send

from .auth import resolve_token_to_user
from .database import SessionLocal
from .models import Comment, Edge, Graph, GraphMembership, Paper, User
from .permissions import get_membership, role_at_least
from .schemas import (
    SCRATCHPAD_MAX_BYTES,
    EdgeOut,
    HypothesisConnection,
    PaperOut,
    ReferenceCandidate,
)
from .services.bibtex import parse_bibtex
from .services.broadcast import broadcaster
from .services.fetch import _s2_lookup_id, fetch_metadata, fetch_s2_references
from .services.imports import find_existing_paper, grid_positions
from .services.markdown import graph_to_markdown
from .services.morning_brief import build_brief_bundle, build_today_bundle

logger = logging.getLogger(__name__)

# Per-request authenticated user. Set by BearerAuthMiddleware before any
# tool runs; tools read it via _user().
_mcp_user: contextvars.ContextVar[User | None] = contextvars.ContextVar(
    "mcp_user", default=None
)


def _user() -> User:
    user = _mcp_user.get()
    if user is None:  # pragma: no cover — middleware guarantees this
        raise PermissionError("Not authenticated")
    return user


class BearerAuthMiddleware:
    """Validate `Authorization: Bearer <jwt>` and stash the user in a contextvar.

    Applied to both the SSE GET (initial handshake) and the message POSTs.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        auth = headers.get(b"authorization", b"").decode()
        if not auth.lower().startswith("bearer "):
            response = JSONResponse(
                {"error": "unauthorized", "detail": "Bearer token required"},
                status_code=401,
            )
            return await response(scope, receive, send)
        token = auth.split(" ", 1)[1].strip()
        db = SessionLocal()
        try:
            user = resolve_token_to_user(token, db)
        finally:
            db.close()
        if user is None:
            response = JSONResponse({"error": "invalid_token"}, status_code=401)
            return await response(scope, receive, send)
        ctx = _mcp_user.set(user)
        try:
            await self.app(scope, receive, send)
        finally:
            _mcp_user.reset(ctx)


# ----- the MCP server -----

mcp = FastMCP("papergraph")


def _check_role(db: Session, graph_id: str, user_id: str, min_role: str) -> GraphMembership:
    m = get_membership(db, graph_id, user_id)
    if m is None or not role_at_least(m.role, min_role):
        raise PermissionError(
            f"Access denied: need {min_role} on graph {graph_id}"
        )
    return m


def _check_paper_role(
    db: Session, paper_id: str, user_id: str, min_role: str
) -> Paper:
    """Resolve a paper + assert the caller has at least `min_role` on its graph.

    F1.1 fix: missing-paper and non-member-of-real-paper-graph collapse to
    the SAME PermissionError so the error type can't be used as a paper_id
    enumeration oracle. Pre-fix, `db.get(Paper, ...)` ran before the role
    check, so a non-member could distinguish "real paper in some other
    graph" (PermissionError after role check) from "bogus paper"
    (ValueError("Paper not found")) by error type.
    """
    paper = db.get(Paper, paper_id)
    if paper is None:
        # Same error shape as a non-member of a real paper's graph would
        # see — error type identical, no "Paper not found" leak.
        raise PermissionError(
            f"Access denied: need {min_role} on this paper"
        )
    _check_role(db, paper.graph_id, user_id, min_role)
    return paper


def _check_edge_role(
    db: Session, edge_id: str, user_id: str, min_role: str
) -> Edge:
    """Resolve an edge + assert the caller has at least `min_role` on its graph.

    F1.1 fix mirror of `_check_paper_role` for edge-keyed tools.
    """
    edge = db.get(Edge, edge_id)
    if edge is None:
        raise PermissionError(
            f"Access denied: need {min_role} on this edge"
        )
    _check_role(db, edge.graph_id, user_id, min_role)
    return edge


def _paper_to_dict(p: Paper) -> dict[str, Any]:
    return {
        "id": p.id,
        "graph_id": p.graph_id,
        "title": p.title,
        "authors": p.authors,
        "year": p.year,
        "venue": p.venue,
        "abstract": p.abstract,
        "url": p.url,
        "doi": p.doi,
        "arxiv_id": p.arxiv_id,
        "semantic_scholar_id": p.semantic_scholar_id,
        "tags": p.tags,
        "notes": p.notes,
        "methodology_summary": p.methodology_summary,
        "result_quotes": p.result_quotes,
        "connects_to_hypotheses": p.connects_to_hypotheses,
        "color": p.color,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
        "x": p.x,
        "y": p.y,
    }


@mcp.tool()
def list_graphs() -> list[dict[str, Any]]:
    """List all PaperGraph workspaces the authenticated user is a member of.

    Returns each graph with the caller's role (owner/editor/viewer) and the
    member count. Use the returned `id` with other tools.
    """
    user = _user()
    db = SessionLocal()
    try:
        # selectinload eager-loads `Graph.memberships` so the per-row
        # `len(g.memberships)` below resolves without N+1 lazy loads.
        rows = (
            db.query(Graph, GraphMembership)
            .join(GraphMembership, GraphMembership.graph_id == Graph.id)
            .options(selectinload(Graph.memberships))
            .filter(GraphMembership.user_id == user.id)
            .order_by(Graph.updated_at.desc())
            .all()
        )
        return [
            {
                "id": g.id,
                "title": g.title,
                "description": g.description,
                "role": m.role,
                "member_count": len(g.memberships),
                "updated_at": g.updated_at.isoformat(),
            }
            for g, m in rows
        ]
    finally:
        db.close()


@mcp.tool()
def get_graph(graph_id: str) -> dict[str, Any]:
    """Return the full graph: papers (nodes), edges (typed connections), comments.

    Edges have `kind` ∈ {cites, related, contradicts, extends, custom}.
    """
    user = _user()
    db = SessionLocal()
    try:
        g = db.get(Graph, graph_id)
        if not g:
            raise ValueError("Graph not found")
        _check_role(db, graph_id, user.id, "viewer")
        paper_ids = [p.id for p in g.papers]
        edge_ids = [e.id for e in g.edges]
        comments = []
        if paper_ids or edge_ids:
            comments = (
                db.query(Comment)
                .filter(
                    (Comment.paper_id.in_(paper_ids))
                    | (Comment.edge_id.in_(edge_ids))
                )
                .all()
            )
        return {
            "id": g.id,
            "title": g.title,
            "description": g.description,
            "papers": [_paper_to_dict(p) for p in g.papers],
            "edges": [
                {
                    "id": e.id,
                    "source_id": e.source_id,
                    "target_id": e.target_id,
                    "kind": e.kind,
                    "label": e.label,
                    "notes": e.notes,
                }
                for e in g.edges
            ],
            "comments": [
                {
                    "id": c.id,
                    "paper_id": c.paper_id,
                    "edge_id": c.edge_id,
                    "author_name": c.author.display_name if c.author else "",
                    "body": c.body,
                    "created_at": c.created_at.isoformat(),
                }
                for c in comments
            ],
        }
    finally:
        db.close()


@mcp.tool()
def create_graph(title: str, description: str | None = None) -> dict[str, Any]:
    """Create a new graph workspace. The caller becomes the owner."""
    user = _user()
    db = SessionLocal()
    try:
        graph = Graph(
            owner_id=user.id, title=title.strip(), description=description
        )
        db.add(graph)
        db.flush()
        db.add(
            GraphMembership(graph_id=graph.id, user_id=user.id, role="owner")
        )
        db.commit()
        db.refresh(graph)
        return {
            "id": graph.id,
            "title": graph.title,
            "description": graph.description,
        }
    finally:
        db.close()


@mcp.tool()
async def add_paper(
    graph_id: str,
    title: str,
    authors: list[str] | None = None,
    year: int | None = None,
    venue: str | None = None,
    doi: str | None = None,
    arxiv_id: str | None = None,
    url: str | None = None,
    abstract: str | None = None,
    tags: list[str] | None = None,
    notes: str | None = None,
    x: float = 0.0,
    y: float = 0.0,
) -> dict[str, Any]:
    """Add a paper node to a graph with explicit metadata.

    Use this when you already know the metadata. To auto-fetch from an
    arXiv ID, DOI, or title, use `add_paper_from_url` instead.

    If a paper with the same DOI / arXiv ID / Semantic Scholar ID / title
    already exists in the graph, the existing paper is returned with
    `deduped=true` and no new node is created.
    """
    user = _user()
    db = SessionLocal()
    try:
        _check_role(db, graph_id, user.id, "editor")
        graph = db.get(Graph, graph_id)
        if graph is None:
            raise ValueError("Graph not found")
        candidate = ReferenceCandidate(
            title=title, doi=doi, arxiv_id=arxiv_id
        )
        existing = find_existing_paper(graph.papers, candidate)
        if existing is not None:
            return {**_paper_to_dict(existing), "deduped": True}
        paper = Paper(
            graph_id=graph_id,
            title=title,
            authors=authors,
            year=year,
            venue=venue,
            doi=doi,
            arxiv_id=arxiv_id,
            url=url,
            abstract=abstract,
            tags=tags,
            notes=notes,
            x=x,
            y=y,
        )
        db.add(paper)
        db.commit()
        db.refresh(paper)
        out = _paper_to_dict(paper)
    finally:
        db.close()
    await broadcaster.publish(
        graph_id,
        {"type": "paper.created", "graph_id": graph_id, "actor_id": user.id, "paper": out},
    )
    return {**out, "deduped": False}


@mcp.tool()
async def add_paper_from_url(
    graph_id: str,
    query: str,
    notes: str | None = None,
    tags: list[str] | None = None,
    x: float = 0.0,
    y: float = 0.0,
) -> dict[str, Any]:
    """Add a paper by auto-fetching metadata from an arXiv ID/URL, DOI/URL, or free-text title.

    Resolution chain: arXiv → CrossRef (DOI) → Semantic Scholar (title).
    Optionally attach `notes` and `tags` at creation time.
    """
    user = _user()
    db = SessionLocal()
    try:
        _check_role(db, graph_id, user.id, "editor")
    finally:
        db.close()

    fetched = await fetch_metadata(query)
    if fetched is None:
        raise ValueError(f"Could not resolve metadata for: {query!r}")

    db = SessionLocal()
    try:
        graph = db.get(Graph, graph_id)
        if graph is None:
            raise ValueError("Graph not found")
        candidate = ReferenceCandidate(
            title=fetched.title,
            doi=fetched.doi,
            arxiv_id=fetched.arxiv_id,
            semantic_scholar_id=fetched.semantic_scholar_id,
        )
        existing = find_existing_paper(graph.papers, candidate)
        if existing is not None:
            return {**_paper_to_dict(existing), "deduped": True}
        paper = Paper(
            graph_id=graph_id,
            title=fetched.title,
            authors=fetched.authors or None,
            year=fetched.year,
            venue=fetched.venue,
            abstract=fetched.abstract,
            url=fetched.url,
            doi=fetched.doi,
            arxiv_id=fetched.arxiv_id,
            semantic_scholar_id=fetched.semantic_scholar_id,
            notes=notes,
            tags=tags,
            x=x,
            y=y,
        )
        db.add(paper)
        db.commit()
        db.refresh(paper)
        out = _paper_to_dict(paper)
    finally:
        db.close()
    await broadcaster.publish(
        graph_id,
        {"type": "paper.created", "graph_id": graph_id, "actor_id": user.id, "paper": out},
    )
    return {**out, "deduped": False}


@mcp.tool()
async def update_paper(
    paper_id: str,
    title: str | None = None,
    authors: list[str] | None = None,
    year: int | None = None,
    venue: str | None = None,
    abstract: str | None = None,
    url: str | None = None,
    doi: str | None = None,
    arxiv_id: str | None = None,
    semantic_scholar_id: str | None = None,
    notes: str | None = None,
    tags: list[str] | None = None,
    methodology_summary: str | None = None,
    result_quotes: list[str] | None = None,
    connects_to_hypotheses: list[dict] | None = None,
    x: float | None = None,
    y: float | None = None,
) -> dict[str, Any]:
    """Update mutable fields on a paper. Only provided fields are changed.

    Structured agent fields:
    - `methodology_summary`: 1-2 paragraphs, plain text.
    - `result_quotes`: list of verbatim result-line quotes from the paper.
    - `connects_to_hypotheses`: list of {hypothesis: str, relation: str}
      where `relation` ∈ {introduces, extends, refutes, tests, supports}.
    """
    user = _user()
    db = SessionLocal()
    try:
        # Auth-gated paper resolution (F1.1 fix): missing-paper and
        # non-member-of-real-paper collapse to the same PermissionError so
        # error type can't enumerate paper IDs.
        paper = _check_paper_role(db, paper_id, user.id, "editor")
        # Validate hypothesis connections AFTER auth so non-members can't probe
        # paper IDs by shape of the error (PermissionError vs ValidationError)
        # or leak schema info via pre-auth validation.
        validated_hypotheses: list[dict] | None = None
        if connects_to_hypotheses is not None:
            validated_hypotheses = [
                HypothesisConnection.model_validate(entry).model_dump()
                for entry in connects_to_hypotheses
            ]
        if title is not None:
            paper.title = title
        if authors is not None:
            paper.authors = authors
        if year is not None:
            paper.year = year
        if venue is not None:
            paper.venue = venue
        if abstract is not None:
            paper.abstract = abstract
        if url is not None:
            paper.url = url
        if doi is not None:
            paper.doi = doi
        if arxiv_id is not None:
            paper.arxiv_id = arxiv_id
        if semantic_scholar_id is not None:
            paper.semantic_scholar_id = semantic_scholar_id
        if notes is not None:
            paper.notes = notes
        if tags is not None:
            paper.tags = tags
        if methodology_summary is not None:
            paper.methodology_summary = methodology_summary
        if result_quotes is not None:
            paper.result_quotes = result_quotes
        if validated_hypotheses is not None:
            paper.connects_to_hypotheses = validated_hypotheses
        if x is not None:
            paper.x = x
        if y is not None:
            paper.y = y
        db.commit()
        db.refresh(paper)
        out = _paper_to_dict(paper)
        graph_id = paper.graph_id
    finally:
        db.close()
    await broadcaster.publish(
        graph_id,
        {"type": "paper.updated", "graph_id": graph_id, "actor_id": user.id, "paper": out},
    )
    return out


@mcp.tool()
async def connect_papers(
    source_id: str,
    target_id: str,
    kind: str = "related",
    label: str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Create an edge between two papers in the same graph.

    Valid kinds: "cites", "related", "contradicts", "extends", "custom".
    """
    user = _user()
    if source_id == target_id:
        raise ValueError("Source and target must differ")
    if kind not in ("cites", "related", "contradicts", "extends", "custom"):
        raise ValueError(f"Invalid edge kind: {kind!r}")
    db = SessionLocal()
    try:
        # Auth-gated source paper resolution (F1.1 fix): missing-paper and
        # non-member-of-real-paper collapse to the same PermissionError.
        src = _check_paper_role(db, source_id, user.id, "editor")
        graph_id = src.graph_id
        # Now resolve dst — but if it doesn't exist OR it's in a different
        # graph, raise the same PermissionError shape so we don't leak
        # paper-existence-by-error-type. (The auth on src already confirms
        # the caller has editor on `graph_id`; a dst from a different graph
        # would be its own oracle.)
        dst = db.get(Paper, target_id)
        if dst is None or dst.graph_id != graph_id:
            raise PermissionError(
                "Access denied: need editor on this paper"
            )
        edge = Edge(
            graph_id=graph_id,
            source_id=source_id,
            target_id=target_id,
            kind=kind,
            label=label,
            notes=notes,
        )
        db.add(edge)
        db.commit()
        db.refresh(edge)
        out = EdgeOut.model_validate(edge).model_dump(mode="json")
    finally:
        db.close()
    await broadcaster.publish(
        graph_id,
        {"type": "edge.created", "graph_id": graph_id, "actor_id": user.id, "edge": out},
    )
    return out


@mcp.tool()
async def add_comment(
    target_kind: str, target_id: str, body: str
) -> dict[str, Any]:
    """Add a comment on a paper or edge.

    `target_kind` is "paper" or "edge". Viewers can comment too.
    """
    user = _user()
    if target_kind not in ("paper", "edge"):
        raise ValueError("target_kind must be 'paper' or 'edge'")
    if not body.strip():
        raise ValueError("Empty comment body")
    db = SessionLocal()
    try:
        # Auth-gated target resolution (F1.1 fix): missing-target and
        # non-member-of-real-target collapse to the same PermissionError
        # so error type can't enumerate paper/edge IDs.
        if target_kind == "paper":
            paper = _check_paper_role(db, target_id, user.id, "viewer")
            graph_id = paper.graph_id
        else:
            edge = _check_edge_role(db, target_id, user.id, "viewer")
            graph_id = edge.graph_id
        comment = Comment(
            author_id=user.id,
            paper_id=target_id if target_kind == "paper" else None,
            edge_id=target_id if target_kind == "edge" else None,
            body=body.strip(),
        )
        db.add(comment)
        db.commit()
        db.refresh(comment)
        out = {
            "id": comment.id,
            "author_id": comment.author_id,
            "author_name": user.display_name,
            "paper_id": comment.paper_id,
            "edge_id": comment.edge_id,
            "body": comment.body,
            "created_at": comment.created_at.isoformat(),
        }
    finally:
        db.close()
    await broadcaster.publish(
        graph_id,
        {"type": "comment.created", "graph_id": graph_id, "actor_id": user.id, "comment": out},
    )
    return out


@mcp.tool()
async def find_references(paper_id: str) -> list[dict[str, Any]]:
    """Look up papers cited by this paper via Semantic Scholar.

    Returns candidates with `existing_paper_id` filled in if a match is
    already present in the same graph (so the agent can decide whether to
    reuse or create new). Requires the source paper to have a DOI, arXiv
    ID, or Semantic Scholar ID.
    """
    user = _user()
    db = SessionLocal()
    try:
        # Auth-gated paper resolution (F1.1 fix).
        paper = _check_paper_role(db, paper_id, user.id, "viewer")
        lookup = _s2_lookup_id(
            paper.semantic_scholar_id, paper.doi, paper.arxiv_id
        )
        if not lookup:
            raise ValueError(
                "Paper has no DOI, arXiv ID, or Semantic Scholar ID — can't look up refs"
            )
        existing = list(paper.graph.papers)
    finally:
        db.close()
    refs = await fetch_s2_references(lookup)
    out: list[dict[str, Any]] = []
    for r in refs:
        match = find_existing_paper(existing, r)
        out.append(
            {**r.model_dump(), "existing_paper_id": match.id if match else None}
        )
    return out


@mcp.tool()
async def import_bibtex(
    graph_id: str,
    bibtex: str,
    enrich: bool = False,
    origin_x: float = 0.0,
    origin_y: float = 0.0,
) -> dict[str, Any]:
    """Bulk-create papers from a BibTeX string.

    If `enrich` is true, each entry is augmented via the metadata fetcher
    chain (slower; useful when the BibTeX is sparse). Duplicates already
    in the graph (by DOI / arXiv ID / normalized title) are skipped.
    """
    user = _user()
    db = SessionLocal()
    try:
        _check_role(db, graph_id, user.id, "editor")
    finally:
        db.close()

    parsed = parse_bibtex(bibtex)
    if not parsed:
        raise ValueError("No valid BibTeX entries found")

    if enrich:
        # Reuse the existing async enrichment path.
        from .routers.imports import _enrich_all

        parsed = await _enrich_all(parsed)

    db = SessionLocal()
    try:
        graph = db.get(Graph, graph_id)
        if graph is None:
            raise ValueError("Graph not found")
        existing = list(graph.papers)
        fresh = []
        skipped = 0
        for p in parsed:
            cand = ReferenceCandidate(
                title=p.title,
                doi=p.doi,
                arxiv_id=p.arxiv_id,
                semantic_scholar_id=p.semantic_scholar_id,
            )
            if find_existing_paper(existing, cand):
                skipped += 1
                continue
            fresh.append(p)

        positions = grid_positions(
            len(fresh), origin=(origin_x, origin_y)
        )
        created: list[Paper] = []
        for paper_data, (x, y) in zip(fresh, positions):
            d = paper_data.model_dump()
            d["x"] = x
            d["y"] = y
            new = Paper(graph_id=graph_id, **d)
            db.add(new)
            created.append(new)
        db.commit()
        for p in created:
            db.refresh(p)
        paper_outs = [_paper_to_dict(p) for p in created]
    finally:
        db.close()

    if paper_outs:
        await broadcaster.publish(
            graph_id,
            {
                "type": "bulk.imported",
                "graph_id": graph_id,
                "actor_id": user.id,
                "papers": paper_outs,
                "edges": [],
            },
        )
    return {
        "created_papers": paper_outs,
        "parsed_count": len(parsed),
        "skipped_duplicates": skipped,
    }


# ----- scratchpad + morning brief tools -----


@mcp.tool()
def get_scratchpad(graph_id: str) -> dict[str, Any]:
    """Read the graph-level scratchpad (the team's running agenda).

    Returns `{content, updated_at, version}`. `version` is the current
    `updated_at.isoformat()` string — pass it back to `replace_scratchpad` as
    `expected_version` for optimistic-lock writes.
    """
    user = _user()
    db = SessionLocal()
    try:
        # Auth runs FIRST — before any existence probe — so non-members
        # get an identical PermissionError regardless of whether
        # `graph_id` exists. F1.1 fix: previously `db.get(Graph, ...)` ran
        # before `_check_role`, which let a non-member distinguish "real
        # graph" (PermissionError) from "bogus graph" (ValueError("Graph
        # not found")) by error type — a graph_id enumeration oracle.
        _check_role(db, graph_id, user.id, "viewer")
        # Auth-passed: caller has viewer on this graph, so it must
        # exist. Reload for the response payload.
        graph = db.get(Graph, graph_id)
        if graph is None:  # pragma: no cover — transient race only
            raise ValueError("Graph not found")
        version = graph.updated_at.isoformat() if graph.updated_at else ""
        logger.info(
            "mcp.get_scratchpad",
            extra={"user_id": user.id, "graph_id": graph_id, "action": "read"},
        )
        return {
            "content": graph.scratchpad,
            "updated_at": graph.updated_at.isoformat() if graph.updated_at else None,
            "version": version,
        }
    finally:
        db.close()


@mcp.tool()
async def replace_scratchpad(
    graph_id: str,
    content: str,
    expected_version: str | None = None,
) -> dict[str, Any]:
    """Replace the entire scratchpad with new Markdown content.

    Verbatim-echo lock contract (parsed-datetime equality):
        `expected_version` SHOULD be the byte-identical `version` string
        returned by a prior `get_scratchpad`, `replace_scratchpad`, or
        `scratchpad.updated` event. The server parses it via
        `datetime.fromisoformat()` and compares the parsed value against
        the row's `updated_at`. Reformats that preserve the instant
        (`Z` ↔ `+00:00`) are accepted; reformats that change the instant
        (microsecond truncation, timezone shift) trigger a version-
        mismatch error. Echo verbatim for forward compatibility (v2 may
        switch to an opaque hash).

    If `expected_version` is provided, the version check is enforced
    atomically inside the SQL UPDATE (H2 fix — closes a TOCTOU race where
    two concurrent writers could both pass an in-Python check and the
    later commit silently overwrote the earlier).

    On version mismatch, raises ValueError carrying the current version so
    the caller can re-read and retry.

    Broadcasts `scratchpad.updated` (with `updated_at`) to all subscribers.
    """
    user = _user()
    db = SessionLocal()
    try:
        # Auth runs FIRST — before any existence probe or shape
        # validation — so non-members get an identical PermissionError
        # regardless of whether `graph_id` exists. F1.1 fix: previously
        # `db.get(Graph, ...)` ran before `_check_role`, which let a
        # non-member distinguish "real graph" (PermissionError) from
        # "bogus graph" (ValueError("Graph not found")) by error type —
        # a graph_id enumeration oracle. `_check_role` raises the same
        # PermissionError for missing-graph and non-member-of-existing-
        # graph because `get_membership` returns None in both cases.
        _check_role(db, graph_id, user.id, "editor")
        # Auth-passed: caller has editor on this graph, so it must
        # exist. Reload to get the row for the broadcast payload.
        graph = db.get(Graph, graph_id)
        if graph is None:  # pragma: no cover — transient race only
            raise ValueError("Graph not found")
        if len(content) > SCRATCHPAD_MAX_BYTES:
            raise ValueError(
                f"scratchpad content exceeds {SCRATCHPAD_MAX_BYTES // 1000}KB cap"
            )
        new_updated_at = datetime.now(timezone.utc)

        if expected_version is not None:
            try:
                expected_dt = datetime.fromisoformat(expected_version)
            except ValueError:
                current_version = (
                    graph.updated_at.isoformat() if graph.updated_at else ""
                )
                logger.info(
                    "mcp.replace_scratchpad.conflict",
                    extra={
                        "user_id": user.id,
                        "graph_id": graph_id,
                        "action": "update_conflict",
                        "expected_version": expected_version,
                        "current_version": current_version,
                        "reason": "malformed_expected_version",
                    },
                )
                raise ValueError(
                    "scratchpad_version_mismatch: scratchpad was updated by "
                    f"another editor (current version: {current_version!r}). "
                    "Re-read with get_scratchpad and retry."
                )
            result = db.execute(
                update(Graph)
                .where(Graph.id == graph_id)
                .where(Graph.updated_at == expected_dt)
                .values(scratchpad=content, updated_at=new_updated_at)
            )
            db.commit()
            if result.rowcount != 1:
                # Version moved — refetch and report the live one.
                db.refresh(graph)
                current_version = (
                    graph.updated_at.isoformat() if graph.updated_at else ""
                )
                logger.info(
                    "mcp.replace_scratchpad.conflict",
                    extra={
                        "user_id": user.id,
                        "graph_id": graph_id,
                        "action": "update_conflict",
                        "expected_version": expected_version,
                        "current_version": current_version,
                    },
                )
                raise ValueError(
                    "scratchpad_version_mismatch: scratchpad was updated by "
                    f"another editor (current version: {current_version!r}). "
                    "Re-read with get_scratchpad and retry."
                )
        else:
            db.execute(
                update(Graph)
                .where(Graph.id == graph_id)
                .values(scratchpad=content, updated_at=new_updated_at)
            )
            db.commit()

        db.refresh(graph)
        version = graph.updated_at.isoformat() if graph.updated_at else ""
        out = {
            "content": graph.scratchpad,
            "updated_at": (
                graph.updated_at.isoformat() if graph.updated_at else None
            ),
            "version": version,
        }
        logger.info(
            "mcp.replace_scratchpad",
            extra={
                "user_id": user.id,
                "graph_id": graph_id,
                "action": "replace",
                "content_len": len(content),
            },
        )
    finally:
        db.close()
    await broadcaster.publish(
        graph_id,
        {
            "type": "scratchpad.updated",
            "graph_id": graph_id,
            "actor_id": user.id,
            "content": out["content"],
            "version": out["version"],
            # H1 — FE SyncEvent for scratchpad.updated requires updated_at.
            "updated_at": out["updated_at"] or "",
        },
    )
    return out


@mcp.tool()
async def append_scratchpad(graph_id: str, content: str) -> dict[str, Any]:
    """Append a Markdown block to the scratchpad (separated by a blank line).

    No version check — append is the racy-by-nature path. The concatenation
    happens in a single atomic SQL UPDATE (server-side `||`), so concurrent
    appends never lose data: each call's payload is appended to whatever
    the DB row holds at the moment that statement runs. Use
    `replace_scratchpad` when you need optimistic-lock semantics.

    The post-concat size cap is enforced inside the same UPDATE via a
    `WHERE length(...) <= cap` clause; rowcount=0 → cap exceeded.
    """
    user = _user()
    db = SessionLocal()
    try:
        # Auth runs FIRST — before any existence probe or shape
        # validation — so non-members get an identical PermissionError
        # regardless of whether `graph_id` exists. F1.1 fix: see the
        # matching note in `replace_scratchpad`.
        _check_role(db, graph_id, user.id, "editor")
        # Auth-passed: caller has editor on this graph, so it must
        # exist. Reload to get the row for the broadcast payload + the
        # post-failure refresh below.
        graph = db.get(Graph, graph_id)
        if graph is None:  # pragma: no cover — transient race only
            raise ValueError("Graph not found")
        if len(content) > SCRATCHPAD_MAX_BYTES:
            raise ValueError(
                f"appended content exceeds {SCRATCHPAD_MAX_BYTES // 1000}KB cap"
            )
        new_updated_at = datetime.now(timezone.utc)

        # Build the concat expression server-side so it's atomic w.r.t.
        # other appenders. Logic mirrors the previous Python flow:
        #   - empty/NULL existing -> just `content`
        #   - existing ends in '\n' -> existing + '\n' + content
        #   - else                  -> existing + '\n\n' + content
        existing = func.coalesce(Graph.scratchpad, "")
        existing_len = func.length(existing)
        last_char = func.substr(existing, existing_len, 1)
        new_scratchpad = case(
            (existing_len == 0, content),
            (last_char == "\n", existing + "\n" + content),
            else_=existing + "\n\n" + content,
        )

        # Enforce the post-concat cap inside the WHERE clause. If a
        # concurrent appender raced ahead and pushed the row past the
        # cap, rowcount will be 0 and we report the overflow. Postgres
        # serializes writers on the row via the per-row UPDATE lock, so
        # appends to the same graph queue rather than racing.
        result = db.execute(
            update(Graph)
            .where(Graph.id == graph_id)
            .where(func.length(new_scratchpad) <= SCRATCHPAD_MAX_BYTES)
            .values(scratchpad=new_scratchpad, updated_at=new_updated_at)
        )
        db.commit()
        if result.rowcount != 1:
            # Either size cap exceeded post-concat, or the row vanished
            # (already covered by the existence check above, but be
            # defensive). Reload to give the caller an accurate state.
            db.refresh(graph)
            current_len = len(graph.scratchpad or "")
            # Mirror the SQL separator logic so the Python guard
            # classifies the error correctly. Pre-fix this read
            # `current_len + len(content) >= cap` which (a) ignored the
            # separator and (b) used `>=` instead of `>` (off-by-one
            # against the SQL `<= cap`). Result: a separator-only
            # overflow misreported as "Graph not found". See
            # `test_append_scratchpad_separator_overflows_reports_correct_error`.
            if current_len == 0:
                sep_len = 0
            elif graph.scratchpad and graph.scratchpad.endswith("\n"):
                sep_len = 1
            else:
                sep_len = 2
            if current_len + sep_len + len(content) > SCRATCHPAD_MAX_BYTES:
                raise ValueError(
                    f"scratchpad would exceed {SCRATCHPAD_MAX_BYTES // 1000}KB "
                    "cap after append"
                )
            raise ValueError("Graph not found")

        db.refresh(graph)
        version = graph.updated_at.isoformat() if graph.updated_at else ""
        out = {
            "content": graph.scratchpad,
            "updated_at": graph.updated_at.isoformat() if graph.updated_at else None,
            "version": version,
        }
        logger.info(
            "mcp.append_scratchpad",
            extra={
                "user_id": user.id,
                "graph_id": graph_id,
                "action": "append",
                "content_len": len(content),
            },
        )
    finally:
        db.close()
    await broadcaster.publish(
        graph_id,
        {
            "type": "scratchpad.updated",
            "graph_id": graph_id,
            "actor_id": user.id,
            "content": out["content"],
            "version": out["version"],
            # H1 — FE SyncEvent for scratchpad.updated requires updated_at.
            "updated_at": out["updated_at"] or "",
        },
    )
    return out


@mcp.tool()
def list_recent_activity(
    graph_id: str,
    since_hours: int = 24,
    with_notes_since_days: int = 7,
    max_papers: int = 20,
) -> dict[str, Any]:
    """Return the morning-brief bundle for a graph.

    Includes papers added in the last `since_hours`, papers whose notes were
    touched in the last `with_notes_since_days`, plus their edges (single
    SQL query — no N+1). Long text fields are truncated to 500 chars; per-
    paper edges are capped at 10 with cites/contradicts preferred.
    """
    user = _user()
    db = SessionLocal()
    try:
        # Auth FIRST (F1.1 fix): no existence probe before role check, so
        # non-members can't distinguish "real graph" from "bogus graph"
        # by error type.
        _check_role(db, graph_id, user.id, "viewer")
        bundle = build_brief_bundle(
            db,
            graph_id,
            since_hours=since_hours,
            with_notes_since_days=with_notes_since_days,
            max_papers=max_papers,
        )
        logger.info(
            "mcp.list_recent_activity",
            extra={
                "user_id": user.id,
                "graph_id": graph_id,
                "action": "list_recent_activity",
                "since_hours": since_hours,
                "with_notes_since_days": with_notes_since_days,
                "recent_count": len(bundle.recent_papers),
                "notes_count": len(bundle.notes_papers),
            },
        )
        return bundle.model_dump(mode="json")
    finally:
        db.close()


@mcp.tool()
def get_today_bundle(graph_id: str) -> dict[str, Any]:
    """Return the Today-surface bundle: digest + hypotheses + activity + gaps.

    Aggregates `connects_to_hypotheses` across all papers (case-insensitive
    canonicalization), the 24h activity feed, contested pairs from
    `contradicts` edges, and the latest `## Digest YYYY-MM-DD` block parsed
    from the scratchpad.
    """
    user = _user()
    db = SessionLocal()
    try:
        # Auth FIRST (F1.1 fix): no existence probe before role check, so
        # non-members can't distinguish "real graph" from "bogus graph"
        # by error type.
        _check_role(db, graph_id, user.id, "viewer")
        bundle = build_today_bundle(db, graph_id)
        logger.info(
            "mcp.get_today_bundle",
            extra={
                "user_id": user.id,
                "graph_id": graph_id,
                "action": "today_bundle",
                "hypothesis_count": len(bundle.hypotheses),
                "activity_count": len(bundle.activity.events),
            },
        )
        return bundle.model_dump(mode="json")
    finally:
        db.close()


# ----- resources -----


@mcp.resource(
    "papergraph://graphs/{graph_id}",
    name="PaperGraph workspace",
    description=(
        "A full PaperGraph workspace rendered as Markdown: title, "
        "description, every paper with its metadata + notes + comments, "
        "and every typed connection between papers. Suitable as static "
        "context — pin it once and the agent has the whole graph in its "
        "view without calling tools."
    ),
    mime_type="text/markdown",
)
def graph_resource(graph_id: str) -> str:
    """Return the graph as Markdown. Permission: viewer or above."""
    user = _user()
    db = SessionLocal()
    try:
        graph = db.get(Graph, graph_id)
        if graph is None:
            raise ValueError("Graph not found")
        membership = get_membership(db, graph_id, user.id)
        if membership is None or not role_at_least(membership.role, "viewer"):
            raise PermissionError(
                f"Access denied: need viewer on graph {graph_id}"
            )
        paper_ids = [p.id for p in graph.papers]
        edge_ids = [e.id for e in graph.edges]
        comments: list[Comment] = []
        if paper_ids or edge_ids:
            comments = (
                db.query(Comment)
                .filter(
                    (Comment.paper_id.in_(paper_ids))
                    | (Comment.edge_id.in_(edge_ids))
                )
                .all()
            )
        return graph_to_markdown(graph, comments)
    finally:
        db.close()


# ----- prompts -----


@mcp.prompt(
    name="summarize-graph",
    description="Generate a structured literature-review summary of a graph.",
)
def summarize_graph_prompt(graph_id: str) -> str:
    return (
        "You're connected to PaperGraph as an MCP tool provider. Read the "
        f"graph (URI `papergraph://graphs/{graph_id}` if your client supports "
        f"resources, otherwise call `get_graph(graph_id={graph_id!r})`).\n\n"
        "Then write a literature review covering:\n"
        "1. **Themes** — the 2–4 main strands the graph covers, in plain "
        "English.\n"
        "2. **Key papers** — for each theme, the 1–2 most central papers and "
        "what makes them central (incoming/outgoing edges).\n"
        "3. **Relationships** — quote specific edges (cites / extends / "
        "contradicts) as evidence; don't invent links the graph doesn't have.\n"
        "4. **Open questions** — gaps you can infer from missing edges or "
        "from `contradicts` edges that aren't reconciled in any node's notes.\n\n"
        "Aim for 400–600 words. Don't speculate beyond what the graph and "
        "notes say."
    )


@mcp.prompt(
    name="find-knowledge-gaps",
    description="Identify topics/papers missing from a graph based on its existing structure.",
)
def find_gaps_prompt(graph_id: str) -> str:
    return (
        "Read PaperGraph workspace `papergraph://graphs/{graph_id}` (or call "
        f"`get_graph(graph_id={graph_id!r})`). Identify knowledge gaps:\n\n"
        "1. **Unconnected nodes** — papers with no edges; flag them and "
        "guess what should connect.\n"
        "2. **Missing references** — for each paper that has a DOI/arXiv ID, "
        "use `find_references(paper_id=...)` to see what it cites that the "
        "graph is missing. Suggest the top 3 high-impact additions.\n"
        "3. **Topical holes** — themes implied by the existing papers but not "
        "actually represented (e.g. there's a paper on RoPE but nothing on "
        "ALiBi; there's contrastive learning but no negative-pair analysis).\n"
        "4. **Stale notes** — papers whose notes are empty or contradicted "
        "by their abstract.\n\n"
        "For each gap, propose a concrete next step the user could take "
        "(add this paper, write notes, create this edge). Be specific."
    )


@mcp.prompt(
    name="expand-references",
    description="Walk through a paper's references and import the most relevant ones into the graph.",
)
def expand_references_prompt(paper_id: str) -> str:
    return (
        f"For paper `{paper_id}`:\n\n"
        f"1. Call `find_references(paper_id={paper_id!r})` to fetch its "
        "citation list from Semantic Scholar.\n"
        "2. Read the existing graph (use the parent paper's `graph_id` from "
        "`get_graph` if needed) to understand what's already covered.\n"
        "3. For each reference NOT already in the graph, judge its relevance "
        "to the existing themes. Score 1–5 with a one-sentence justification.\n"
        "4. Present the top 5 candidates to the user as a numbered list. "
        "After they pick, call `add_paper_from_url` for each (using DOI or "
        "arXiv id) and `connect_papers(source_id=<original>, target_id=<new>, "
        "kind='cites')` to wire it up.\n"
        "5. Keep edits attributed — don't squash multiple papers into one "
        "tool call."
    )


# ----- ASGI mount -----

# Pass the path relative to this Starlette sub-app. mcp >= 1.10 reads the
# parent mount prefix from `scope["root_path"]` and builds the announced
# URL as `root_path + self._endpoint` — so for the /mcp mount in main.py
# the SSE event correctly tells clients to POST to /mcp/messages/.
# (mcp 1.2.0 lacked that root_path handling, which is why an earlier fix
# briefly hard-coded "/mcp/messages/" here. With the SDK upgrade, that
# would double-prefix to /mcp/mcp/messages/.)
_sse = SseServerTransport("/messages/")


async def _handle_sse(request: Request) -> None:
    async with _sse.connect_sse(
        request.scope, request.receive, request._send
    ) as (read_stream, write_stream):
        await mcp._mcp_server.run(
            read_stream,
            write_stream,
            mcp._mcp_server.create_initialization_options(),
        )


mcp_app = Starlette(
    routes=[
        Route("/sse", endpoint=_handle_sse),
        Mount("/messages", app=_sse.handle_post_message),
    ],
    middleware=[Middleware(BearerAuthMiddleware)],
)
