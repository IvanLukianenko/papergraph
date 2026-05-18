from datetime import datetime
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, EmailStr, Field

EdgeKind = Literal["cites", "related", "contradicts", "extends", "custom"]
GraphRole = Literal["owner", "editor", "viewer"]
UserKind = Literal["human", "agent"]
RelationKind = Literal["introduces", "extends", "refutes", "tests", "supports"]

# Maximum scratchpad payload (bytes ≈ chars for ASCII; the field max_length is
# a chars cap which is the conservative interpretation). Exposed as a module-
# level constant so REST + MCP enforce the same limit. See L8.
SCRATCHPAD_MAX_BYTES = 100_000


class HypothesisConnection(BaseModel):
    """A paper's stated relationship to a hypothesis.

    Hypothesis text is freeform in Wedge A. Wedge B will fuzzy-match these
    strings to first-class hypothesis-node IDs.
    """

    hypothesis: str = Field(min_length=1, max_length=200)
    relation: RelationKind


class _ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ----- auth -----
class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=120)


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class UserOut(_ORM):
    id: str
    # Plain str rather than EmailStr — agent users carry synthetic emails
    # that aren't strictly addressable.
    email: str
    display_name: str
    kind: UserKind = "human"
    description: str | None = None
    created_at: datetime


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ----- graph -----
class GraphCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = None


class GraphUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None


class GraphOut(_ORM):
    id: str
    title: str
    description: str | None
    owner_id: str
    scratchpad: str | None = None
    created_at: datetime
    updated_at: datetime


class GraphSummary(GraphOut):
    """A graph the caller is a member of, plus their role and member count."""

    role: GraphRole
    member_count: int


class GraphMembershipOut(BaseModel):
    user_id: str
    email: str
    display_name: str
    role: GraphRole
    kind: UserKind = "human"
    description: str | None = None
    invited_by_id: str | None
    created_at: datetime


class GraphMembershipCreate(BaseModel):
    # Plain str so synthetic agent emails pass validation. We look up the
    # account in the DB anyway; mismatches return 404.
    email: str = Field(min_length=3, max_length=255)
    role: GraphRole = "viewer"


class GraphMembershipUpdate(BaseModel):
    role: GraphRole


# ----- paper -----
class PaperBase(BaseModel):
    title: str
    authors: list[str] | None = None
    year: int | None = None
    venue: str | None = None
    abstract: str | None = None
    url: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    semantic_scholar_id: str | None = None
    tags: list[str] | None = None
    notes: str | None = None
    methodology_summary: str | None = None
    result_quotes: list[str] | None = None
    connects_to_hypotheses: list[HypothesisConnection] | None = None
    x: float = 0.0
    y: float = 0.0
    color: str | None = None


class PaperCreate(PaperBase):
    pass


class PaperUpdate(BaseModel):
    title: str | None = None
    authors: list[str] | None = None
    year: int | None = None
    venue: str | None = None
    abstract: str | None = None
    url: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    semantic_scholar_id: str | None = None
    tags: list[str] | None = None
    notes: str | None = None
    methodology_summary: str | None = None
    result_quotes: list[str] | None = None
    connects_to_hypotheses: list[HypothesisConnection] | None = None
    x: float | None = None
    y: float | None = None
    color: str | None = None


class PaperOut(_ORM, PaperBase):
    id: str
    graph_id: str
    created_at: datetime
    updated_at: datetime


# ----- edge -----
class EdgeCreate(BaseModel):
    source_id: str
    target_id: str
    kind: EdgeKind = "related"
    label: str | None = None
    notes: str | None = None


class EdgeUpdate(BaseModel):
    kind: EdgeKind | None = None
    label: str | None = None
    notes: str | None = None


class EdgeOut(_ORM):
    id: str
    graph_id: str
    source_id: str
    target_id: str
    kind: str
    label: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


# ----- comment -----
class CommentCreate(BaseModel):
    body: str = Field(min_length=1)
    paper_id: str | None = None
    edge_id: str | None = None


class CommentOut(_ORM):
    id: str
    author_id: str
    author_name: str
    paper_id: str | None
    edge_id: str | None
    body: str
    created_at: datetime


