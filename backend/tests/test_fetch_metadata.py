"""Tests for fetch_metadata source-cascade ordering.

Regression: ISSUE — when both fetch_arxiv and fetch_s2_by_id fail for an
arXiv-shaped query, fetch_metadata used to fall through to a free-text
Semantic Scholar search using the arXiv ID as keywords, returning whatever
paper happened to match (e.g. another paper that cited 1706.03762 in its
abstract). This silently saved the wrong paper into users' graphs.
"""
from __future__ import annotations

import asyncio

from app.schemas import FetchResult
from app.services import fetch as fetch_svc


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if False else asyncio.run(coro)


def _wrong_paper() -> FetchResult:
    return FetchResult(
        title="GLU Variants Improve Transformer",
        authors=["Noam Shazeer"],
        year=2020,
        venue="arXiv.org",
        abstract="...mentions arXiv:1706.03762 in body...",
        url="https://www.semanticscholar.org/paper/wrong",
        doi=None,
        arxiv_id="2002.05202",
        semantic_scholar_id="bdbf780",
        source="semantic_scholar",
    )


async def _none(*_args, **_kw):
    return None


async def _wrong(*_args, **_kw):
    return _wrong_paper()


def test_arxiv_id_does_not_fall_through_to_text_search(monkeypatch):
    monkeypatch.setattr(fetch_svc, "fetch_arxiv", _none)
    monkeypatch.setattr(fetch_svc, "fetch_s2_by_id", _none)
    monkeypatch.setattr(fetch_svc, "fetch_semantic_scholar", _wrong)

    result = _run(fetch_svc.fetch_metadata("1706.03762"))

    assert result is None, (
        "arXiv ID query must NOT fall through to free-text search — that "
        f"silently returns the wrong paper. Got: {result}"
    )


def test_doi_does_not_fall_through_to_text_search(monkeypatch):
    monkeypatch.setattr(fetch_svc, "fetch_crossref", _none)
    monkeypatch.setattr(fetch_svc, "fetch_s2_by_id", _none)
    monkeypatch.setattr(fetch_svc, "fetch_semantic_scholar", _wrong)

    result = _run(fetch_svc.fetch_metadata("10.1038/nature14539"))

    assert result is None


def test_arxiv_id_returns_arxiv_result_when_arxiv_available(monkeypatch):
    async def _arxiv_ok(arxiv_id):
        return FetchResult(
            title="Attention Is All You Need",
            authors=["Ashish Vaswani"],
            year=2017,
            venue="arXiv",
            abstract="...",
            url="https://arxiv.org/abs/1706.03762",
            doi=None,
            arxiv_id="1706.03762",
            semantic_scholar_id=None,
            source="arxiv",
        )

    monkeypatch.setattr(fetch_svc, "fetch_arxiv", _arxiv_ok)
    monkeypatch.setattr(fetch_svc, "fetch_s2_by_id", _none)
    monkeypatch.setattr(fetch_svc, "fetch_semantic_scholar", _wrong)

    result = _run(fetch_svc.fetch_metadata("1706.03762"))
    assert result is not None
    assert result.arxiv_id == "1706.03762"
    assert result.title == "Attention Is All You Need"


def test_arxiv_id_falls_back_to_s2_by_id_when_arxiv_flakes(monkeypatch):
    async def _s2_by_id_ok(lookup_id):
        assert lookup_id == "ARXIV:1706.03762"
        return FetchResult(
            title="Attention Is All You Need",
            authors=["Ashish Vaswani"],
            year=2017,
            venue="arXiv",
            abstract="...",
            url="https://arxiv.org/abs/1706.03762",
            doi=None,
            arxiv_id="1706.03762",
            semantic_scholar_id="s2-id",
            source="semantic_scholar",
        )

    monkeypatch.setattr(fetch_svc, "fetch_arxiv", _none)
    monkeypatch.setattr(fetch_svc, "fetch_s2_by_id", _s2_by_id_ok)
    monkeypatch.setattr(fetch_svc, "fetch_semantic_scholar", _wrong)

    result = _run(fetch_svc.fetch_metadata("1706.03762"))
    assert result is not None
    assert result.arxiv_id == "1706.03762"


def test_free_text_query_still_uses_semantic_scholar_search(monkeypatch):
    async def _s2_search(query):
        return FetchResult(
            title="Some paper about " + query,
            authors=["X"],
            year=2024,
            venue=None,
            abstract=None,
            url=None,
            doi=None,
            arxiv_id=None,
            semantic_scholar_id="s2-x",
            source="semantic_scholar",
        )

    monkeypatch.setattr(fetch_svc, "fetch_semantic_scholar", _s2_search)

    result = _run(fetch_svc.fetch_metadata("attention transformer architecture"))
    assert result is not None
    assert "attention transformer architecture" in result.title
