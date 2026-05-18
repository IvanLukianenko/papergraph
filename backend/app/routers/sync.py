"""WebSocket endpoint for live graph collaboration."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect, status
from sqlalchemy.orm import Session

from ..auth import resolve_token_to_user
from ..database import get_db
from ..models import Graph
from ..permissions import get_membership, role_at_least
from ..services.broadcast import broadcaster

router = APIRouter()


@router.websocket("/api/graphs/{graph_id}/ws")
async def graph_ws(
    websocket: WebSocket,
    graph_id: str,
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> None:
    user = resolve_token_to_user(token, db)
    if user is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    graph = db.get(Graph, graph_id)
    if graph is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    membership = get_membership(db, graph_id, user.id)
    if membership is None or not role_at_least(membership.role, "viewer"):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.accept()
    await broadcaster.subscribe(graph_id, websocket)

    join_event = {
        "type": "presence.joined",
        "graph_id": graph_id,
        "actor": {"id": user.id, "display_name": user.display_name, "kind": user.kind},
    }
    await broadcaster.publish(graph_id, join_event)

    try:
        # Keep the socket open. We don't accept client→server commands today —
        # mutations still go through REST and broadcast back through here.
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await broadcaster.unsubscribe(graph_id, websocket)
        await broadcaster.publish(
            graph_id,
            {
                "type": "presence.left",
                "graph_id": graph_id,
                "actor": {"id": user.id, "display_name": user.display_name, "kind": user.kind},
            },
        )
