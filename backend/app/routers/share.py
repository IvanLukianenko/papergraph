from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models import Comment, Graph, ShareLink, User
from ..permissions import require_owner
from ..schemas import (
    CommentOut,
    EdgeOut,
    PublicGraphBundle,
    PublicGraphOut,
    PublicPaperOut,
    ShareLinkCreate,
    ShareLinkOut,
)

router = APIRouter(tags=["share"])


@router.post(
    "/api/graphs/{graph_id}/shares",
    response_model=ShareLinkOut,
    status_code=status.HTTP_201_CREATED,
)
def create_share(
    payload: ShareLinkCreate,
    graph: Graph = Depends(require_owner),
    db: Session = Depends(get_db),
) -> ShareLinkOut:
    link = ShareLink(graph_id=graph.id, can_comment=payload.can_comment)
    db.add(link)
    db.commit()
    db.refresh(link)
    return ShareLinkOut.model_validate(link)


@router.get("/api/graphs/{graph_id}/shares", response_model=list[ShareLinkOut])
def list_shares(
    graph: Graph = Depends(require_owner),
) -> list[ShareLinkOut]:
    return [ShareLinkOut.model_validate(s) for s in graph.share_links]


@router.delete("/api/shares/{share_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_share(
    share_id: str,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> None:
    link = db.get(ShareLink, share_id)
    if not link:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Share link not found")
    if link.graph.owner_id != current.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not your share link")
    db.delete(link)
    db.commit()


@router.get("/api/public/graphs/{slug}", response_model=PublicGraphBundle)
def public_graph(slug: str, db: Session = Depends(get_db)) -> PublicGraphBundle:
    link = db.query(ShareLink).filter(ShareLink.slug == slug).first()
    if not link:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Share link not found")
    graph = link.graph
    paper_ids = [p.id for p in graph.papers]
    edge_ids = [e.id for e in graph.edges]
    comments: list[Comment] = []
    if paper_ids or edge_ids:
        comments = (
            db.query(Comment)
            .filter((Comment.paper_id.in_(paper_ids)) | (Comment.edge_id.in_(edge_ids)))
            .all()
        )
    # Wedge-A added internal fields (graph.scratchpad + per-paper notes /
    # methodology_summary / result_quotes / connects_to_hypotheses). The
    # PublicGraphOut / PublicPaperOut schemas omit these so they cannot be
    # exfiltrated by anyone who holds the share slug.
    return PublicGraphBundle(
        graph=PublicGraphOut.model_validate(graph),
        papers=[PublicPaperOut.model_validate(p) for p in graph.papers],
        edges=[EdgeOut.model_validate(e) for e in graph.edges],
        comments=[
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
        ],
    )
