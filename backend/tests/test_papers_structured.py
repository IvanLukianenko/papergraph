"""Tests for the new structured fields on Paper.

methodology_summary / result_quotes / connects_to_hypotheses round-trip
via PATCH /api/papers/{id}, with strict relation enum validation.
"""
from __future__ import annotations


def _new_graph(client, headers) -> str:
    return client.post("/api/graphs", json={"title": "G"}, headers=headers).json()["id"]


def _new_paper(client, headers, graph_id, title="P"):
    return client.post(
        f"/api/graphs/{graph_id}/papers",
        json={"title": title, "x": 0, "y": 0},
        headers=headers,
    ).json()


def test_paper_freshly_created_has_null_structured_fields(client, auth_headers):
    gid = _new_graph(client, auth_headers)
    p = _new_paper(client, auth_headers, gid)
    assert p["methodology_summary"] is None
    assert p["result_quotes"] is None
    assert p["connects_to_hypotheses"] is None


def test_methodology_summary_round_trips(client, auth_headers):
    gid = _new_graph(client, auth_headers)
    p = _new_paper(client, auth_headers, gid)
    r = client.patch(
        f"/api/papers/{p['id']}",
        json={"methodology_summary": "Trains a 7B model on dedup'd C4."},
        headers=auth_headers,
    )
    assert r.status_code == 200
    assert r.json()["methodology_summary"] == "Trains a 7B model on dedup'd C4."

    # Re-read confirms persistence.
    r2 = client.get(f"/api/graphs/{gid}", headers=auth_headers)
    paper_back = next(pp for pp in r2.json()["papers"] if pp["id"] == p["id"])
    assert paper_back["methodology_summary"] == "Trains a 7B model on dedup'd C4."


def test_result_quotes_round_trip_as_json_array(client, auth_headers):
    gid = _new_graph(client, auth_headers)
    p = _new_paper(client, auth_headers, gid)
    quotes = [
        "Our 7B model outperforms 13B baseline by 2.3 PPL.",
        "Dedup contributed 1.1 PPL of the gain.",
    ]
    r = client.patch(
        f"/api/papers/{p['id']}",
        json={"result_quotes": quotes},
        headers=auth_headers,
    )
    assert r.status_code == 200
    assert r.json()["result_quotes"] == quotes


def test_connects_to_hypotheses_round_trip(client, auth_headers):
    gid = _new_graph(client, auth_headers)
    p = _new_paper(client, auth_headers, gid)
    payload = {
        "connects_to_hypotheses": [
            {"hypothesis": "Dedup beats filtering", "relation": "supports"},
            {"hypothesis": "Quality scaling laws", "relation": "introduces"},
        ]
    }
    r = client.patch(
        f"/api/papers/{p['id']}", json=payload, headers=auth_headers
    )
    assert r.status_code == 200
    out = r.json()["connects_to_hypotheses"]
    assert len(out) == 2
    assert out[0]["hypothesis"] == "Dedup beats filtering"
    assert out[0]["relation"] == "supports"
    assert out[1]["relation"] == "introduces"


def test_invalid_relation_returns_422(client, auth_headers):
    gid = _new_graph(client, auth_headers)
    p = _new_paper(client, auth_headers, gid)
    r = client.patch(
        f"/api/papers/{p['id']}",
        json={
            "connects_to_hypotheses": [
                {"hypothesis": "Some hyp", "relation": "magic"}
            ]
        },
        headers=auth_headers,
    )
    # Pydantic Literal-validated; FastAPI returns 422 for body validation.
    assert r.status_code == 422
