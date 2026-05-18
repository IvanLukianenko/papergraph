"""Tests for BibTeX parsing and reference dedup logic (offline)."""
from __future__ import annotations

import pytest

from app.schemas import ReferenceCandidate
from app.services.bibtex import parse_bibtex
from app.services.imports import find_existing_paper, grid_positions, normalize_title


SAMPLE_BIBTEX = r"""
@inproceedings{vaswani2017attention,
  title     = {Attention Is All You Need},
  author    = {Vaswani, Ashish and Shazeer, Noam and Parmar, Niki},
  booktitle = {NeurIPS},
  year      = {2017},
  doi       = {10.5555/3295222.3295349}
}

@article{lecun2015deep,
  title    = {Deep learning},
  author   = {LeCun, Yann and Bengio, Yoshua and Hinton, Geoffrey},
  journal  = {Nature},
  year     = {2015},
  volume   = {521},
  doi      = {10.1038/nature14539}
}

@misc{kingma2014adam,
  title         = {Adam: A Method for Stochastic Optimization},
  author        = {Kingma, Diederik P. and Ba, Jimmy},
  eprint        = {1412.6980},
  archivePrefix = {arXiv},
  year          = {2014}
}

@article{empty,
  author = {Nobody},
  year   = {2024}
}
"""


def test_parse_bibtex_extracts_basics():
    papers = parse_bibtex(SAMPLE_BIBTEX)
    titles = [p.title for p in papers]
    assert "Attention Is All You Need" in titles
    assert "Deep learning" in titles
    assert "Adam: A Method for Stochastic Optimization" in titles
    # entry without title is dropped
    assert len(papers) == 3


def test_parse_bibtex_authors_first_last_order():
    papers = parse_bibtex(SAMPLE_BIBTEX)
    by_title = {p.title: p for p in papers}
    assert by_title["Attention Is All You Need"].authors == [
        "Ashish Vaswani",
        "Noam Shazeer",
        "Niki Parmar",
    ]


def test_parse_bibtex_dois_and_arxiv():
    papers = parse_bibtex(SAMPLE_BIBTEX)
    by_title = {p.title: p for p in papers}
    assert by_title["Attention Is All You Need"].doi == "10.5555/3295222.3295349"
    assert by_title["Adam: A Method for Stochastic Optimization"].arxiv_id == "1412.6980"
    assert by_title["Deep learning"].venue == "Nature"
    assert by_title["Deep learning"].year == 2015


def test_parse_bibtex_empty_text_returns_empty():
    assert parse_bibtex("") == []


class _FakePaper:
    def __init__(self, **kw):
        self.id = kw.get("id", "p1")
        self.title = kw.get("title", "")
        self.doi = kw.get("doi")
        self.arxiv_id = kw.get("arxiv_id")
        self.semantic_scholar_id = kw.get("semantic_scholar_id")


def test_find_existing_paper_matches_by_each_key():
    papers = [
        _FakePaper(id="A", title="Alpha", doi="10.1/A"),
        _FakePaper(id="B", title="Beta", arxiv_id="1234.5678"),
        _FakePaper(id="C", title="Gamma", semantic_scholar_id="abc123"),
        _FakePaper(id="D", title="Delta Δ — Quantum?"),
    ]

    # by S2 id
    assert find_existing_paper(papers, ReferenceCandidate(title="x", semantic_scholar_id="abc123")).id == "C"
    # by DOI (case-insensitive)
    assert find_existing_paper(papers, ReferenceCandidate(title="y", doi="10.1/a")).id == "A"
    # by arXiv id
    assert find_existing_paper(papers, ReferenceCandidate(title="z", arxiv_id="1234.5678")).id == "B"
    # by normalized title (different punctuation)
    assert find_existing_paper(papers, ReferenceCandidate(title="DELTA Δ Quantum")).id == "D"
    # no match
    assert find_existing_paper(papers, ReferenceCandidate(title="nothing matches")) is None


def test_normalize_title():
    assert normalize_title("Attention Is All You Need") == "attentionisallyouneed"
    assert normalize_title("  HELLO!! World??  ") == "helloworld"
    assert normalize_title(None) == ""


def test_grid_positions():
    pts = grid_positions(7, origin=(10.0, 20.0), cols=3, spacing_x=100.0, spacing_y=50.0)
    assert pts[0] == (10.0, 20.0)
    assert pts[2] == (210.0, 20.0)
    assert pts[3] == (10.0, 70.0)  # wraps
    assert len(pts) == 7
