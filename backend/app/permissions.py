"""Role hierarchy and dependency helpers for graph access control."""
from __future__ import annotations

from typing import Literal

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from .auth import get_current_user
from .database import get_db
from .models import Edge, Graph, GraphMembership, Paper, User

Role = Literal["owner", "editor", "viewer"]

# Higher number → strictly more powerful.
_ROLE_RANK: dict[str, int] = {"viewer": 1, "editor": 2, "owner": 3}


def role_at_least(actual: str | None, minimum: Role) -> bool:
    if actual is None:
        return False
    return _ROLE_RANK.get(actual, 0) >= _ROLE_RANK[minimum]


def get_membership(db: Session, graph_id: str, user_id: str) -> GraphMembership | None:
    return (
        db.query(GraphMembership)
        .filter(
            GraphMembership.graph_id == graph_id,
            GraphMembership.user_id == user_id,
        )
        .first()
    )


def _require_role(min_role: Role):
    """Build a FastAPI dependency that resolves a Graph the caller can access at min_role.

    F1.1 fix (Fix 3): missing-graph and non-member-of-existing-graph
    collapse to the SAME 403 so the status code can't be used as a
    graph_id enumeration oracle. Pre-fix this dependency returned 404
    for missing graphs and 403 for non-members; the asymmetry let an
    attacker probe whether a UUID was a real graph by status code.
    Mirrors the MCP `_check_role` behavior — both surfaces collapse to
    a single shape.
    """

    def _dep(
        graph_id: str,
        db: Session = Depends(get_db),
        current: User = Depends(get_current_user),
    ) -> Graph:
        graph = db.get(Graph, graph_id)
        membership = get_membership(db, graph_id, current.id)
        if (
            graph is None
            or membership is None
            or not role_at_least(membership.role, min_role)
        ):
            # Same 403 + body for "no such graph" and "not a member of
            # this graph" — no existence oracle by status code or text.
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "Insufficient access to this graph"
            )
        return graph

    return _dep


require_viewer = _require_role("viewer")
require_editor = _require_role("editor")
require_owner = _require_role("owner")


def _resolve_paper_with_role(min_role: Role):
    def _dep(
        paper_id: str,
        db: Session = Depends(get_db),
        current: User = Depends(get_current_user),
    ) -> Paper:
        paper = db.get(Paper, paper_id)
        if paper is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Paper not found")
        membership = get_membership(db, paper.graph_id, current.id)
        if membership is None or not role_at_least(membership.role, min_role):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient access to this paper")
        return paper

    return _dep


def _resolve_edge_with_role(min_role: Role):
    def _dep(
        edge_id: str,
        db: Session = Depends(get_db),
        current: User = Depends(get_current_user),
    ) -> Edge:
        edge = db.get(Edge, edge_id)
        if edge is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Edge not found")
        membership = get_membership(db, edge.graph_id, current.id)
        if membership is None or not role_at_least(membership.role, min_role):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient access to this edge")
        return edge

    return _dep


require_paper_editor = _resolve_paper_with_role("editor")
require_paper_viewer = _resolve_paper_with_role("viewer")
require_edge_editor = _resolve_edge_with_role("editor")


def ensure_role(db: Session, graph_id: str, user_id: str, min_role: Role) -> GraphMembership:
    """Programmatic check for use inside routes (e.g. WebSocket handler)."""
    membership = get_membership(db, graph_id, user_id)
    if membership is None or not role_at_least(membership.role, min_role):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient access")
    return membership
