from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models import Edge, Graph, Paper, User
from ..permissions import require_edge_editor, require_editor
from ..schemas import EdgeCreate, EdgeOut, EdgeUpdate
from ..services.broadcast import broadcaster

router = APIRouter(prefix="/api/graphs/{graph_id}/edges", tags=["edges"])


@router.post("", response_model=EdgeOut, status_code=status.HTTP_201_CREATED)
async def create_edge(
    payload: EdgeCreate,
    graph: Graph = Depends(require_editor),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> EdgeOut:
    if payload.source_id == payload.target_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Source and target must differ")
    src = db.get(Paper, payload.source_id)
    dst = db.get(Paper, payload.target_id)
    if not src or not dst or src.graph_id != graph.id or dst.graph_id != graph.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Both papers must belong to this graph")
    edge = Edge(
        graph_id=graph.id,
        source_id=payload.source_id,
        target_id=payload.target_id,
        kind=payload.kind,
        label=payload.label,
        notes=payload.notes,
    )
    db.add(edge)
    db.commit()
    db.refresh(edge)
    out = EdgeOut.model_validate(edge)
    await broadcaster.publish(
        graph.id,
        {"type": "edge.created", "graph_id": graph.id, "actor_id": current.id, "edge": out.model_dump(mode="json")},
    )
    return out


edge_router = APIRouter(prefix="/api/edges", tags=["edges"])


@edge_router.patch("/{edge_id}", response_model=EdgeOut)
async def update_edge(
    payload: EdgeUpdate,
    edge: Edge = Depends(require_edge_editor),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> EdgeOut:
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(edge, field, value)
    db.commit()
    db.refresh(edge)
    out = EdgeOut.model_validate(edge)
    await broadcaster.publish(
        edge.graph_id,
        {"type": "edge.updated", "graph_id": edge.graph_id, "actor_id": current.id, "edge": out.model_dump(mode="json")},
    )
    return out


@edge_router.delete("/{edge_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_edge(
    edge: Edge = Depends(require_edge_editor),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> None:
    edge_id = edge.id
    graph_id = edge.graph_id
    db.delete(edge)
    db.commit()
    await broadcaster.publish(
        graph_id,
        {"type": "edge.deleted", "graph_id": graph_id, "actor_id": current.id, "edge_id": edge_id},
    )
