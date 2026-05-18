"""Auto-discover cites edges between a paper and its graph siblings.

Given a freshly-added paper P with a DOI / arXiv ID / Semantic Scholar ID,
ask S2 for both directions of the citation relationship and create a `cites`
edge for every match against papers already in the same graph:

  * Outgoing  — P references X (already in graph)  → edge source=P, target=X.
  * Incoming  — X (in graph) cites P                → edge source=X, target=P.

Existing `cites` edges (in either direction) are deduped.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

from sqlalchemy.orm import Session

from ..models import Edge, Paper
from .fetch import _s2_lookup_id, fetch_s2_citations, fetch_s2_references
from .imports import find_existing_paper


@dataclass
class AutoLinkResult:
    edges: list[Edge]
    refs_scanned: int
    citations_scanned: int
    siblings: int
    has_lookup_id: bool


async def auto_link_paper(db: Session, paper: Paper) -> AutoLinkResult:
    """Discover and persist cites edges between paper and existing siblings.

    Returns counts alongside the newly inserted edges so callers can tell
    "S2 had no data" apart from "S2 returned data but nothing matched."
    """
    lookup = _s2_lookup_id(paper.semantic_scholar_id, paper.doi, paper.arxiv_id)
    if not lookup:
        return AutoLinkResult([], 0, 0, 0, has_lookup_id=False)

    refs, citations = await asyncio.gather(
        fetch_s2_references(lookup),
        fetch_s2_citations(lookup),
    )

    siblings = (
        db.query(Paper)
        .filter(Paper.graph_id == paper.graph_id, Paper.id != paper.id)
        .all()
    )
    if not siblings:
        return AutoLinkResult([], len(refs), len(citations), 0, has_lookup_id=True)

    existing_pairs = {
        (e.source_id, e.target_id)
        for e in db.query(Edge)
        .filter(Edge.graph_id == paper.graph_id, Edge.kind == "cites")
        .all()
    }

    created: list[Edge] = []

    def _add(source_id: str, target_id: str) -> None:
        if source_id == target_id:
            return
        pair = (source_id, target_id)
        if pair in existing_pairs:
            return
        existing_pairs.add(pair)
        edge = Edge(
            graph_id=paper.graph_id,
            source_id=source_id,
            target_id=target_id,
            kind="cites",
        )
        db.add(edge)
        created.append(edge)

    for ref in refs:
        match = find_existing_paper(siblings, ref)
        if match is not None:
            _add(paper.id, match.id)

    for cite in citations:
        match = find_existing_paper(siblings, cite)
        if match is not None:
            _add(match.id, paper.id)

    if created:
        db.commit()
        for e in created:
            db.refresh(e)
    return AutoLinkResult(
        created, len(refs), len(citations), len(siblings), has_lookup_id=True
    )
