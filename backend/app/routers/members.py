from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models import Graph, GraphMembership, User
from ..permissions import get_membership, require_owner, require_viewer
from ..schemas import (
    GraphMembershipCreate,
    GraphMembershipOut,
    GraphMembershipUpdate,
)
from ..services.broadcast import broadcaster

router = APIRouter(prefix="/api/graphs/{graph_id}/members", tags=["members"])


def _to_out(m: GraphMembership) -> GraphMembershipOut:
    return GraphMembershipOut(
        user_id=m.user_id,
        email=m.user.email,
        display_name=m.user.display_name,
        role=m.role,  # type: ignore[arg-type]
        kind=m.user.kind,  # type: ignore[arg-type]
        description=m.user.description,
        invited_by_id=m.invited_by_id,
        created_at=m.created_at,
    )


@router.get("", response_model=list[GraphMembershipOut])
def list_members(
    graph: Graph = Depends(require_viewer),
) -> list[GraphMembershipOut]:
    return [_to_out(m) for m in graph.memberships]


@router.post("", response_model=GraphMembershipOut, status_code=status.HTTP_201_CREATED)
async def add_member(
    payload: GraphMembershipCreate,
    graph: Graph = Depends(require_owner),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> GraphMembershipOut:
    if payload.role == "owner":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Only the graph creator is the owner. Promote to editor instead.",
        )
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if user is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No PaperGraph account with that email yet — ask them to sign up first.",
        )
    if user.kind == "agent":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "That account is an agent. Use the agent endpoints instead.",
        )
    if get_membership(db, graph.id, user.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Already a member")

    membership = GraphMembership(
        graph_id=graph.id,
        user_id=user.id,
        role=payload.role,
        invited_by_id=current.id,
    )
    db.add(membership)
    db.commit()
    db.refresh(membership)
    out = _to_out(membership)
    await broadcaster.publish(
        graph.id,
        {"type": "member.added", "graph_id": graph.id, "actor_id": current.id, "member": out.model_dump(mode="json")},
    )
    return out


@router.patch("/{user_id}", response_model=GraphMembershipOut)
async def change_member_role(
    user_id: str,
    payload: GraphMembershipUpdate,
    graph: Graph = Depends(require_owner),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> GraphMembershipOut:
    if payload.role == "owner":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot promote to owner")
    if user_id == graph.owner_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot demote the graph owner")
    membership = get_membership(db, graph.id, user_id)
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found")
    membership.role = payload.role
    db.commit()
    db.refresh(membership)
    out = _to_out(membership)
    await broadcaster.publish(
        graph.id,
        {"type": "member.role_changed", "graph_id": graph.id, "actor_id": current.id, "member": out.model_dump(mode="json")},
    )
    return out


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    user_id: str,
    graph: Graph = Depends(require_owner),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> None:
    if user_id == graph.owner_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot remove the graph owner")
    membership = get_membership(db, graph.id, user_id)
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found")
    db.delete(membership)
    db.commit()
    await broadcaster.publish(
        graph.id,
        {"type": "member.removed", "graph_id": graph.id, "actor_id": current.id, "user_id": user_id},
    )


@router.delete("/me/leave", status_code=status.HTTP_204_NO_CONTENT)
async def leave_graph(
    graph_id: str,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> None:
    graph = db.get(Graph, graph_id)
    if graph is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Graph not found")
    if graph.owner_id == current.id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Owners can't leave their own graph — delete it instead.",
        )
    membership = get_membership(db, graph_id, current.id)
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not a member")
    db.delete(membership)
    db.commit()
    await broadcaster.publish(
        graph_id,
        {"type": "member.removed", "graph_id": graph_id, "actor_id": current.id, "user_id": current.id},
    )
