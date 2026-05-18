"""Render a Graph as well-structured Markdown for LLM context attachment."""
from __future__ import annotations

from collections.abc import Iterable

from ..models import Comment, Graph


def graph_to_markdown(graph: Graph, comments: Iterable[Comment]) -> str:
    comments = list(comments)
    lines: list[str] = []
    lines.append(f"# {graph.title}")
    if graph.description:
        lines.append("")
        lines.append(graph.description)
    lines.append("")

    title_by_id = {p.id: p.title for p in graph.papers}

    lines.append(f"## Papers ({len(graph.papers)})")
    lines.append("")
    if not graph.papers:
        lines.append("_No papers yet._")
        lines.append("")
    for p in graph.papers:
        lines.append(f"### {p.title}")
        meta: list[str] = []
        if p.authors:
            meta.append(f"**Authors:** {', '.join(p.authors)}")
        if p.year:
            meta.append(f"**Year:** {p.year}")
        if p.venue:
            meta.append(f"**Venue:** {p.venue}")
        if p.doi:
            meta.append(f"**DOI:** `{p.doi}`")
        if p.arxiv_id:
            meta.append(f"**arXiv:** `{p.arxiv_id}`")
        if p.url:
            meta.append(f"**URL:** {p.url}")
        if p.tags:
            meta.append(f"**Tags:** {', '.join(p.tags)}")
        if meta:
            lines.append("")
            for m in meta:
                lines.append(f"- {m}")
        if p.abstract:
            lines.append("")
            lines.append(f"**Abstract:** {p.abstract}")
        if p.notes:
            lines.append("")
            lines.append(f"**Notes:** {p.notes}")
        paper_comments = [c for c in comments if c.paper_id == p.id]
        if paper_comments:
            lines.append("")
            lines.append("**Comments:**")
            for c in paper_comments:
                author = c.author.display_name if c.author else "Unknown"
                lines.append(
                    f"- _({author}, {c.created_at:%Y-%m-%d})_ {c.body}"
                )
        lines.append("")

    if graph.edges:
        lines.append(f"## Connections ({len(graph.edges)})")
        lines.append("")
        for e in graph.edges:
            src = title_by_id.get(e.source_id, e.source_id)
            dst = title_by_id.get(e.target_id, e.target_id)
            line = f"- **{src}** → _{e.kind}_ → **{dst}**"
            if e.label:
                line += f" — {e.label}"
            lines.append(line)
            if e.notes:
                lines.append(f"  > {e.notes}")
            edge_comments = [c for c in comments if c.edge_id == e.id]
            for c in edge_comments:
                author = c.author.display_name if c.author else "Unknown"
                lines.append(f"  > _({author})_ {c.body}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
