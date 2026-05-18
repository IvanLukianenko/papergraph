"""Tests for POST /api/papers/{id}/auto-link (Semantic Scholar mocked)."""
from __future__ import annotations

from app.schemas import ReferenceCandidate


def _stub(*candidates: dict):
    async def _f(_lookup_id: str, limit: int = 100):
        return [ReferenceCandidate(**c) for c in candidates]

    return _f


def _empty(_lookup_id: str, limit: int = 100):
    async def _f():
        return []

    return _f()


async def _empty_async(_lookup_id: str, limit: int = 100):
    return []


def _new_graph(client, headers) -> str:
    return client.post("/api/graphs", json={"title": "G"}, headers=headers).json()["id"]


def _new_paper(client, headers, graph_id, **fields):
    body = {"title": "P", "x": 0.0, "y": 0.0, **fields}
    return client.post(f"/api/graphs/{graph_id}/papers", json=body, headers=headers).json()


def test_auto_link_no_id_returns_empty(client, auth_headers, monkeypatch):
    gid = _new_graph(client, auth_headers)
    paper = _new_paper(client, auth_headers, gid)  # no doi/arxiv/s2

    r = client.post(f"/api/papers/{paper['id']}/auto-link", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["created_edges"] == []
    assert body["has_lookup_id"] is False


def test_auto_link_creates_outgoing_edges(client, auth_headers, monkeypatch):
    gid = _new_graph(client, auth_headers)
    cited = _new_paper(client, auth_headers, gid, title="Cited work", doi="10.1/cited")
    citing = _new_paper(client, auth_headers, gid, title="New paper", doi="10.1/new")

    from app.services import auto_links

    # New paper references one paper already in the graph (matched by DOI).
    monkeypatch.setattr(
        auto_links,
        "fetch_s2_references",
        _stub({"title": "Cited work", "doi": "10.1/CITED"}),
    )
    monkeypatch.setattr(auto_links, "fetch_s2_citations", _empty_async)

    r = client.post(f"/api/papers/{citing['id']}/auto-link", headers=auth_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    edges = body["created_edges"]
    assert len(edges) == 1
    assert edges[0]["source_id"] == citing["id"]
    assert edges[0]["target_id"] == cited["id"]
    assert edges[0]["kind"] == "cites"
    assert body["refs_scanned"] == 1
    assert body["citations_scanned"] == 0
    assert body["siblings"] == 1


def test_auto_link_creates_incoming_edges(client, auth_headers, monkeypatch):
    gid = _new_graph(client, auth_headers)
    citing_existing = _new_paper(client, auth_headers, gid, title="Survey", doi="10.1/survey")
    new = _new_paper(client, auth_headers, gid, title="Foundational", doi="10.1/found")

    from app.services import auto_links

    monkeypatch.setattr(auto_links, "fetch_s2_references", _empty_async)
    # An existing paper cites the new one.
    monkeypatch.setattr(
        auto_links,
        "fetch_s2_citations",
        _stub({"title": "Survey", "doi": "10.1/SURVEY"}),
    )

    r = client.post(f"/api/papers/{new['id']}/auto-link", headers=auth_headers)
    assert r.status_code == 200, r.text
    edges = r.json()["created_edges"]
    assert len(edges) == 1
    assert edges[0]["source_id"] == citing_existing["id"]
    assert edges[0]["target_id"] == new["id"]
    assert edges[0]["kind"] == "cites"


def test_auto_link_dedupes_against_existing_cites_edge(client, auth_headers, monkeypatch):
    gid = _new_graph(client, auth_headers)
    cited = _new_paper(client, auth_headers, gid, title="Old", doi="10.1/old")
    citing = _new_paper(client, auth_headers, gid, title="New", doi="10.1/new")
    # Manually create the cites edge first.
    client.post(
        f"/api/graphs/{gid}/edges",
        json={"source_id": citing["id"], "target_id": cited["id"], "kind": "cites"},
        headers=auth_headers,
    )

    from app.services import auto_links

    monkeypatch.setattr(
        auto_links,
        "fetch_s2_references",
        _stub({"title": "Old", "doi": "10.1/OLD"}),
    )
    monkeypatch.setattr(auto_links, "fetch_s2_citations", _empty_async)

    r = client.post(f"/api/papers/{citing['id']}/auto-link", headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["created_edges"] == []  # dedup hit, no new edges


def test_auto_link_matches_by_arxiv_id_and_title(client, auth_headers, monkeypatch):
    gid = _new_graph(client, auth_headers)
    by_arxiv = _new_paper(client, auth_headers, gid, title="A", arxiv_id="1234.5678")
    by_title = _new_paper(client, auth_headers, gid, title="Exact Title Match")
    citing = _new_paper(client, auth_headers, gid, title="Citer", doi="10.1/citer")

    from app.services import auto_links

    monkeypatch.setattr(
        auto_links,
        "fetch_s2_references",
        _stub(
            {"title": "different title", "arxiv_id": "1234.5678"},
            {"title": "exact title match"},  # case/whitespace-insensitive
            {"title": "no match anywhere", "doi": "10.1/nope"},
        ),
    )
    monkeypatch.setattr(auto_links, "fetch_s2_citations", _empty_async)

    r = client.post(f"/api/papers/{citing['id']}/auto-link", headers=auth_headers)
    assert r.status_code == 200
    edges = {(e["source_id"], e["target_id"]) for e in r.json()["created_edges"]}
    assert edges == {(citing["id"], by_arxiv["id"]), (citing["id"], by_title["id"])}


def test_auto_link_requires_editor(client, auth_headers, second_user, monkeypatch):
    gid = _new_graph(client, auth_headers)
    paper = _new_paper(client, auth_headers, gid, title="P", doi="10.1/p")

    # Non-member can't auto-link.
    r = client.post(f"/api/papers/{paper['id']}/auto-link", headers=second_user)
    assert r.status_code == 403
