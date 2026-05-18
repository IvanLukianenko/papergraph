"""Agent users — non-human accounts that authenticate via API tokens.

An agent is a User with `kind="agent"` that's scoped to a single graph at
creation. The graph owner mints the agent (and its initial API token) in
one POST; deletion cascades the user, all their tokens, and all their
memberships.

Future iterations may allow agents to be added to additional graphs;
the data model already supports it (membership rows are independent).
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models import ApiToken, Graph, GraphMembership, User
from ..permissions import require_owner
from ..schemas import (
    AgentCreate,
    AgentCreated,
    AgentTokenRotated,
    GraphMembershipOut,
    UserOut,
)
from ..services.broadcast import broadcaster
from ..services.tokens import generate_token

router = APIRouter(prefix="/api/graphs/{graph_id}/agents", tags=["agents"])


def _agent_email(user_id: str) -> str:
    # Synthetic non-deliverable address. `papergraph.local` keeps it cleanly
    # namespaced and out of any DNS zone we could be confused with.
    return f"agent-{user_id}@papergraph.local"


def _membership_out(m: GraphMembership) -> GraphMembershipOut:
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


@router.post("", response_model=AgentCreated, status_code=status.HTTP_201_CREATED)
async def create_agent(
    payload: AgentCreate,
    graph: Graph = Depends(require_owner),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> AgentCreated:
    if payload.role == "owner":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Agents cannot be owners"
        )

    agent = User(
        display_name=payload.name.strip(),
        kind="agent",
        description=payload.description,
        password_hash=None,
        created_by_id=current.id,
        # email gets backfilled below once we have an id
        email="placeholder",
    )
    db.add(agent)
    db.flush()
    agent.email = _agent_email(agent.id)

    membership = GraphMembership(
        graph_id=graph.id,
        user_id=agent.id,
        role=payload.role,
        invited_by_id=current.id,
    )
    db.add(membership)

    plaintext, token_hash, prefix = generate_token()
    api_token = ApiToken(
        user_id=agent.id,
        name=f"Agent: {agent.display_name}",
        token_hash=token_hash,
        token_prefix=prefix,
    )
    db.add(api_token)
    db.commit()
    db.refresh(agent)
    db.refresh(membership)
    db.refresh(api_token)

    member_out = _membership_out(membership)
    await broadcaster.publish(
        graph.id,
        {
            "type": "member.added",
            "graph_id": graph.id,
            "actor_id": current.id,
            "member": member_out.model_dump(mode="json"),
        },
    )
    return AgentCreated(
        user=UserOut.model_validate(agent),
        membership=member_out,
        token=plaintext,
        token_id=api_token.id,
    )


@router.post(
    "/{agent_user_id}/rotate-token",
    response_model=AgentTokenRotated,
)
def rotate_token(
    agent_user_id: str,
    graph: Graph = Depends(require_owner),
    db: Session = Depends(get_db),
) -> AgentTokenRotated:
    agent = db.get(User, agent_user_id)
    if agent is None or agent.kind != "agent":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
    membership = (
        db.query(GraphMembership)
        .filter(
            GraphMembership.graph_id == graph.id,
            GraphMembership.user_id == agent_user_id,
        )
        .first()
    )
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not in this graph")

    # Revoke all existing active tokens for this agent.
    now = datetime.now(timezone.utc)
    for tok in db.query(ApiToken).filter(
        ApiToken.user_id == agent.id, ApiToken.revoked_at.is_(None)
    ):
        tok.revoked_at = now

    plaintext, token_hash, prefix = generate_token()
    new_token = ApiToken(
        user_id=agent.id,
        name=f"Agent: {agent.display_name}",
        token_hash=token_hash,
        token_prefix=prefix,
    )
    db.add(new_token)
    db.commit()
    db.refresh(new_token)
    return AgentTokenRotated(token=plaintext, token_id=new_token.id)


@router.delete("/{agent_user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent(
    agent_user_id: str,
    graph: Graph = Depends(require_owner),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> None:
    agent = db.get(User, agent_user_id)
    if agent is None or agent.kind != "agent":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
    membership = (
        db.query(GraphMembership)
        .filter(
            GraphMembership.graph_id == graph.id,
            GraphMembership.user_id == agent_user_id,
        )
        .first()
    )
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not in this graph")

    # V1: agents are scoped to one graph. Removing them from this graph also
    # destroys the user (which cascades tokens via the FK).
    db.delete(agent)
    db.commit()

    await broadcaster.publish(
        graph.id,
        {
            "type": "member.removed",
            "graph_id": graph.id,
            "actor_id": current.id,
            "user_id": agent_user_id,
        },
    )
