from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models import Edge, Graph, Paper, User
from ..permissions import (
    require_editor,
    require_paper_editor,
    require_paper_viewer,
)
from ..schemas import (
    AutoLinkResponse,
    DiscoveredReference,
    DiscoveredReferences,
    EdgeOut,
    ImportReferencesRequest,
    ImportReferencesResponse,
    PaperCreate,
    PaperOut,
    PaperUpdate,
    ReferenceCandidate,
)
from ..services.auto_links import auto_link_paper
from ..services.broadcast import broadcaster
from ..services.fetch import _s2_lookup_id, fetch_s2_references
from ..services.imports import find_existing_paper, grid_positions

router = APIRouter(prefix="/api/graphs/{graph_id}/papers", tags=["papers"])


@router.post("", response_model=PaperOut, status_code=status.HTTP_201_CREATED)
async def create_paper(
    payload: PaperCreate,
    response: Response,
    graph: Graph = Depends(require_editor),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> PaperOut:
    # Dedup against papers already in this graph by S2 id / DOI / arXiv id /
    # normalized title. A duplicate paste (e.g. retrying a flaky add) returns
    # the existing paper with HTTP 200 instead of creating a second node.
    candidate = ReferenceCandidate(
        title=payload.title,
        doi=payload.doi,
        arxiv_id=payload.arxiv_id,
        semantic_scholar_id=payload.semantic_scholar_id,
    )
    existing = find_existing_paper(graph.papers, candidate)
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return PaperOut.model_validate(existing)

    paper = Paper(graph_id=graph.id, **payload.model_dump())
    db.add(paper)
    db.commit()
    db.refresh(paper)
    out = PaperOut.model_validate(paper)
    await broadcaster.publish(
        graph.id,
        {"type": "paper.created", "graph_id": graph.id, "actor_id": current.id, "paper": out.model_dump(mode="json")},
    )
    return out


paper_router = APIRouter(prefix="/api/papers", tags=["papers"])


@paper_router.patch("/{paper_id}", response_model=PaperOut)
async def update_paper(
    payload: PaperUpdate,
    paper: Paper = Depends(require_paper_editor),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> PaperOut:
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(paper, field, value)
    db.commit()
    db.refresh(paper)
    out = PaperOut.model_validate(paper)
    await broadcaster.publish(
        paper.graph_id,
        {"type": "paper.updated", "graph_id": paper.graph_id, "actor_id": current.id, "paper": out.model_dump(mode="json")},
    )
    return out


@paper_router.delete("/{paper_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_paper(
    paper: Paper = Depends(require_paper_editor),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> None:
    paper_id = paper.id
    graph_id = paper.graph_id
    db.delete(paper)
    db.commit()
    await broadcaster.publish(
        graph_id,
        {"type": "paper.deleted", "graph_id": graph_id, "actor_id": current.id, "paper_id": paper_id},
    )


@paper_router.post("/{paper_id}/auto-link", response_model=AutoLinkResponse)
async def auto_link(
    paper: Paper = Depends(require_paper_editor),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> AutoLinkResponse:
    """Auto-create cites edges to/from existing papers in the same graph via S2."""
    result = await auto_link_paper(db, paper)
    outs = [EdgeOut.model_validate(e) for e in result.edges]
    for out in outs:
        await broadcaster.publish(
            paper.graph_id,
            {
                "type": "edge.created",
                "graph_id": paper.graph_id,
                "actor_id": current.id,
                "edge": out.model_dump(mode="json"),
            },
        )
    return AutoLinkResponse(
        created_edges=outs,
        refs_scanned=result.refs_scanned,
        citations_scanned=result.citations_scanned,
        siblings=result.siblings,
        has_lookup_id=result.has_lookup_id,
    )


@paper_router.post("/{paper_id}/references/discover", response_model=DiscoveredReferences)
async def discover_references(
    paper: Paper = Depends(require_paper_viewer),
) -> DiscoveredReferences:
    lookup = _s2_lookup_id(paper.semantic_scholar_id, paper.doi, paper.arxiv_id)
    if not lookup:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "This paper has no DOI, arXiv ID, or Semantic Scholar ID — can't look up references.",
        )
    refs = await fetch_s2_references(lookup)
    existing = list(paper.graph.papers)
    discovered = []
    for r in refs:
        match = find_existing_paper(existing, r)
        discovered.append(
            DiscoveredReference(**r.model_dump(), existing_paper_id=match.id if match else None)
        )
    return DiscoveredReferences(source_paper_id=paper.id, references=discovered)


@paper_router.post("/{paper_id}/references/import", response_model=ImportReferencesResponse)
async def import_references(
    payload: ImportReferencesRequest,
    paper: Paper = Depends(require_paper_editor),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> ImportReferencesResponse:
    graph = paper.graph
    existing_papers = list(graph.papers)
    existing_edges = {(e.source_id, e.target_id) for e in graph.edges if e.kind == "cites"}

    created_papers: list[Paper] = []
    created_edges: list[Edge] = []
    skipped_papers = 0
    skipped_edges = 0

    new_count = sum(
        1 for c in payload.candidates if find_existing_paper(existing_papers, c) is None
    )
    positions = grid_positions(
        new_count, origin=(paper.x - 2 * 260.0, paper.y + 200.0)
    )
    pos_iter = iter(positions)

    for cand in payload.candidates:
        match = find_existing_paper(existing_papers, cand)
        if match is None:
            x, y = next(pos_iter)
            new_paper = Paper(
                graph_id=graph.id,
                title=cand.title,
                authors=cand.authors or None,
                year=cand.year,
                venue=cand.venue,
                abstract=cand.abstract,
                url=cand.url,
                doi=cand.doi,
                arxiv_id=cand.arxiv_id,
                semantic_scholar_id=cand.semantic_scholar_id,
                x=x,
                y=y,
            )
            db.add(new_paper)
            db.flush()
            existing_papers.append(new_paper)
            created_papers.append(new_paper)
            target_id = new_paper.id
        else:
            skipped_papers += 1
            target_id = match.id

        if (paper.id, target_id) in existing_edges or paper.id == target_id:
            skipped_edges += 1
            continue
        edge = Edge(graph_id=graph.id, source_id=paper.id, target_id=target_id, kind="cites")
        db.add(edge)
        existing_edges.add((paper.id, target_id))
        created_edges.append(edge)

    db.commit()
    for p in created_papers:
        db.refresh(p)
    for e in created_edges:
        db.refresh(e)

    paper_outs = [PaperOut.model_validate(p) for p in created_papers]
    edge_outs = [EdgeOut.model_validate(e) for e in created_edges]
    await broadcaster.publish(
        graph.id,
        {
            "type": "bulk.imported",
            "graph_id": graph.id,
            "actor_id": current.id,
            "papers": [p.model_dump(mode="json") for p in paper_outs],
            "edges": [e.model_dump(mode="json") for e in edge_outs],
        },
    )

    return ImportReferencesResponse(
        created_papers=paper_outs,
        created_edges=edge_outs,
        skipped_papers=skipped_papers,
        skipped_edges=skipped_edges,
    )
