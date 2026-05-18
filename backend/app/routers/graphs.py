import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_, update
from sqlalchemy.orm import Session, selectinload

from ..auth import get_current_user
from ..database import get_db
from ..models import Comment, Graph, GraphMembership, User
from ..permissions import (
    get_membership,
    require_editor,
    require_owner,
    require_viewer,
)
from ..schemas import (
    CommentOut,
    EdgeOut,
    GraphBundle,
    GraphCreate,
    GraphOut,
    GraphSummary,
    GraphUpdate,
    PaperOut,
    ScratchpadOut,
    ScratchpadUpdate,
    TodayBundleOut,
)
from ..services.broadcast import broadcaster
from ..services.morning_brief import build_today_bundle

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/graphs", tags=["graphs"])


# ============================================================================
# SCRATCHPAD OPTIMISTIC-LOCK CONTRACT  (verbatim-echo)
# ----------------------------------------------------------------------------
# `expected_version` on PATCH /api/graphs/{id}/scratchpad SHOULD be echoed
# byte-for-byte from a prior GET /scratchpad, PATCH /scratchpad response, or
# `scratchpad.updated` WebSocket event. The server does NOT canonicalize the
# string itself; it parses it once and compares the parsed `datetime`.
#
# Internally: `datetime.fromisoformat(expected_version)` → SQL
# `WHERE updated_at = :expected_dt` against the stored `TIMESTAMPTZ`. The
# check is parsed-datetime equality, NOT byte equality. So:
#
#   * `Z` ↔ `+00:00` reformatting is ACCEPTED (both parse to the same UTC
#     instant; Postgres `TIMESTAMPTZ` equality on UTC matches).
#   * Truncating microseconds (`.123456` → `.123`) returns 409 — the
#     parsed datetime differs.
#   * Converting to a different timezone offset (e.g. shifting the wall
#     clock and changing the offset) returns 409.
#
# The verbatim-echo guidance still holds because v2 of the protocol may
# switch the version to an opaque hash or counter, where any reformat
# WOULD break the lock. Clients that always echo the server-issued bytes
# are forward-compatible.
# ============================================================================


def _scratchpad_out(graph: Graph) -> ScratchpadOut:
    version = graph.updated_at.isoformat() if graph.updated_at else ""
    return ScratchpadOut(
        content=graph.scratchpad,
        updated_at=graph.updated_at,
        version=version,
    )


def _bundle(db: Session, graph: Graph) -> GraphBundle:
    paper_ids = [p.id for p in graph.papers]
    edge_ids = [e.id for e in graph.edges]
    comments: list[Comment] = []
    if paper_ids or edge_ids:
        comments = (
            db.query(Comment)
            .filter(or_(Comment.paper_id.in_(paper_ids), Comment.edge_id.in_(edge_ids)))
            .all()
        )
    comment_outs = [
        CommentOut(
            id=c.id,
            author_id=c.author_id,
            author_name=c.author.display_name if c.author else "Unknown",
            paper_id=c.paper_id,
            edge_id=c.edge_id,
            body=c.body,
            created_at=c.created_at,
        )
        for c in comments
    ]
    return GraphBundle(
        graph=GraphOut.model_validate(graph),
        papers=[PaperOut.model_validate(p) for p in graph.papers],
        edges=[EdgeOut.model_validate(e) for e in graph.edges],
        comments=comment_outs,
    )


