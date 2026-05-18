"""Read-side aggregation for the morning-brief skill and the Today surface.

This module is pure: it takes a SQLAlchemy session and a graph id and returns
fully-populated Pydantic models. No HTTP/MCP/auth knowledge — callers are
responsible for permission checks.

Two entry points:
- `build_brief_bundle` — recent + notes-touched papers with their edges,
  truncated for token-efficient agent consumption.
- `build_today_bundle` — superset for the Today web surface: aggregated
  hypotheses, 24h activity feed, contested pairs, gap heuristics, and the
  latest digest extracted from the scratchpad.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from pydantic import ValidationError
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from ..models import Comment, Edge, Graph, Paper
from ..schemas import (
    AggregatedHypothesis,
    BriefEdge,
    BriefPaper,
    CommentCreatedActivity,
    ContestedPair,
    DigestSummary,
    EdgeCreatedActivity,
    GapItem,
    HypothesisConnection,
    HypothesisCounts,
    PaperCreatedActivity,
    PaperUpdatedActivity,
    RecentActivityOut,
    TodayActivityOut,
    TodayBundleOut,
)
from ..schemas import ActivityEvent  # type alias (discriminated union)

logger = logging.getLogger(__name__)

# Edges with these kinds carry stronger semantic signal — preserve them when
# capping per-paper edges. Lower numeric rank = higher priority.
_EDGE_PRIORITY: dict[str, int] = {
    "cites": 0,
    "contradicts": 0,
    "extends": 1,
    "refutes": 1,
    "related": 2,
    "custom": 3,
}

# Matches `## Digest 2026-05-02` or `## Digest 2026-05-02 06:14`.
_DIGEST_HEADING_RE = re.compile(
    r"^##\s+Digest\s+(?P<date>\d{4}-\d{2}-\d{2})(?:\s+(?P<time>\d{2}:\d{2}))?",
    re.MULTILINE,
)

# Triple-backtick fenced code block. We strip these out before scanning for
# digest headings so a literal `## Digest 2099-01-01` inside a code block
# can't be mistaken for a real heading.
_FENCE_RE = re.compile(r"```[\s\S]*?```")

# Zero-width / format characters that should not influence canonicalization:
# U+200B ZWSP, U+200C ZWNJ, U+200D ZWJ, U+FEFF BOM/ZWNBSP.
_ZERO_WIDTH_RE = re.compile(r"[​‌‍﻿]")


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _aware(ts: datetime | None) -> datetime | None:
    """Coerce naive timestamps to UTC.

    Defensive: any naive `datetime` from legacy rows or test fixtures is
    treated as UTC before comparison. Postgres `TIMESTAMPTZ` round-trips
    with tz info, but the coercion stays as a safety net.
    """
    if ts is None:
        return None
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc)
    return ts


def _truncate(text: str | None, max_chars: int) -> str | None:
    if text is None:
        return None
    if len(text) <= max_chars:
        return text
    return text[: max_chars].rstrip() + "…"


def _canonicalize_hypothesis(text: str) -> str:
    """Unicode-aware key for grouping hypothesis surface forms.

    Pipeline: NFKC compatibility-normalize → casefold (locale-independent;
    handles `ß → ss`, dotted-I correctly) → strip zero-width / BOM
    characters → collapse all Unicode whitespace (NBSP, ZWNBSP, etc.) into
    single ASCII spaces → trim. Per design doc: exact-after-normalization
    only (no fuzzy match).
    """
    if not text:
        return ""
    norm = unicodedata.normalize("NFKC", text).casefold()
    norm = _ZERO_WIDTH_RE.sub("", norm)
    norm = re.sub(r"\s+", " ", norm).strip()
    return norm


def _select_top_edges(
    edges: list[Edge], max_edges: int
) -> list[Edge]:
    """Cap edges per paper, preserving the most meaningful kinds.

    Stable sort by priority then created_at (newest first) so reruns are
    deterministic for the same input.
    """
    if len(edges) <= max_edges:
        return edges
    return sorted(
        edges,
        key=lambda e: (
            _EDGE_PRIORITY.get(e.kind, 99),
            -((_aware(e.created_at) or _now_utc()).timestamp()),
        ),
    )[:max_edges]


def _to_brief_paper(
    paper: Paper, edges: list[Edge], max_field_chars: int, max_edges_per_paper: int
) -> BriefPaper:
    """Convert a Paper ORM row to its truncated bundle representation."""
    cths: list[HypothesisConnection] | None = None
    if paper.connects_to_hypotheses:
        cths = []
        for entry in paper.connects_to_hypotheses:
            try:
                cths.append(HypothesisConnection.model_validate(entry))
            except ValidationError as exc:
                # Malformed legacy / hand-written rows happen — drop them
                # but log so we don't lose visibility on data corruption.
                logger.warning(
                    "morning_brief.dropped_malformed_hypothesis paper_id=%s reason=%s",
                    paper.id,
                    exc.errors()[0].get("msg", "validation_error"),
                )
                continue
        cths = cths or None

    capped = _select_top_edges(edges, max_edges_per_paper)
    return BriefPaper(
        id=paper.id,
        title=paper.title,
        authors=paper.authors,
        year=paper.year,
        notes=_truncate(paper.notes, max_field_chars),
        methodology_summary=_truncate(paper.methodology_summary, max_field_chars),
        abstract=_truncate(paper.abstract, max_field_chars),
        result_quotes=paper.result_quotes,
        connects_to_hypotheses=cths,
        created_at=_aware(paper.created_at) or _now_utc(),
        updated_at=_aware(paper.updated_at) or _now_utc(),
        edges=[
            BriefEdge(
                id=e.id,
                source_id=e.source_id,
                target_id=e.target_id,
                kind=e.kind,
                label=e.label,
            )
            for e in capped
        ],
    )


def build_brief_bundle(
    db: Session,
    graph_id: str,
    *,
    since_hours: int = 24,
    with_notes_since_days: int = 7,
    max_papers: int = 20,
    max_edges_per_paper: int = 10,
    max_field_chars: int = 500,
) -> RecentActivityOut:
    """Recent activity bundle for a graph.

    "Recent" = created in the last `since_hours`. "Notes-touched" = updated
    in the last `with_notes_since_days` days AND has non-null `notes`. Papers
    in both lists appear once per list but the underlying paper is fetched once.

    Edges are loaded in a SINGLE SQL query, then grouped in Python — no N+1.
    """
    logger.info(
        "morning_brief.build_brief_bundle",
        extra={
            "graph_id": graph_id,
            "since_hours": since_hours,
            "with_notes_since_days": with_notes_since_days,
        },
    )

    graph = db.get(Graph, graph_id)
    if graph is None:
        # Defense-in-depth: callers (REST + MCP) auth-check before this
        # runs, so reaching here on a public path is a transient race
        # only. Don't echo `graph_id` back — that would re-open an
        # enumeration oracle if a future caller forgot to auth-check.
        raise ValueError("Graph not found")

    total_papers = (
        db.query(Paper).filter(Paper.graph_id == graph_id).count()
    )
    total_edges = (
        db.query(Edge).filter(Edge.graph_id == graph_id).count()
    )

    if total_papers == 0:
        return RecentActivityOut(
            graph_id=graph_id,
            since_hours=since_hours,
            notes_since_days=with_notes_since_days,
            recent_papers=[],
            notes_papers=[],
            total_papers_in_graph=0,
            total_edges_in_graph=0,
            missing_data=True,
            reason="empty_graph",
        )

    now = _now_utc()
    recent_cutoff = now - timedelta(hours=since_hours)
    notes_cutoff = now - timedelta(days=with_notes_since_days)

    recent_q = (
        db.query(Paper)
        .filter(Paper.graph_id == graph_id, Paper.created_at >= recent_cutoff)
        .order_by(Paper.created_at.desc())
        .limit(max_papers)
        .all()
    )

    notes_q = (
        db.query(Paper)
        .filter(
            Paper.graph_id == graph_id,
            Paper.notes.isnot(None),
            Paper.updated_at >= notes_cutoff,
        )
        .order_by(Paper.updated_at.desc())
        .limit(max_papers)
        .all()
    )

    if not recent_q and not notes_q:
        return RecentActivityOut(
            graph_id=graph_id,
            since_hours=since_hours,
            notes_since_days=with_notes_since_days,
            recent_papers=[],
            notes_papers=[],
            total_papers_in_graph=total_papers,
            total_edges_in_graph=total_edges,
            missing_data=True,
            reason="no_activity_in_window",
        )

    # Dedup: keep two ordered lists but fetch each underlying paper exactly once.
    seen: dict[str, Paper] = {}
    recent_ids: list[str] = []
    notes_ids: list[str] = []
    for p in recent_q:
        seen[p.id] = p
        recent_ids.append(p.id)
    for p in notes_q:
        seen[p.id] = p
        if p.id not in recent_ids:  # paper that's BOTH new and notes-touched only counts once
            notes_ids.append(p.id)

    paper_ids = list(seen.keys())

    # SINGLE query for all edges touching any of these papers.
    edges_per_paper: dict[str, list[Edge]] = defaultdict(list)
    if paper_ids:
        edges = (
            db.query(Edge)
            .filter(
                Edge.graph_id == graph_id,
                or_(Edge.source_id.in_(paper_ids), Edge.target_id.in_(paper_ids)),
            )
            .all()
        )
        for e in edges:
            if e.source_id in seen:
                edges_per_paper[e.source_id].append(e)
            if e.target_id in seen and e.target_id != e.source_id:
                edges_per_paper[e.target_id].append(e)

    def _build(pid: str) -> BriefPaper:
        return _to_brief_paper(
            seen[pid], edges_per_paper.get(pid, []), max_field_chars, max_edges_per_paper
        )

    return RecentActivityOut(
        graph_id=graph_id,
        since_hours=since_hours,
        notes_since_days=with_notes_since_days,
        recent_papers=[_build(pid) for pid in recent_ids],
        notes_papers=[_build(pid) for pid in notes_ids],
        total_papers_in_graph=total_papers,
        total_edges_in_graph=total_edges,
        missing_data=False,
        reason=None,
    )


def _aggregate_hypotheses(
    db: Session, graph_id: str
) -> list[AggregatedHypothesis]:
    """Group `paper.connects_to_hypotheses` rows across the graph.

    Returns FE-shaped `AggregatedHypothesis` rows: `canonical` is the merge key,
    `label` is the first paper-author surface form (kept for display),
    `counts` is the per-relation tally, `paper_ids` lists every paper touching
    the hypothesis (any relation).

    Canonicalization is exact-after-normalization (NFKC + casefold + zero-width
    strip + whitespace collapse) — fuzzy match is Wedge B's job.
    """
    papers = (
        db.query(Paper)
        .filter(
            Paper.graph_id == graph_id,
            Paper.connects_to_hypotheses.isnot(None),
        )
        .all()
    )

    by_key: dict[str, AggregatedHypothesis] = {}
    for paper in papers:
        if not paper.connects_to_hypotheses:
            continue
        for entry in paper.connects_to_hypotheses:
            try:
                hyp = HypothesisConnection.model_validate(entry)
            except ValidationError as exc:
                logger.warning(
                    "morning_brief.dropped_malformed_hypothesis paper_id=%s reason=%s",
                    paper.id,
                    exc.errors()[0].get("msg", "validation_error"),
                )
                continue
            key = _canonicalize_hypothesis(hyp.hypothesis)
            if not key:
                continue
            agg = by_key.get(key)
            if agg is None:
                agg = AggregatedHypothesis(
                    canonical=key,
                    label=hyp.hypothesis.strip(),
                    counts=HypothesisCounts(),
                    paper_ids=[],
                )
                by_key[key] = agg
            # Increment the relation counter on the inner counts model.
            current = getattr(agg.counts, hyp.relation)
            setattr(agg.counts, hyp.relation, current + 1)
            if paper.id not in agg.paper_ids:
                agg.paper_ids.append(paper.id)
    return sorted(
        by_key.values(),
        key=lambda h: (
            -(
                h.counts.supports
                + h.counts.refutes
                + h.counts.introduces
                + h.counts.extends
                + h.counts.tests
            ),
            h.canonical,
        ),
    )


def _build_activity_feed(
    db: Session, graph_id: str, since_hours: int
) -> list[ActivityEvent]:
    """Build the FE-shaped 24h activity feed.

    Each event carries `kind`, `at`, `actor_id`, `actor_name`, plus
    kind-specific fields (paper_id+title, edge_id+kind+endpoints, comment
    body, etc.). Discriminated by `kind` on the wire — matches FE
    `ActivityEvent` exactly.

    Performance: paper title / edge endpoint titles / actor display names
    are fetched in batched queries (no N+1).
    """
    cutoff = _now_utc() - timedelta(hours=since_hours)
    events: list[ActivityEvent] = []

    # ----- papers (created or updated within window) -----
    # Pre-truncate to 50: the final feed is capped at 50 events anyway, so
    # there's no point pulling every recent paper across a busy day.
    papers = (
        db.query(Paper)
        .filter(Paper.graph_id == graph_id, Paper.updated_at >= cutoff)
        .order_by(Paper.updated_at.desc())
        .limit(50)
        .all()
    )
    for p in papers:
        created = _aware(p.created_at) or _now_utc()
        updated = _aware(p.updated_at) or _now_utc()
        # TODO: track actor on paper/edge models for proper attribution.
        # Until Paper grows a `last_edited_by_id` column we surface "Unknown"
        # rather than mis-attribute.
        if created >= cutoff:
            events.append(
                PaperCreatedActivity(
                    at=created,
                    actor_id="",
                    actor_name="Unknown",
                    paper_id=p.id,
                    paper_title=p.title,
                )
            )
        elif updated >= cutoff:
            events.append(
                PaperUpdatedActivity(
                    at=updated,
                    actor_id="",
                    actor_name="Unknown",
                    paper_id=p.id,
                    paper_title=p.title,
                    fields=[],
                )
            )

    # ----- edges (created within window) -----
    edges = (
        db.query(Edge)
        .filter(Edge.graph_id == graph_id, Edge.created_at >= cutoff)
        .order_by(Edge.created_at.desc())
        .limit(50)
        .all()
    )
    if edges:
        # Batch-fetch endpoint titles in ONE query.
        endpoint_ids: set[str] = set()
        for e in edges:
            endpoint_ids.add(e.source_id)
            endpoint_ids.add(e.target_id)
        title_rows = (
            db.query(Paper.id, Paper.title)
            .filter(Paper.id.in_(list(endpoint_ids)))
            .all()
        )
        titles_by_id: dict[str, str] = {pid: t for pid, t in title_rows}
        for e in edges:
            ts = _aware(e.created_at) or _now_utc()
            # TODO: track actor on paper/edge models for proper attribution.
            events.append(
                EdgeCreatedActivity(
                    at=ts,
                    actor_id="",
                    actor_name="Unknown",
                    edge_id=e.id,
                    edge_kind=e.kind if e.kind in (
                        "cites", "related", "contradicts", "extends", "custom"
                    ) else "custom",
                    source_id=e.source_id,
                    source_title=titles_by_id.get(e.source_id, ""),
                    target_id=e.target_id,
                    target_title=titles_by_id.get(e.target_id, ""),
                )
            )

    # ----- comments (created within window) -----
    # Comments DO carry an author_id on the model — we can attribute properly.
    # `joinedload(Comment.author)` populates the relationship in the same SELECT
    # so accessing `c.author.display_name` in the loop below does NOT trigger a
    # per-row lazy SELECT against `users` (avoids an N+1 query pattern).
    comment_rows = (
        db.query(Comment)
        .options(joinedload(Comment.author))
        .filter(
            Comment.created_at >= cutoff,
            # Restrict to comments targeting papers/edges in THIS graph.
            or_(
                Comment.paper_id.in_(
                    db.query(Paper.id).filter(Paper.graph_id == graph_id)
                ),
                Comment.edge_id.in_(
                    db.query(Edge.id).filter(Edge.graph_id == graph_id)
                ),
            ),
        )
        .order_by(Comment.created_at.desc())
        .limit(50)
        .all()
    )
    if comment_rows:
        comment_paper_ids = [c.paper_id for c in comment_rows if c.paper_id]
        paper_title_rows = (
            db.query(Paper.id, Paper.title)
            .filter(Paper.id.in_(comment_paper_ids))
            .all()
            if comment_paper_ids
            else []
        )
        comment_titles_by_id: dict[str, str] = {
            pid: t for pid, t in paper_title_rows
        }
        for c in comment_rows:
            ts = _aware(c.created_at) or _now_utc()
            actor_name = (
                c.author.display_name if c.author is not None else "Unknown"
            )
            events.append(
                CommentCreatedActivity(
                    at=ts,
                    actor_id=c.author_id or "",
                    actor_name=actor_name,
                    comment_id=c.id,
                    paper_id=c.paper_id,
                    paper_title=(
                        comment_titles_by_id.get(c.paper_id)
                        if c.paper_id
                        else None
                    ),
                    edge_id=c.edge_id,
                    body=c.body,
                )
            )

    events.sort(key=lambda ev: ev.at, reverse=True)
    return events[:50]


def _build_contested_pairs(
    db: Session, graph_id: str
) -> list[ContestedPair]:
    """Surface every `contradicts` edge as a ContestedPair (with both titles).

    Two SQL queries total: one for edges, one batched for endpoint titles.
    """
    rows = (
        db.query(Edge)
        .filter(Edge.graph_id == graph_id, Edge.kind == "contradicts")
        .all()
    )
    if not rows:
        return []
    paper_ids: set[str] = set()
    for e in rows:
        paper_ids.add(e.source_id)
        paper_ids.add(e.target_id)
    # Project just (id, title) — full Paper rows are heavy (JSON columns,
    # text fields) and we only need the title here.
    titles_by_id: dict[str, str] = dict(
        db.query(Paper.id, Paper.title)
        .filter(Paper.id.in_(list(paper_ids)))
        .all()
    )
    out: list[ContestedPair] = []
    for e in rows:
        src_title = titles_by_id.get(e.source_id)
        dst_title = titles_by_id.get(e.target_id)
        if src_title is None or dst_title is None:
            continue
        # `kind` is "contradicts" by the filter above; pass it through so the
        # FE can render the edge label without a second roundtrip.
        out.append(
            ContestedPair(
                edge_id=e.id,
                edge_kind="contradicts",
                source_id=e.source_id,
                source_title=src_title,
                target_id=e.target_id,
                target_title=dst_title,
            )
        )
    return out


def _extract_latest_digest(
    scratchpad: str | None,
) -> tuple[str | None, datetime | None]:
    """Find the latest `## Digest YYYY-MM-DD [HH:MM]` block in the scratchpad.

    Returns the block body (everything from the heading to the next h1/h2/h3
    heading or EOF) plus the parsed timestamp. If no digest heading exists,
    returns (None, None).

    Robustness:
    - L5: triple-backtick fenced code blocks are stripped before scanning,
      so a literal `## Digest 2099-01-01` inside a code fence isn't matched.
    - L6: the block terminates on `\\n#`, `\\n##`, or `\\n###` — a level-1
      heading after a digest closes the block just like a sibling h2.
    """
    if not scratchpad:
        return None, None

    # L5 — strip fenced code blocks before regex scanning. We then operate
    # on `clean` end-to-end so character offsets stay consistent.
    clean = _FENCE_RE.sub("", scratchpad)

    matches = list(_DIGEST_HEADING_RE.finditer(clean))
    if not matches:
        return None, None

    parsed: list[tuple[datetime, re.Match[str]]] = []
    for m in matches:
        date_str = m.group("date")
        time_str = m.group("time")
        try:
            if time_str:
                ts = datetime.strptime(
                    f"{date_str} {time_str}", "%Y-%m-%d %H:%M"
                ).replace(tzinfo=timezone.utc)
            else:
                ts = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        parsed.append((ts, m))

    if not parsed:
        return None, None

    # Sort by (parsed-date, byte-offset). Tiebreaker ensures the LAST
    # `## Digest YYYY-MM-DD` heading on a same-date day wins — users append
    # digests, so the latest position-in-file is the freshest entry.
    parsed.sort(key=lambda pair: (pair[0], pair[1].start()), reverse=True)
    ts, m = parsed[0]
    start = m.start()
    # L6 — terminate on any 1-3 hash heading. A `# Other` after the digest
    # ends the block exactly like a sibling `## ...` would.
    next_heading = re.search(r"\n#{1,3}\s+", clean[m.end() :])
    end = m.end() + next_heading.start() if next_heading else len(clean)
    block = clean[start:end].strip()
    return block, ts


# `[P-XX]` / `[<id>]` citation regex — used to populate `digest.cited_paper_ids`.
_CITATION_RE = re.compile(r"\[([A-Za-z0-9][A-Za-z0-9_\-]*)\]")


def _extract_cited_paper_ids(digest_body: str) -> list[str]:
    """Extract paper-ID-shaped tokens from a digest body.

    Returns a deduplicated, order-preserving list. The FE then validates
    these against the graph's actual paper IDs to flag possible
    hallucinations — we don't filter here.
    """
    seen: dict[str, None] = {}
    for m in _CITATION_RE.finditer(digest_body):
        seen[m.group(1)] = None
    return list(seen.keys())


def build_today_bundle(
    db: Session, graph_id: str
) -> TodayBundleOut:
    """FE-shaped Today bundle.

    Wire shape mirrors `frontend/src/lib/types.ts:TodayBundleOut`:
    `{graph_id, graph_title, generated_at, digest, hypotheses, activity,
    contested, gaps, reason}`. See schemas.py for field-level details.
    """
    logger.info("morning_brief.build_today_bundle", extra={"graph_id": graph_id})

    graph = db.get(Graph, graph_id)
    if graph is None:
        # Defense-in-depth: callers (REST + MCP) auth-check before this
        # runs, so reaching here on a public path is a transient race
        # only. Don't echo `graph_id` back — that would re-open an
        # enumeration oracle if a future caller forgot to auth-check.
        raise ValueError("Graph not found")

    brief = build_brief_bundle(db, graph_id)
    hypotheses = _aggregate_hypotheses(db, graph_id)
    events = _build_activity_feed(db, graph_id, since_hours=24)
    contested = _build_contested_pairs(db, graph_id)
    latest_digest_body, latest_digest_at = _extract_latest_digest(graph.scratchpad)

    # ----- digest -----
    digest: DigestSummary | None = None
    if latest_digest_body is not None and latest_digest_at is not None:
        digest = DigestSummary(
            content=latest_digest_body,
            generated_at=latest_digest_at,
            cited_paper_ids=_extract_cited_paper_ids(latest_digest_body),
            warning=None,
        )

    # ----- gaps -----
    # Papers without methodology_summary AND hypotheses with no refutes /
    # no supports. Each gap row is FE-shape: {kind, label, paper_ids?, hypothesis?}.
    # Count + cap separately: the label shows the true total count, but the
    # `paper_ids` payload is bounded so a graph with 10k method-less papers
    # doesn't ship a 10k-element array to the FE on every Today fetch.
    _MISSING_METHOD_PAPER_CAP = 50
    missing_method_count = (
        db.query(Paper.id)
        .filter(Paper.graph_id == graph_id, Paper.methodology_summary.is_(None))
        .count()
    )
    missing_method_ids: list[str] = []
    if missing_method_count:
        missing_method_ids = [
            pid
            for (pid,) in db.query(Paper.id)
            .filter(
                Paper.graph_id == graph_id,
                Paper.methodology_summary.is_(None),
            )
            .limit(_MISSING_METHOD_PAPER_CAP)
            .all()
        ]
    gaps: list[GapItem] = []
    if missing_method_count:
        gaps.append(
            GapItem(
                kind="paper_missing_methodology",
                label=(
                    f"{missing_method_count} paper"
                    f"{'s' if missing_method_count != 1 else ''} without methodology"
                ),
                paper_ids=missing_method_ids,
                hypothesis=None,
            )
        )
    for h in hypotheses:
        if h.counts.refutes == 0:
            gaps.append(
                GapItem(
                    kind="hypothesis_no_refutations",
                    label=f"No refutations for: {h.label}",
                    paper_ids=list(h.paper_ids),
                    hypothesis=h.label,
                )
            )
        if h.counts.supports == 0:
            gaps.append(
                GapItem(
                    kind="hypothesis_no_supports",
                    label=f"No supporting papers for: {h.label}",
                    paper_ids=list(h.paper_ids),
                    hypothesis=h.label,
                )
            )

    # ----- top-level reason -----
    reason: str | None = None
    if brief.total_papers_in_graph == 0:
        reason = "empty_graph"
    elif brief.missing_data and not hypotheses and not contested:
        reason = brief.reason

    activity_out = TodayActivityOut(
        events=events,
        window_hours=24,
        reason=brief.reason if (not events and brief.missing_data) else None,
    )

    return TodayBundleOut(
        graph_id=graph_id,
        graph_title=graph.title,
        generated_at=_now_utc(),
        digest=digest,
        hypotheses=hypotheses,
        activity=activity_out,
        contested=contested,
        gaps=gaps,
        reason=reason,
    )