# ----- bundle (full graph) -----
class GraphBundle(BaseModel):
    graph: GraphOut
    papers: list[PaperOut]
    edges: list[EdgeOut]
    comments: list[CommentOut]


# ----- metadata fetch -----
class FetchRequest(BaseModel):
    query: str = Field(min_length=1, description="DOI, arXiv id, arXiv URL, DOI URL, or free text title")


class FetchResult(BaseModel):
    title: str
    authors: list[str] = []
    year: int | None = None
    venue: str | None = None
    abstract: str | None = None
    url: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    semantic_scholar_id: str | None = None
    source: str


# ----- share -----
class ShareLinkCreate(BaseModel):
    can_comment: bool = False


class ShareLinkOut(_ORM):
    id: str
    graph_id: str
    slug: str
    can_comment: bool
    created_at: datetime


# ----- references / bulk import -----
class ReferenceCandidate(BaseModel):
    title: str
    authors: list[str] = []
    year: int | None = None
    venue: str | None = None
    abstract: str | None = None
    url: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    semantic_scholar_id: str | None = None


class DiscoveredReference(ReferenceCandidate):
    existing_paper_id: str | None = None


class DiscoveredReferences(BaseModel):
    source_paper_id: str
    references: list[DiscoveredReference]


class ImportReferencesRequest(BaseModel):
    candidates: list[ReferenceCandidate]


class ImportReferencesResponse(BaseModel):
    created_papers: list[PaperOut]
    created_edges: list[EdgeOut]
    skipped_papers: int = 0
    skipped_edges: int = 0


class BibtexImportRequest(BaseModel):
    bibtex: str = Field(min_length=1)
    enrich: bool = False
    origin_x: float = 0.0
    origin_y: float = 0.0


class BibtexImportResponse(BaseModel):
    created_papers: list[PaperOut]
    parsed_count: int
    skipped_duplicates: int = 0


class AutoLinkResponse(BaseModel):
    """Result of auto-discovering cites edges for a freshly-added paper."""

    created_edges: list[EdgeOut]
    refs_scanned: int = 0
    citations_scanned: int = 0
    siblings: int = 0
    has_lookup_id: bool = True


# ----- API tokens -----
class ApiTokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ApiTokenOut(_ORM):
    id: str
    name: str
    token_prefix: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiTokenWithSecret(ApiTokenOut):
    """Returned ONCE at creation time. The plaintext token is never stored."""

    token: str


# ----- agents -----
class AgentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    role: GraphRole = "editor"


class AgentCreated(BaseModel):
    """Returned at agent creation. The plaintext token is shown once."""

    user: UserOut
    membership: GraphMembershipOut
    token: str
    token_id: str


class AgentTokenRotated(BaseModel):
    token: str
    token_id: str


# ----- scratchpad -----
class ScratchpadOut(BaseModel):
    """Current scratchpad content + version stamp.

    `version` mirrors `updated_at.isoformat()` and is the value editors must
    pass back as `expected_version` for optimistic-lock writes.

    Lock contract (parsed-datetime equality): the `version` string is
    opaque to clients. Echo it back verbatim — the server parses with
    `datetime.fromisoformat()` and compares the parsed value to the
    row's `updated_at`. Reformats that preserve the instant (e.g.
    `Z` ↔ `+00:00`) are accepted; reformats that change the instant
    (truncated microseconds, timezone shift) trigger a 409. v2 of this
    protocol may switch to an opaque hash, so verbatim-echo clients
    stay forward-compatible.
    """

    content: str | None
    updated_at: datetime
    version: str = Field(
        ...,
        description=(
            "Opaque optimistic-lock token (currently `updated_at.isoformat()`). "
            "Echo back verbatim as `expected_version` on PATCH — the server "
            "does NOT canonicalize it. Reformatting (Z vs +00:00, microsecond "
            "truncation, timezone conversion) will produce a 409."
        ),
    )