@router.get("", response_model=list[GraphSummary])
def list_graphs(
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> list[GraphSummary]:
    # selectinload eager-loads `Graph.memberships` in a single SECOND
    # SELECT keyed by the parent IDs, so the per-row `len(g.memberships)`
    # below resolves without N+1 lazy loads.
    rows = (
        db.query(Graph, GraphMembership)
        .join(GraphMembership, GraphMembership.graph_id == Graph.id)
        .options(selectinload(Graph.memberships))
        .filter(GraphMembership.user_id == current.id)
        .order_by(Graph.updated_at.desc())
        .all()
    )
    summaries: list[GraphSummary] = []
    for graph, membership in rows:
        summaries.append(
            GraphSummary(
                **GraphOut.model_validate(graph).model_dump(),
                role=membership.role,  # type: ignore[arg-type]
                member_count=len(graph.memberships),
            )
        )
    return summaries


@router.post("", response_model=GraphOut, status_code=status.HTTP_201_CREATED)
def create_graph(
    payload: GraphCreate,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> GraphOut:
    graph = Graph(owner_id=current.id, title=payload.title.strip(), description=payload.description)
    db.add(graph)
    db.flush()
    db.add(GraphMembership(graph_id=graph.id, user_id=current.id, role="owner"))
    db.commit()
    db.refresh(graph)
    return GraphOut.model_validate(graph)


@router.get("/{graph_id}", response_model=GraphBundle)
def read_graph(
    graph: Graph = Depends(require_viewer),
    db: Session = Depends(get_db),
) -> GraphBundle:
    return _bundle(db, graph)


@router.patch("/{graph_id}", response_model=GraphOut)
async def update_graph(
    payload: GraphUpdate,
    graph: Graph = Depends(require_owner),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> GraphOut:
    if payload.title is not None:
        graph.title = payload.title.strip()
    if payload.description is not None:
        graph.description = payload.description
    db.commit()
    db.refresh(graph)
    out = GraphOut.model_validate(graph)
    await broadcaster.publish(
        graph.id,
        {"type": "graph.updated", "graph_id": graph.id, "actor_id": current.id, "graph": out.model_dump(mode="json")},
    )
    return out


@router.delete("/{graph_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_graph(
    graph: Graph = Depends(require_owner),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> None:
    graph_id = graph.id
    db.delete(graph)
    db.commit()
    await broadcaster.publish(
        graph_id,
        {"type": "graph.deleted", "graph_id": graph_id, "actor_id": current.id},
    )


def get_caller_role(
    graph_id: str,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> str | None:
    m = get_membership(db, graph_id, current.id)
    return m.role if m else None


# ----- scratchpad -----


@router.get("/{graph_id}/scratchpad", response_model=ScratchpadOut)
def read_scratchpad(
    graph: Graph = Depends(require_viewer),
    current: User = Depends(get_current_user),
) -> ScratchpadOut:
    logger.info(
        "scratchpad.read",
        extra={"user_id": current.id, "graph_id": graph.id, "action": "read"},
    )
    return _scratchpad_out(graph)


@router.patch(
    "/{graph_id}/scratchpad",
    response_model=ScratchpadOut,
    responses={
        409: {
            "description": (
                "Optimistic-lock conflict — the scratchpad's `version` has "
                "advanced since the caller's `expected_version` was issued. "
                "The response body is "
                "`{detail: {message: str, current: ScratchpadOut}}` where "
                "`current` is the live row so the client can re-base and "
                "retry. Also returned when `expected_version` is malformed "
                "or has been reformatted byte-for-byte (see verbatim-echo "
                "contract at the top of this module)."
            ),
            "content": {
                "application/json": {
                    "example": {
                        "detail": {
                            "message": (
                                "Scratchpad updated by another editor; "
                                "refresh and retry"
                            ),
                            "current": {
                                "content": "latest content",
                                "updated_at": "2026-05-02T20:58:27.051953",
                                "version": "2026-05-02T20:58:27.051953",
                            },
                        }
                    }
                }
            },
        },
    },
)
async def update_scratchpad(
    payload: ScratchpadUpdate,
    graph: Graph = Depends(require_editor),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> ScratchpadOut:
    """Optimistic-lock scratchpad write — atomic SQL UPDATE (H2 fix).

    Verbatim-echo lock contract (parsed-datetime equality):
        `expected_version` SHOULD be echoed byte-for-byte from a prior
        GET /scratchpad, PATCH /scratchpad response, or
        `scratchpad.updated` event. The server does NOT canonicalize the
        string but it DOES parse it once and compare the resulting
        `datetime`. Reformats that preserve the instant (e.g. `Z` ↔
        `+00:00`) are accepted; reformats that change the instant
        (microsecond truncation, timezone shift) return 409. See the
        module-level note above for the full rationale.

    If `expected_version` is provided, the write is gated on the row's
    current `updated_at` matching the parsed expected version IN THE SAME
    SQL UPDATE statement. This closes the TOCTOU race where two concurrent
    writers with the same stale version both passed an in-Python check
    and the later commit silently overwrote the earlier.

    On version mismatch (no rows updated) we 409 with the current
    `ScratchpadOut` in `detail.current` so the client can merge.

    A successful write broadcasts `scratchpad.updated` (with `updated_at`)
    so other open clients see the change without polling.
    """
    graph_id = graph.id
    new_updated_at = datetime.now(timezone.utc)

    if payload.expected_version is not None:
        # Parse the expected version (an ISO timestamp) and bake it into the
        # UPDATE's WHERE clause so the row only flips if it hasn't moved
        # since the caller read it.
        try:
            expected_dt = datetime.fromisoformat(payload.expected_version)
        except ValueError:
            # Malformed expected_version — treat as a hard mismatch.
            current_version = graph.updated_at.isoformat() if graph.updated_at else ""
            logger.info(
                "scratchpad.conflict",
                extra={
                    "user_id": current.id,
                    "graph_id": graph_id,
                    "action": "update_conflict",
                    "expected_version": payload.expected_version,
                    "current_version": current_version,
                    "reason": "malformed_expected_version",
                },
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": "Scratchpad updated by another editor; refresh and retry",
                    "current": _scratchpad_out(graph).model_dump(mode="json"),
                },
            )

        result = db.execute(
            update(Graph)
            .where(Graph.id == graph_id)
            .where(Graph.updated_at == expected_dt)
            .values(scratchpad=payload.content, updated_at=new_updated_at)
        )
        db.commit()
        if result.rowcount != 1:
            # Version moved — refetch the latest and 409 with it. db.refresh
            # reloads the row from the DB even though commit already expired it.
            db.refresh(graph)
            current_version = (
                graph.updated_at.isoformat() if graph.updated_at else ""
            )
            logger.info(
                "scratchpad.conflict",
                extra={
                    "user_id": current.id,
                    "graph_id": graph_id,
                    "action": "update_conflict",
                    "expected_version": payload.expected_version,
                    "current_version": current_version,
                },
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": "Scratchpad updated by another editor; refresh and retry",
                    "current": _scratchpad_out(graph).model_dump(mode="json"),
                },
            )
    else:
        # No expected_version → caller opts out of optimistic locking.
        # Still atomic-update so we get a deterministic `updated_at`.
        db.execute(
            update(Graph)
            .where(Graph.id == graph_id)
            .values(scratchpad=payload.content, updated_at=new_updated_at)
        )
        db.commit()

    db.refresh(graph)
    out = _scratchpad_out(graph)
    logger.info(
        "scratchpad.updated",
        extra={
            "user_id": current.id,
            "graph_id": graph_id,
            "action": "update",
            "content_len": len(payload.content),
        },
    )
    await broadcaster.publish(
        graph_id,
        {
            "type": "scratchpad.updated",
            "graph_id": graph_id,
            "actor_id": current.id,
            "content": out.content,
            "version": out.version,
            # H1 — FE SyncEvent for scratchpad.updated requires updated_at.
            "updated_at": out.updated_at.isoformat() if out.updated_at else "",
        },
    )
    return out


# ----- today bundle -----


@router.get("/{graph_id}/today", response_model=TodayBundleOut)
def read_today(
    graph: Graph = Depends(require_viewer),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> TodayBundleOut:
    logger.info(
        "today.read",
        extra={"user_id": current.id, "graph_id": graph.id, "action": "today"},
    )
    return build_today_bundle(db, graph.id)
