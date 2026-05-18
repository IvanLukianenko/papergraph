def _new_graph(client, headers) -> str:
    return client.post("/api/graphs", json={"title": "G"}, headers=headers).json()["id"]


def _new_paper(client, headers, graph_id, title="P"):
    return client.post(
        f"/api/graphs/{graph_id}/papers",
        json={"title": title, "x": 0.0, "y": 0.0},
        headers=headers,
    ).json()


def test_paper_crud(client, auth_headers):
    gid = _new_graph(client, auth_headers)
    r = client.post(
        f"/api/graphs/{gid}/papers",
        json={
            "title": "Attention is all you need",
            "authors": ["Vaswani"],
            "year": 2017,
            "x": 12.5,
            "y": -3.0,
            "tags": ["transformer"],
        },
        headers=auth_headers,
    )
    assert r.status_code == 201
    paper = r.json()
    assert paper["title"].startswith("Attention")
    assert paper["tags"] == ["transformer"]

    r = client.patch(
        f"/api/papers/{paper['id']}",
        json={"notes": "core paper", "x": 10.0},
        headers=auth_headers,
    )
    assert r.status_code == 200
    assert r.json()["notes"] == "core paper"
    assert r.json()["x"] == 10.0

    r = client.delete(f"/api/papers/{paper['id']}", headers=auth_headers)
    assert r.status_code == 204
    bundle = client.get(f"/api/graphs/{gid}", headers=auth_headers).json()
    assert bundle["papers"] == []


def test_edge_validation_and_crud(client, auth_headers):
    gid = _new_graph(client, auth_headers)
    a = _new_paper(client, auth_headers, gid, "A")
    b = _new_paper(client, auth_headers, gid, "B")

    # source==target → 400
    bad = client.post(
        f"/api/graphs/{gid}/edges",
        json={"source_id": a["id"], "target_id": a["id"]},
        headers=auth_headers,
    )
    assert bad.status_code == 400

    r = client.post(
        f"/api/graphs/{gid}/edges",
        json={"source_id": a["id"], "target_id": b["id"], "kind": "cites", "label": "ref"},
        headers=auth_headers,
    )
    assert r.status_code == 201
    edge = r.json()
    assert edge["kind"] == "cites"

    r = client.patch(
        f"/api/edges/{edge['id']}",
        json={"kind": "extends", "notes": "builds on"},
        headers=auth_headers,
    )
    assert r.status_code == 200
    assert r.json()["kind"] == "extends"

    # deleting a paper cascades edges
    client.delete(f"/api/papers/{a['id']}", headers=auth_headers)
    bundle = client.get(f"/api/graphs/{gid}", headers=auth_headers).json()
    assert bundle["edges"] == []


def test_create_paper_dedupes_by_arxiv_id(client, auth_headers):
    gid = _new_graph(client, auth_headers)
    first = client.post(
        f"/api/graphs/{gid}/papers",
        json={"title": "Attention", "arxiv_id": "1706.03762", "x": 0, "y": 0},
        headers=auth_headers,
    )
    assert first.status_code == 201

    # Same arXiv id, different title → returns the existing paper with 200.
    dup = client.post(
        f"/api/graphs/{gid}/papers",
        json={"title": "Attention Is All You Need", "arxiv_id": "1706.03762", "x": 99, "y": 99},
        headers=auth_headers,
    )
    assert dup.status_code == 200
    assert dup.json()["id"] == first.json()["id"]
    # Original fields preserved — dedup hit doesn't overwrite.
    assert dup.json()["title"] == "Attention"

    bundle = client.get(f"/api/graphs/{gid}", headers=auth_headers).json()
    assert len(bundle["papers"]) == 1


def test_create_paper_dedupes_by_doi_and_title(client, auth_headers):
    gid = _new_graph(client, auth_headers)
    a = client.post(
        f"/api/graphs/{gid}/papers",
        json={"title": "Deep Learning", "doi": "10.1038/nature14539", "x": 0, "y": 0},
        headers=auth_headers,
    )
    assert a.status_code == 201

    # DOI casing differs → still matches.
    dup_doi = client.post(
        f"/api/graphs/{gid}/papers",
        json={"title": "Different title", "doi": "10.1038/NATURE14539", "x": 0, "y": 0},
        headers=auth_headers,
    )
    assert dup_doi.status_code == 200
    assert dup_doi.json()["id"] == a.json()["id"]

    # Title-only fallback (manual entry) — normalized title match.
    dup_title = client.post(
        f"/api/graphs/{gid}/papers",
        json={"title": "deep   learning!", "x": 0, "y": 0},
        headers=auth_headers,
    )
    assert dup_title.status_code == 200
    assert dup_title.json()["id"] == a.json()["id"]


def test_comments_on_paper_and_edge(client, auth_headers):
    gid = _new_graph(client, auth_headers)
    a = _new_paper(client, auth_headers, gid, "A")
    b = _new_paper(client, auth_headers, gid, "B")
    edge = client.post(
        f"/api/graphs/{gid}/edges",
        json={"source_id": a["id"], "target_id": b["id"]},
        headers=auth_headers,
    ).json()

    pc = client.post(
        "/api/comments",
        json={"paper_id": a["id"], "body": "first thought"},
        headers=auth_headers,
    )
    assert pc.status_code == 201
    assert pc.json()["author_name"] == "Alice"

    ec = client.post(
        "/api/comments",
        json={"edge_id": edge["id"], "body": "this connection is wobbly"},
        headers=auth_headers,
    )
    assert ec.status_code == 201

    # must specify exactly one of paper_id / edge_id
    bad = client.post(
        "/api/comments",
        json={"paper_id": a["id"], "edge_id": edge["id"], "body": "x"},
        headers=auth_headers,
    )
    assert bad.status_code == 400

    bundle = client.get(f"/api/graphs/{gid}", headers=auth_headers).json()
    assert len(bundle["comments"]) == 2
