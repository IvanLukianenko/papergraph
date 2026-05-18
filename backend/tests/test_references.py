"""End-to-end tests for reference discovery and import (Semantic Scholar mocked)."""
from __future__ import annotations

from app.schemas import ReferenceCandidate


def _stub_refs(*candidates: dict):
    async def _stub(_lookup_id: str, limit: int = 100):
        return [ReferenceCandidate(**c) for c in candidates]

    return _stub


def _new_graph(client, headers) -> str:
    return client.post("/api/graphs", json={"title": "G"}, headers=headers).json()["id"]


def _new_paper(client, headers, graph_id, **fields):
    body = {"title": "Source", "x": 0.0, "y": 0.0, **fields}
    return client.post(f"/api/graphs/{graph_id}/papers", json=body, headers=headers).json()


def test_discover_requires_id(client, auth_headers):
    gid = _new_graph(client, auth_headers)
    paper = _new_paper(client, auth_headers, gid)  # no doi/arxiv/s2 id
    r = client.post(f"/api/papers/{paper['id']}/references/discover", headers=auth_headers)
    assert r.status_code == 400
    assert "Semantic Scholar" in r.json()["detail"]


def test_discover_marks_existing(client, auth_headers, monkeypatch):
    gid = _new_graph(client, auth_headers)
    source = _new_paper(client, auth_headers, gid, title="Survey", doi="10.1/SURVEY")
    # An existing paper that also matches one of the references (by DOI).
    _new_paper(client, auth_headers, gid, title="Foo prior work", doi="10.1/foo")

    from app.routers import papers as papers_router

    monkeypatch.setattr(
        papers_router,
        "fetch_s2_references",
        _stub_refs(
            {"title": "Foo prior work", "doi": "10.1/FOO"},
            {"title": "Bar new ref", "year": 2020},
        ),
    )

    r = client.post(
        f"/api/papers/{source['id']}/references/discover",
        headers=auth_headers,
    )
    assert r.status_code == 200
    refs = r.json()["references"]
    assert len(refs) == 2
    by_title = {x["title"]: x for x in refs}
    assert by_title["Foo prior work"]["existing_paper_id"] is not None  # dedup hit
    assert by_title["Bar new ref"]["existing_paper_id"] is None


def test_import_creates_papers_and_cites_edges_and_dedups(client, auth_headers):
    gid = _new_graph(client, auth_headers)
    source = _new_paper(client, auth_headers, gid, title="Source", doi="10.1/src")
    existing = _new_paper(client, auth_headers, gid, title="Already here", doi="10.1/EXISTS")

    candidates = [
        # matches existing by DOI → no new paper, just an edge
        {"title": "Already Here", "doi": "10.1/exists"},
        # brand new
        {"title": "Fresh idea", "year": 2021},
        # second brand new, with arXiv id
        {"title": "Adam optimizer", "arxiv_id": "1412.6980"},
    ]
    r = client.post(
        f"/api/papers/{source['id']}/references/import",
        json={"candidates": candidates},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["created_papers"]) == 2
    assert body["skipped_papers"] == 1  # the dedup hit
    # all three candidates produced a cites edge
    assert len(body["created_edges"]) == 3
    assert all(e["kind"] == "cites" for e in body["created_edges"])
    assert all(e["source_id"] == source["id"] for e in body["created_edges"])

    # second import with the same candidates should skip both papers and edges
    r2 = client.post(
        f"/api/papers/{source['id']}/references/import",
        json={"candidates": candidates},
        headers=auth_headers,
    )
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["created_papers"] == []
    assert body2["created_edges"] == []
    assert body2["skipped_papers"] == 3
    assert body2["skipped_edges"] == 3
    # graph should now have: source + 1 pre-existing + 2 new = 4 papers
    bundle = client.get(f"/api/graphs/{gid}", headers=auth_headers).json()
    assert len(bundle["papers"]) == 4
    assert len(bundle["edges"]) == 3
    _ = existing  # used implicitly via dedup


def test_bibtex_import_creates_papers(client, auth_headers):
    gid = _new_graph(client, auth_headers)
    bibtex = r"""
@article{lecun2015deep,
  title   = {Deep learning},
  author  = {LeCun, Yann and Bengio, Yoshua and Hinton, Geoffrey},
  journal = {Nature},
  year    = {2015},
  doi     = {10.1038/nature14539}
}
@inproceedings{vaswani2017attention,
  title     = {Attention Is All You Need},
  author    = {Vaswani, Ashish},
  booktitle = {NeurIPS},
  year      = {2017}
}
"""
    r = client.post(
        f"/api/graphs/{gid}/import/bibtex",
        json={"bibtex": bibtex, "enrich": False, "origin_x": 100.0, "origin_y": 50.0},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["parsed_count"] == 2
    assert len(body["created_papers"]) == 2
    titles = {p["title"] for p in body["created_papers"]}
    assert titles == {"Deep learning", "Attention Is All You Need"}

    # Re-import → all dupes
    r2 = client.post(
        f"/api/graphs/{gid}/import/bibtex",
        json={"bibtex": bibtex, "enrich": False},
        headers=auth_headers,
    )
    assert r2.status_code == 200
    assert r2.json()["created_papers"] == []
    assert r2.json()["skipped_duplicates"] == 2


def test_bibtex_import_rejects_empty_or_garbage(client, auth_headers):
    gid = _new_graph(client, auth_headers)
    # validation: empty string fails Pydantic min_length
    r = client.post(
        f"/api/graphs/{gid}/import/bibtex",
        json={"bibtex": ""},
        headers=auth_headers,
    )
    assert r.status_code == 422
    # garbage: nothing parses → 400
    r = client.post(
        f"/api/graphs/{gid}/import/bibtex",
        json={"bibtex": "not bibtex at all"},
        headers=auth_headers,
    )
    assert r.status_code == 400
