import asyncio
from collections.abc import Iterable

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models import Graph, Paper, User
from ..permissions import require_editor
from ..services.broadcast import broadcaster
from ..schemas import (
    BibtexImportRequest,
    BibtexImportResponse,
    PaperCreate,
    PaperOut,
    ReferenceCandidate,
)
from ..services.bibtex import parse_bibtex
from ..services.fetch import fetch_metadata
from ..services.imports import find_existing_paper, grid_positions

router = APIRouter(prefix="/api/graphs/{graph_id}/import", tags=["imports"])

_ENRICH_CONCURRENCY = 5


async def _enrich_one(paper: PaperCreate, sem: asyncio.Semaphore) -> PaperCreate:
    """Best-effort enrichment via the existing fetch chain. Never fails."""
    query = paper.doi or paper.arxiv_id or paper.title
    if not query:
        return paper
    try:
        async with sem:
            result = await fetch_metadata(query)
    except Exception:
        return paper
    if not result:
        return paper
    merged = paper.model_dump()
    extra = result.model_dump()
    for key in ("authors", "year", "venue", "abstract", "url", "doi", "arxiv_id", "semantic_scholar_id"):
        if not merged.get(key) and extra.get(key):
            merged[key] = extra[key]
    return PaperCreate(**merged)


async def _enrich_all(papers: Iterable[PaperCreate]) -> list[PaperCreate]:
    sem = asyncio.Semaphore(_ENRICH_CONCURRENCY)
    return await asyncio.gather(*(_enrich_one(p, sem) for p in papers))


@router.post("/bibtex", response_model=BibtexImportResponse)
async def import_bibtex(
    payload: BibtexImportRequest,
    graph: Graph = Depends(require_editor),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
) -> BibtexImportResponse:
    parsed = parse_bibtex(payload.bibtex)
    if not parsed:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "No valid BibTeX entries found.",
        )

    if payload.enrich:
        parsed = await _enrich_all(parsed)

    existing = list(graph.papers)
    fresh: list[PaperCreate] = []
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
        len(fresh), origin=(payload.origin_x, payload.origin_y)
    )
    created: list[Paper] = []
    for paper_data, (x, y) in zip(fresh, positions):
        d = paper_data.model_dump()
        d["x"] = x
        d["y"] = y
        new = Paper(graph_id=graph.id, **d)
        db.add(new)
        created.append(new)
    db.commit()
    for p in created:
        db.refresh(p)

    paper_outs = [PaperOut.model_validate(p) for p in created]
    if paper_outs:
        await broadcaster.publish(
            graph.id,
            {
                "type": "bulk.imported",
                "graph_id": graph.id,
                "actor_id": current.id,
                "papers": [p.model_dump(mode="json") for p in paper_outs],
                "edges": [],
            },
        )
    return BibtexImportResponse(
        created_papers=paper_outs,
        parsed_count=len(parsed),
        skipped_duplicates=skipped,
    )
