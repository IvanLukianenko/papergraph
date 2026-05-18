export type EdgeKind = "cites" | "related" | "contradicts" | "extends" | "custom";
export type GraphRole = "owner" | "editor" | "viewer";
export type UserKind = "human" | "agent";

/** Hypothesis-relation enum used by `Paper.connects_to_hypotheses[i].relation`. */
export type RelationKind =
  | "introduces"
  | "extends"
  | "refutes"
  | "tests"
  | "supports";

export const RELATION_KINDS: RelationKind[] = [
  "introduces",
  "extends",
  "refutes",
  "tests",
  "supports",
];

export interface HypothesisConnection {
  hypothesis: string;
  relation: RelationKind;
}

export interface User {
  id: string;
  email: string;
  display_name: string;
  kind: UserKind;
  description: string | null;
  created_at: string;
}

export interface Token {
  access_token: string;
  token_type: string;
  user: User;
}

export interface Graph {
  id: string;
  title: string;
  description: string | null;
  owner_id: string;
  /** Markdown — the team's running agenda; agent-appended digests live here. */
  scratchpad: string | null;
  created_at: string;
  updated_at: string;
}

export interface GraphSummary extends Graph {
  role: GraphRole;
  member_count: number;
}

export interface GraphMembership {
  user_id: string;
  email: string;
  display_name: string;
  role: GraphRole;
  kind: UserKind;
  description: string | null;
  invited_by_id: string | null;
  created_at: string;
}

export interface AgentCreated {
  user: User;
  membership: GraphMembership;
  token: string;
  token_id: string;
}

export interface AgentTokenRotated {
  token: string;
  token_id: string;
}

export interface Paper {
  id: string;
  graph_id: string;
  title: string;
  authors: string[] | null;
  year: number | null;
  venue: string | null;
  abstract: string | null;
  url: string | null;
  doi: string | null;
  arxiv_id: string | null;
  semantic_scholar_id: string | null;
  tags: string[] | null;
  notes: string | null;
  /** Optional team-curated methodology summary the agent reads. */
  methodology_summary: string | null;
  /** Verbatim quotes from the paper's results, ordered by relevance. */
  result_quotes: string[] | null;
  /** Connections this paper has to the team's hypotheses. */
  connects_to_hypotheses: HypothesisConnection[] | null;
  x: number;
  y: number;
  color: string | null;
  created_at: string;
  updated_at: string;
}

