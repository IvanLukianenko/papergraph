"""Tests for MCP resources and prompts."""
from __future__ import annotations

import asyncio

import pytest

from app.database import SessionLocal
from app.mcp_server import (
    _mcp_user,
    add_comment,
    add_paper,
    connect_papers,
    create_graph,
    expand_references_prompt,
    find_gaps_prompt,
    graph_resource,
    summarize_graph_prompt,
)
from app.models import User


def _user_from_token(client, headers) -> User:
    body = client.get("/api/auth/me", headers=headers).json()
    db = SessionLocal()
    try:
        return db.get(User, body["id"])
    finally:
        db.close()


@pytest.fixture
def alice(client, auth_headers):
    return _user_from_token(client, auth_headers)


@pytest.fixture
def bob(client, second_user):
    return _user_from_token(client, second_user)


def _populated_graph(alice: User) -> str:
    """Build a small graph as Alice and return its id."""
    tok = _mcp_user.set(alice)
    try:
        g = create_graph("Diffusion survey", "Reading week notes")
        a = asyncio.run(
            add_paper(
                g["id"],
                title="Denoising Diffusion Probabilistic Models",
                authors=["Ho", "Jain", "Abbeel"],
                year=2020,
                doi="10.5555/DDPM",
                tags=["diffusion", "score-matching"],
                notes="Foundational; uses simplified VLB.",
            )
        )
        b = asyncio.run(
            add_paper(
                g["id"],
                title="Score-Based Generative Modeling",
                authors=["Song"],
                year=2021,
                arxiv_id="2011.13456",
            )
        )
        asyncio.run(connect_papers(a["id"], b["id"], kind="extends", label="continuous time"))
        asyncio.run(add_comment("paper", a["id"], "Worth re-reading section 3."))
    finally:
        _mcp_user.reset(tok)
    return g["id"]


# ----- resource -----


def test_graph_resource_returns_structured_markdown(alice):
    graph_id = _populated_graph(alice)
    tok = _mcp_user.set(alice)
    try:
        md = graph_resource(graph_id)
    finally:
        _mcp_user.reset(tok)

    # Header + sections
    assert "# Diffusion survey" in md
    assert "## Papers (2)" in md
    assert "## Connections (1)" in md
    # Both papers
    assert "Denoising Diffusion Probabilistic Models" in md
    assert "Score-Based Generative Modeling" in md
    # Metadata rendered
    assert "Ho, Jain, Abbeel" in md
    assert "10.5555/DDPM" in md
    assert "2011.13456" in md
    assert "diffusion, score-matching" in md
    # Notes + comments rendered
    assert "Foundational" in md
    assert "Worth re-reading" in md
    # Edge rendering
    assert "_extends_" in md
    assert "continuous time" in md


def test_graph_resource_enforces_membership(alice, bob):
    graph_id = _populated_graph(alice)

    tok = _mcp_user.set(bob)
    try:
        with pytest.raises(PermissionError, match="viewer"):
            graph_resource(graph_id)
    finally:
        _mcp_user.reset(tok)


def test_graph_resource_404_when_missing(alice):
    tok = _mcp_user.set(alice)
    try:
        with pytest.raises(ValueError, match="not found"):
            graph_resource("does-not-exist")
    finally:
        _mcp_user.reset(tok)


def test_graph_resource_renders_empty_graph(alice):
    tok = _mcp_user.set(alice)
    try:
        g = create_graph("Empty", None)
        md = graph_resource(g["id"])
    finally:
        _mcp_user.reset(tok)
    assert "# Empty" in md
    assert "## Papers (0)" in md
    assert "_No papers yet._" in md
    # No connections section when there are no edges
    assert "## Connections" not in md


# ----- prompts (no auth needed; they're just text templates) -----


def test_summarize_graph_prompt_contains_graph_id_and_instructions():
    text = summarize_graph_prompt("abc123")
    assert "abc123" in text
    assert "Themes" in text
    assert "literature review" in text.lower()


def test_find_gaps_prompt_mentions_relevant_tools():
    text = find_gaps_prompt("xyz")
    # The prompt should steer the agent toward our actual tools
    assert "find_references" in text
    assert "Unconnected nodes" in text


def test_expand_references_prompt_walks_through_pipeline():
    text = expand_references_prompt("paper42")
    assert "paper42" in text
    assert "find_references" in text
    assert "add_paper_from_url" in text
    assert "connect_papers" in text