class ScratchpadUpdate(BaseModel):
    # 100KB cap matches what we want to fit comfortably in a Markdown panel
    # without paginating. Loud failure (422) on overflow rather than silently
    # truncating. Cap shared with MCP via SCRATCHPAD_MAX_BYTES (L8).
    content: str = Field(max_length=SCRATCHPAD_MAX_BYTES)
    expected_version: str | None = Field(
        default=None,
        description=(
            "Verbatim `version` string from a prior GET/PATCH/scratchpad "
            "or `scratchpad.updated` event. The server parses with "
            "`datetime.fromisoformat()` and compares the parsed value "
            "against the row's `updated_at` — reformats that change the "
            "instant (truncated microseconds, timezone shift) return "
            "409. `Z` ↔ `+00:00` reformats parse to the same instant "
            "and are accepted, but echo verbatim for forward "
            "compatibility (v2 may switch to an opaque hash). Omit to "
            "opt out of optimistic locking."
        ),
    )


# ----- morning brief / today bundle -----
class BriefEdge(BaseModel):
    id: str
    source_id: str
    target_id: str
    kind: str
    label: str | None = None


class BriefPaper(BaseModel):
    """A paper as it appears in the morning-brief / today bundle.

    Long text fields (notes, methodology_summary, abstract) are truncated to
    `max_field_chars` with an ellipsis. Edges per paper are capped to the
    most-meaningful ones (cites/contradicts/extends/refutes preferred over
    related/custom).
    """

    id: str
    title: str
    authors: list[str] | None = None
    year: int | None = None
    notes: str | None = None
    methodology_summary: str | None = None
    abstract: str | None = None
    result_quotes: list[str] | None = None
    connects_to_hypotheses: list[HypothesisConnection] | None = None
    created_at: datetime
    updated_at: datetime
    edges: list[BriefEdge] = []


class RecentActivityOut(BaseModel):
    graph_id: str
    since_hours: int
    notes_since_days: int
    recent_papers: list[BriefPaper]
    notes_papers: list[BriefPaper]
    total_papers_in_graph: int
    total_edges_in_graph: int
    missing_data: bool = False
    reason: str | None = None


class HypothesisCounts(BaseModel):
    """Per-relation tallies for an aggregated hypothesis card."""

    introduces: int = 0
    extends: int = 0
    refutes: int = 0
    tests: int = 0
    supports: int = 0


class AggregatedHypothesis(BaseModel):
    """Aggregated hypothesis card across all papers in the graph.

    Wire shape mirrors the FE `AggregatedHypothesis` (the source of truth).
    `canonical` is the lower/strip/whitespace-normalized key; `label` is the
    first paper-author's surface form for display.
    """

    canonical: str
    label: str
    counts: HypothesisCounts = Field(default_factory=HypothesisCounts)
    paper_ids: list[str] = Field(default_factory=list)


# ----- Today activity feed (FE-facing discriminated union) -----
# Each event is `{kind, at, actor_id, actor_name, ...kind-specific fields}`.
# We model each kind as its own schema and discriminate on `kind` (Pydantic v2
# discriminated unions). The wire format matches `lib/types.ts:ActivityEvent`.


class _ActivityEventBase(BaseModel):
    at: datetime
    actor_id: str
    actor_name: str


class PaperCreatedActivity(_ActivityEventBase):
    kind: Literal["paper.created"] = "paper.created"
    paper_id: str
    paper_title: str


class PaperUpdatedActivity(_ActivityEventBase):
    kind: Literal["paper.updated"] = "paper.updated"
    paper_id: str
    paper_title: str
    fields: list[str] = Field(default_factory=list)


class EdgeCreatedActivity(_ActivityEventBase):
    kind: Literal["edge.created"] = "edge.created"
    edge_id: str
    edge_kind: EdgeKind
    source_id: str
    source_title: str
    target_id: str
    target_title: str


class CommentCreatedActivity(_ActivityEventBase):
    kind: Literal["comment.created"] = "comment.created"
    comment_id: str
    paper_id: str | None = None
    paper_title: str | None = None
    edge_id: str | None = None
    body: str


