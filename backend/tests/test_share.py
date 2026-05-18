def test_public_share_does_not_leak_scratchpad(client, auth_headers):
    """The public share endpoint must not leak Wedge-A internal fields.

    Specifically: graph.scratchpad and per-paper notes / methodology_summary /
    result_quotes / connects_to_hypotheses are internal team thinking and
    must NOT ship in the anonymous public bundle. Public-facing fields
    (title, authors, abstract, url, etc.) must still be present.
    """
    # Create graph as the owner.
    gid = client.post(
        "/api/graphs",
        json={"title": "Public-ish"},
        headers=auth_headers,
    ).json()["id"]

    # Add a paper packed with sensitive internal annotations.
    paper = client.post(
        f"/api/graphs/{gid}/papers",
        json={
            "title": "Public Title",
            "authors": ["Alice"],
            "abstract": "Public abstract.",
            "url": "https://example.com/paper",
            "notes": "INTERNAL: candid concerns about reviewer 2",
            "methodology_summary": "INTERNAL: methodology critique only the team should see",
            "result_quotes": ["INTERNAL: verbatim quote our team flagged"],
            "connects_to_hypotheses": [
                {"hypothesis": "INTERNAL hypothesis text", "relation": "supports"}
            ],
        },
        headers=auth_headers,
    ).json()

    # Set the graph scratchpad — full team agenda, must never leak.
    sp = client.patch(
        f"/api/graphs/{gid}/scratchpad",
        json={"content": "SECRET TEAM AGENDA — do not share"},
        headers=auth_headers,
    )
    assert sp.status_code == 200, sp.text

    # Create a public share link.
    r = client.post(
        f"/api/graphs/{gid}/shares",
        json={"can_comment": False},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    slug = r.json()["slug"]

    # Anonymous read of the public bundle.
    public = client.get(f"/api/public/graphs/{slug}")
    assert public.status_code == 200
    body = public.json()

    # ---- The graph payload must NOT carry scratchpad ----
    graph_payload = body["graph"]
    assert "scratchpad" not in graph_payload, (
        f"scratchpad leaked to anonymous viewer: {graph_payload.get('scratchpad')!r}"
    )
    # Public-facing fields are still there.
    assert graph_payload["title"] == "Public-ish"
    assert graph_payload["id"] == gid

    # No JSON-encoded copy of the secret anywhere in the graph payload either.
    import json as _json
    assert "SECRET TEAM AGENDA" not in _json.dumps(graph_payload)

    # ---- Each paper must NOT carry internal-only fields ----
    assert len(body["papers"]) == 1
    pub_paper = body["papers"][0]
    forbidden = {
        "notes",
        "methodology_summary",
        "result_quotes",
        "connects_to_hypotheses",
    }
    leaked = forbidden & set(pub_paper.keys())
    assert not leaked, f"Internal paper fields leaked publicly: {leaked}"

    # And just to be certain: no JSON-encoded INTERNAL marker anywhere.
    assert "INTERNAL" not in _json.dumps(body), (
        "Internal marker text leaked into public bundle JSON"
    )

    # Public surface still preserved.
    assert pub_paper["id"] == paper["id"]
    assert pub_paper["title"] == "Public Title"
    assert pub_paper["authors"] == ["Alice"]
    assert pub_paper["abstract"] == "Public abstract."
    assert pub_paper["url"] == "https://example.com/paper"


def test_public_share_link(client, auth_headers, second_user):
    gid = client.post("/api/graphs", json={"title": "Public-ish"}, headers=auth_headers).json()["id"]
    paper = client.post(
        f"/api/graphs/{gid}/papers",
        json={"title": "Hello"},
        headers=auth_headers,
    ).json()
    client.post(
        "/api/comments",
        json={"paper_id": paper["id"], "body": "note"},
        headers=auth_headers,
    )

    r = client.post(
        f"/api/graphs/{gid}/shares",
        json={"can_comment": False},
        headers=auth_headers,
    )
    assert r.status_code == 201
    slug = r.json()["slug"]

    # Anyone can read the public bundle without auth
    public = client.get(f"/api/public/graphs/{slug}")
    assert public.status_code == 200
    assert public.json()["graph"]["title"] == "Public-ish"
    assert len(public.json()["papers"]) == 1
    assert len(public.json()["comments"]) == 1

    # Bob can't revoke Alice's share link
    share_id = r.json()["id"]
    forbid = client.delete(f"/api/shares/{share_id}", headers=second_user)
    assert forbid.status_code == 403

    # Alice can
    rm = client.delete(f"/api/shares/{share_id}", headers=auth_headers)
    assert rm.status_code == 204
    assert client.get(f"/api/public/graphs/{slug}").status_code == 404
