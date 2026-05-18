from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models import Comment, Edge, Paper, User
from ..permissions import ensure_role
from ..schemas import CommentCreate, CommentOut
from ..services.broadcast import broadcaster

router = APIRouter(prefix="/api/comments", tags=["comments"])


def _to_out(c: Comment) -> CommentOut:
    return CommentOut(
        id=c.id,
        author_id=c.author_id,
        author_name=c.author.display_name if c.author else "Unknown",
        paper_id=c.paper_id,
        edge_id=c.edge_id,
        body=c.body,
        created_at=c.created_at,
    )


@router.post("", response_model=CommentOut, status_code=status.HTTP_201_CREATED)
async def create_comment(
    payload: CommentCreate,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> CommentOut:
    if bool(payload.paper_id) == bool(payload.edge_id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Provide exactly one of paper_id or edge_id")

    if payload.paper_id:
        paper = db.get(Paper, payload.paper_id)
        if not paper:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Paper not found")
        graph_id = paper.graph_id
    else:
        edge = db.get(Edge, payload.edge_id)
        if not edge:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Edge not found")
        graph_id = edge.graph_id

    # Viewers may comment.
    ensure_role(db, graph_id, current.id, "viewer")

    comment = Comment(
        author_id=current.id,
        paper_id=payload.paper_id,
        edge_id=payload.edge_id,
        body=payload.body.strip(),
    )
    db.add(comment)
    db.commit()
    db.refresh(comment)
    out = _to_out(comment)
    await broadcaster.publish(
        graph_id,
        {"type": "comment.created", "graph_id": graph_id, "actor_id": current.id, "comment": out.model_dump(mode="json")},
    )
    return out


@router.delete("/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment(
    comment_id: str,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> None:
    comment = db.get(Comment, comment_id)
    if not comment:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Comment not found")
    if comment.author_id != current.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not your comment")

    graph_id = (
        comment.paper.graph_id if comment.paper else (comment.edge.graph_id if comment.edge else None)
    )
    db.delete(comment)
    db.commit()
    if graph_id:
        await broadcaster.publish(
            graph_id,
            {"type": "comment.deleted", "graph_id": graph_id, "actor_id": current.id, "comment_id": comment_id},
        )
