"""Helpers for bulk paper import and citation discovery."""
from __future__ import annotations

import re
from collections.abc import Iterable

from ..models import Paper
from ..schemas import ReferenceCandidate

_TITLE_NORM = re.compile(r"[^a-z0-9]+")


def normalize_title(title: str | None) -> str:
    if not title:
        return ""
    return _TITLE_NORM.sub("", title.lower())


def find_existing_paper(papers: Iterable[Paper], cand: ReferenceCandidate) -> Paper | None:
    """Match a candidate against papers already in a graph.

    Order: Semantic Scholar id → DOI → arXiv id → normalized title.
    """
    cand_doi = cand.doi.lower() if cand.doi else None
    cand_norm_title = normalize_title(cand.title)
    cand_arxiv = cand.arxiv_id
    cand_s2 = cand.semantic_scholar_id

    for p in papers:
        if cand_s2 and p.semantic_scholar_id and p.semantic_scholar_id == cand_s2:
            return p
        if cand_doi and p.doi and p.doi.lower() == cand_doi:
            return p
        if cand_arxiv and p.arxiv_id and p.arxiv_id == cand_arxiv:
            return p
        if cand_norm_title and normalize_title(p.title) == cand_norm_title:
            return p
    return None


def grid_positions(
    count: int,
    origin: tuple[float, float] = (0.0, 0.0),
    cols: int = 5,
    spacing_x: float = 260.0,
    spacing_y: float = 160.0,
) -> list[tuple[float, float]]:
    return [
        (origin[0] + (i % cols) * spacing_x, origin[1] + (i // cols) * spacing_y)
        for i in range(count)
    ]