# Pydantic v2 discriminated union — wire shape exactly matches FE ActivityEvent.
# Discriminator on `kind` lets Pydantic pick the right variant on parse.
ActivityEvent = Annotated[
    Union[
        PaperCreatedActivity,
        PaperUpdatedActivity,
        EdgeCreatedActivity,
        CommentCreatedActivity,
    ],
    Field(discriminator="kind"),
]


class TodayActivityOut(BaseModel):
    """24h activity window for the Today surface.

    Mirrors FE `RecentActivityOut`. Distinct from BE `RecentActivityOut`
    (brief bundle) by design — that one carries the agent-oriented
    `recent_papers` / `notes_papers` payload.
    """

    events: list[ActivityEvent] = Field(default_factory=list)
    window_hours: int = 24
    reason: str | None = None


class ContestedPair(BaseModel):
    """A `contradicts` edge surfaced for triage on Today."""

    edge_id: str
    edge_kind: EdgeKind
    source_id: str
    source_title: str
    target_id: str
    target_title: str


GapItemKind = Literal[
    "paper_missing_methodology",
    "hypothesis_no_refutations",
    "hypothesis_no_supports",
]


class GapItem(BaseModel):
    """One row in the Today "Gaps" section.

    Wire shape matches FE `GapItem`. `paper_ids` and `hypothesis` are
    populated when relevant, so the UI can deep-link or filter.
    """

    kind: GapItemKind
    label: str
    paper_ids: list[str] | None = None
    hypothesis: str | None = None


class DigestSummary(BaseModel):
    """The latest agent digest extracted from the scratchpad.

    Wire shape matches FE `TodayBundleOut.digest`. `cited_paper_ids` lets the
    FE check the digest's citations against papers actually present in the
    graph and visibly mark hallucinations.
    """

    content: str
    generated_at: datetime
    cited_paper_ids: list[str] = Field(default_factory=list)
    warning: str | None = None


class TodayBundleOut(BaseModel):
    """Today-surface bundle for the FE.

    Wire shape is the source of truth for `frontend/src/lib/types.ts:TodayBundleOut`.
    """

    graph_id: str
    graph_title: str
    generated_at: datetime
    digest: DigestSummary | None = None
    hypotheses: list[AggregatedHypothesis] = Field(default_factory=list)
    activity: TodayActivityOut
    contested: list[ContestedPair] = Field(default_factory=list)
    gaps: list[GapItem] = Field(default_factory=list)
    reason: str | None = None


# ----- public share (anonymous read-only) -----
# IMPORTANT: these are deliberately stripped-down mirrors of GraphOut /
# PaperOut. Wedge A added internal-only fields (graph.scratchpad, paper.notes,
# paper.methodology_summary, paper.result_quotes, paper.connects_to_hypotheses)
# that contain candid team thinking and must NEVER ship to anonymous viewers
# of a share-link. Keep these schemas additive — do not include the redacted
# fields. See backend/app/routers/share.py:public_graph for the call site.


class PublicPaperOut(BaseModel):
    """Per-paper payload shown to anonymous public-share viewers.

    Mirrors PaperOut but excludes the internal annotation fields:
    notes, methodology_summary, result_quotes, connects_to_hypotheses.
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    graph_id: str
    title: str
    authors: list[str] | None = None
    year: int | None = None
    venue: str | None = None
    abstract: str | None = None
    url: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    semantic_scholar_id: str | None = None
    tags: list[str] | None = None
    x: float = 0.0
    y: float = 0.0
    color: str | None = None
    created_at: datetime
    updated_at: datetime


class PublicGraphOut(BaseModel):
    """Graph header shown to anonymous public-share viewers.

    Mirrors GraphOut but excludes `scratchpad` (the team agenda).
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    description: str | None
    owner_id: str
    created_at: datetime
    updated_at: datetime


class PublicGraphBundle(BaseModel):
    """Anonymous public bundle: stripped graph + papers, plus regular edges/comments.

    Edges and Comments don't carry Wedge-A internal fields, so they reuse the
    standard schemas.
    """

    graph: PublicGraphOut
    papers: list[PublicPaperOut]
    edges: list[EdgeOut]
    comments: list[CommentOut]