export interface Edge {
  id: string;
  graph_id: string;
  source_id: string;
  target_id: string;
  kind: EdgeKind;
  label: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface Comment {
  id: string;
  author_id: string;
  author_name: string;
  paper_id: string | null;
  edge_id: string | null;
  body: string;
  created_at: string;
}

export interface GraphBundle {
  graph: Graph;
  papers: Paper[];
  edges: Edge[];
  comments: Comment[];
}

/**
 * Public-share variant of `Graph` — no `scratchpad` (the team's internal
 * agenda; never ships to anonymous viewers). Mirrors `PublicGraphOut` in
 * `backend/app/schemas.py`.
 */
export interface PublicGraph {
  id: string;
  title: string;
  description: string | null;
  owner_id: string;
  created_at: string;
  updated_at: string;
}

/**
 * Public-share variant of `Paper` — no `notes`, `methodology_summary`,
 * `result_quotes`, or `connects_to_hypotheses`. Those carry candid team
 * thinking and never ship to anonymous viewers. Mirrors `PublicPaperOut`
 * in `backend/app/schemas.py`.
 */
export interface PublicPaper {
  id: string;
  graph_id: string;
  title: string;
  authors: string[] | null;
  year: number | null;
  venue: string | null;
  abstract: string | null;
  url: string | null;
  doi: string | null;
  arxiv_id: string | null;
  semantic_scholar_id: string | null;
  tags: string[] | null;
  x: number;
  y: number;
  color: string | null;
  created_at: string;
  updated_at: string;
}

/**
 * Public-share bundle from `/api/public/graphs/{slug}`. Strips internal
 * fields. Edges and comments reuse the standard schemas (no internal
 * fields to strip).
 */
export interface PublicGraphBundle {
  graph: PublicGraph;
  papers: PublicPaper[];
  edges: Edge[];
  comments: Comment[];
}

export interface FetchResult {
  title: string;
  authors: string[];
  year: number | null;
  venue: string | null;
  abstract: string | null;
  url: string | null;
  doi: string | null;
  arxiv_id: string | null;
  semantic_scholar_id: string | null;
  source: string;
}

export interface ShareLink {
  id: string;
  graph_id: string;
  slug: string;
  can_comment: boolean;
  created_at: string;
}

export interface ReferenceCandidate {
  title: string;
  authors: string[];
  year: number | null;
  venue: string | null;
  abstract: string | null;
  url: string | null;
  doi: string | null;
  arxiv_id: string | null;
  semantic_scholar_id: string | null;
}

export interface DiscoveredReference extends ReferenceCandidate {
  existing_paper_id: string | null;
}

export interface DiscoveredReferences {
  source_paper_id: string;
  references: DiscoveredReference[];
}

export interface ImportReferencesResponse {
  created_papers: Paper[];
  created_edges: Edge[];
  skipped_papers: number;
  skipped_edges: number;
}

export interface BibtexImportResponse {
  created_papers: Paper[];
  parsed_count: number;
  skipped_duplicates: number;
}

export interface AutoLinkResponse {
  created_edges: Edge[];
  refs_scanned: number;
  citations_scanned: number;
  siblings: number;
  has_lookup_id: boolean;
}

export interface ApiToken {
  id: string;
  name: string;
  token_prefix: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface ApiTokenWithSecret extends ApiToken {
  /** Plaintext, shown ONCE at creation. Never retrievable again. */
  token: string;
}

export interface PresenceActor {
  id: string;
  display_name: string;
  kind: UserKind;
}

/** Scratchpad read/update payload. `version` is a server-controlled lock token. */
export interface ScratchpadOut {
  content: string | null;
  updated_at: string;
  version: string;
}

/** One row in the Today activity feed. Discriminated by `kind`. */
export type ActivityEvent =
  | {
      kind: "paper.created";
      at: string;
      actor_id: string;
      actor_name: string;
      paper_id: string;
      paper_title: string;
    }
  | {
      kind: "paper.updated";
      at: string;
      actor_id: string;
      actor_name: string;
      paper_id: string;
      paper_title: string;
      /** Names of the fields the actor touched (e.g. `["notes", "tags"]`). */
      fields: string[];
    }
  | {
      kind: "edge.created";
      at: string;
      actor_id: string;
      actor_name: string;
      edge_id: string;
      edge_kind: EdgeKind;
      source_id: string;
      source_title: string;
      target_id: string;
      target_title: string;
    }
  | {
      kind: "comment.created";
      at: string;
      actor_id: string;
      actor_name: string;
      comment_id: string;
      paper_id: string | null;
      paper_title: string | null;
      edge_id: string | null;
      body: string;
    };

export interface ContestedPair {
  edge_id: string;
  edge_kind: EdgeKind;
  source_id: string;
  source_title: string;
  target_id: string;
  target_title: string;
}

export type GapItemKind =
  | "paper_missing_methodology"
  | "hypothesis_no_refutations"
  | "hypothesis_no_supports";

export interface GapItem {
  kind: GapItemKind;
  /** Display-ready label, e.g. `"12 papers without methodology"`. */
  label: string;
  /** Optional set of paper IDs the gap touches, for one-click filtering. */
  paper_ids?: string[];
  /** Optional hypothesis text this gap concerns. */
  hypothesis?: string;
}

export interface AggregatedHypothesis {
  /** Canonicalised hypothesis text (lowercase + collapsed whitespace). */
  canonical: string;
  /** Display label — first paper-author's casing, or just the canonical. */
  label: string;
  /** Total per-relation counts across papers tagging this hypothesis. */
  counts: Record<RelationKind, number>;
  /** Paper IDs that connect to this hypothesis (any relation). */
  paper_ids: string[];
}

export interface RecentActivityOut {
  events: ActivityEvent[];
  window_hours: number;
  /** When backend has nothing to show, it sets a code (e.g. `no_activity_in_window`). */
  reason?: string | null;
}

export interface TodayBundleOut {
  /** Wall-clock timestamp the server generated this bundle. */
  generated_at: string;
  graph_id: string;
  graph_title: string;
  /** Most recent agent digest extracted from the scratchpad, if any. */
  digest: {
    content: string;
    /** Local time the digest was appended. */
    generated_at: string;
    /** Paper IDs the digest mentions, to validate citations. */
    cited_paper_ids: string[];
    /** Set when the skill's hallucination check second-pass also failed. */
    warning?: string | null;
  } | null;
  /** Aggregated hypothesis cards; backend has already deduped. */
  hypotheses: AggregatedHypothesis[];
  activity: RecentActivityOut;
  contested: ContestedPair[];
  gaps: GapItem[];
}

export type SyncEvent =
  | { type: "presence.joined"; graph_id: string; actor: PresenceActor }
  | { type: "presence.left"; graph_id: string; actor: PresenceActor }
  | { type: "graph.updated"; graph_id: string; actor_id: string; graph: Graph }
  | { type: "graph.deleted"; graph_id: string; actor_id: string }
  | { type: "paper.created"; graph_id: string; actor_id: string; paper: Paper }
  | { type: "paper.updated"; graph_id: string; actor_id: string; paper: Paper }
  | { type: "paper.deleted"; graph_id: string; actor_id: string; paper_id: string }
  | { type: "edge.created"; graph_id: string; actor_id: string; edge: Edge }
  | { type: "edge.updated"; graph_id: string; actor_id: string; edge: Edge }
  | { type: "edge.deleted"; graph_id: string; actor_id: string; edge_id: string }
  | { type: "comment.created"; graph_id: string; actor_id: string; comment: Comment }
  | { type: "comment.deleted"; graph_id: string; actor_id: string; comment_id: string }
  | {
      type: "bulk.imported";
      graph_id: string;
      actor_id: string;
      papers: Paper[];
      edges: Edge[];
    }
  | { type: "member.added"; graph_id: string; actor_id: string; member: GraphMembership }
  | { type: "member.role_changed"; graph_id: string; actor_id: string; member: GraphMembership }
  | { type: "member.removed"; graph_id: string; actor_id: string; user_id: string }
  | {
      type: "scratchpad.updated";
      graph_id: string;
      actor_id: string;
      content: string;
      version: string;
      updated_at: string;
    };
