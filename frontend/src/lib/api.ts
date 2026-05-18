import type {
  AgentCreated,
  AgentTokenRotated,
  ApiToken,
  ApiTokenWithSecret,
  AutoLinkResponse,
  BibtexImportResponse,
  Comment,
  DiscoveredReferences,
  EdgeKind,
  FetchResult,
  Graph,
  GraphBundle,
  GraphMembership,
  GraphRole,
  GraphSummary,
  ImportReferencesResponse,
  Paper,
  PublicGraphBundle,
  ReferenceCandidate,
  ScratchpadOut,
  ShareLink,
  TodayBundleOut,
  Token,
} from "./types";

/**
 * Thrown by `updateScratchpad` when the server returns 409 (version mismatch).
 * Carries the server's current `ScratchpadOut` so the UI can surface the conflict
 * without a second roundtrip.
 */
export class ScratchpadConflictError extends Error {
  current: ScratchpadOut;
  constructor(current: ScratchpadOut, message = "Scratchpad version conflict") {
    super(message);
    this.name = "ScratchpadConflictError";
    this.current = current;
  }
}

const TOKEN_KEY = "papergraph.token";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}
export function setToken(t: string | null) {
  if (t) localStorage.setItem(TOKEN_KEY, t);
  else localStorage.removeItem(TOKEN_KEY);
}

async function rawRequest(
  path: string,
  init: RequestInit = {},
  { auth = true }: { auth?: boolean } = {}
): Promise<{ data: unknown; status: number }> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...((init.headers as Record<string, string>) ?? {}),
  };
  const token = getToken();
  if (auth && token) headers["Authorization"] = `Bearer ${token}`;

  const res = await fetch(path, { ...init, headers });
  if (res.status === 204) return { data: undefined, status: 204 };
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail ?? res.statusText;
    throw new Error(formatErrorDetail(detail));
  }
  return { data, status: res.status };
}

// FastAPI returns 422 validation errors as an array of `{loc, msg, ...}` objects.
// Stringifying that array with JSON.stringify produced unreadable raw JSON in the
// UI — show users the human-readable `msg` field(s) instead.
function formatErrorDetail(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object" && "msg" in item) {
          const msg = (item as { msg: unknown }).msg;
          return typeof msg === "string" ? msg : null;
        }
        return null;
      })
      .filter((m): m is string => Boolean(m));
    if (messages.length) return messages.join("; ");
  }
  if (detail && typeof detail === "object" && "msg" in detail) {
    const msg = (detail as { msg: unknown }).msg;
    if (typeof msg === "string") return msg;
  }
  return JSON.stringify(detail);
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  opts: { auth?: boolean } = {}
): Promise<T> {
  const { data } = await rawRequest(path, init, opts);
  return data as T;
}

export const api = {
  register: (email: string, password: string, display_name: string) =>
    request<Token>("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password, display_name }),
    }, { auth: false }),

  login: (email: string, password: string) =>
    request<Token>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }, { auth: false }),

  me: () => request<Token["user"]>("/api/auth/me"),

  listGraphs: () => request<GraphSummary[]>("/api/graphs"),

  createGraph: (title: string, description?: string) =>
    request<Graph>("/api/graphs", {
      method: "POST",
      body: JSON.stringify({ title, description }),
    }),

  getGraph: (graphId: string) => request<GraphBundle>(`/api/graphs/${graphId}`),

  updateGraph: (graphId: string, patch: { title?: string; description?: string }) =>
    request<Graph>(`/api/graphs/${graphId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),

  deleteGraph: (graphId: string) =>
    request<void>(`/api/graphs/${graphId}`, { method: "DELETE" }),

  createPaper: async (
    graphId: string,
    paper: Partial<Paper>
  ): Promise<{ paper: Paper; deduped: boolean }> => {
    const { data, status } = await rawRequest(`/api/graphs/${graphId}/papers`, {
      method: "POST",
      body: JSON.stringify(paper),
    });
    return { paper: data as Paper, deduped: status === 200 };
  },

  updatePaper: (paperId: string, patch: Partial<Paper>) =>
    request<Paper>(`/api/papers/${paperId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),

  deletePaper: (paperId: string) =>
    request<void>(`/api/papers/${paperId}`, { method: "DELETE" }),

  autoLinkPaper: (paperId: string) =>
    request<AutoLinkResponse>(`/api/papers/${paperId}/auto-link`, { method: "POST" }),

  createEdge: (
    graphId: string,
    source_id: string,
    target_id: string,
    kind: EdgeKind,
    label?: string,
    notes?: string
  ) =>
    request(`/api/graphs/${graphId}/edges`, {
      method: "POST",
      body: JSON.stringify({ source_id, target_id, kind, label, notes }),
    }),

  updateEdge: (edgeId: string, patch: { kind?: EdgeKind; label?: string; notes?: string }) =>
    request(`/api/edges/${edgeId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),

  deleteEdge: (edgeId: string) =>
    request<void>(`/api/edges/${edgeId}`, { method: "DELETE" }),

  createComment: (body: string, target: { paper_id?: string; edge_id?: string }) =>
    request<Comment>("/api/comments", {
      method: "POST",
      body: JSON.stringify({ body, ...target }),
    }),

  deleteComment: (commentId: string) =>
    request<void>(`/api/comments/${commentId}`, { method: "DELETE" }),

  fetchPaper: (query: string) =>
    request<FetchResult>("/api/fetch", {
      method: "POST",
      body: JSON.stringify({ query }),
    }),

  listShares: (graphId: string) =>
    request<ShareLink[]>(`/api/graphs/${graphId}/shares`),

  createShare: (graphId: string, can_comment = false) =>
    request<ShareLink>(`/api/graphs/${graphId}/shares`, {
      method: "POST",
      body: JSON.stringify({ can_comment }),
    }),

  deleteShare: (shareId: string) =>
    request<void>(`/api/shares/${shareId}`, { method: "DELETE" }),

  publicGraph: (slug: string) =>
    request<PublicGraphBundle>(`/api/public/graphs/${slug}`, {}, { auth: false }),

  discoverReferences: (paperId: string) =>
    request<DiscoveredReferences>(`/api/papers/${paperId}/references/discover`, {
      method: "POST",
    }),

  importReferences: (paperId: string, candidates: ReferenceCandidate[]) =>
    request<ImportReferencesResponse>(`/api/papers/${paperId}/references/import`, {
      method: "POST",
      body: JSON.stringify({ candidates }),
    }),

  importBibtex: (
    graphId: string,
    bibtex: string,
    enrich: boolean,
    origin?: { x: number; y: number }
  ) =>
    request<BibtexImportResponse>(`/api/graphs/${graphId}/import/bibtex`, {
      method: "POST",
      body: JSON.stringify({
        bibtex,
        enrich,
        origin_x: origin?.x ?? 0,
        origin_y: origin?.y ?? 0,
      }),
    }),

  listMembers: (graphId: string) =>
    request<GraphMembership[]>(`/api/graphs/${graphId}/members`),

  addMember: (graphId: string, email: string, role: GraphRole) =>
    request<GraphMembership>(`/api/graphs/${graphId}/members`, {
      method: "POST",
      body: JSON.stringify({ email, role }),
    }),

  changeMemberRole: (graphId: string, userId: string, role: GraphRole) =>
    request<GraphMembership>(`/api/graphs/${graphId}/members/${userId}`, {
      method: "PATCH",
      body: JSON.stringify({ role }),
    }),

  removeMember: (graphId: string, userId: string) =>
    request<void>(`/api/graphs/${graphId}/members/${userId}`, {
      method: "DELETE",
    }),

  leaveGraph: (graphId: string) =>
    request<void>(`/api/graphs/${graphId}/members/me/leave`, {
      method: "DELETE",
    }),

  listApiTokens: () => request<ApiToken[]>("/api/auth/api-tokens"),

  createApiToken: (name: string) =>
    request<ApiTokenWithSecret>("/api/auth/api-tokens", {
      method: "POST",
      body: JSON.stringify({ name }),
    }),

  revokeApiToken: (tokenId: string) =>
    request<void>(`/api/auth/api-tokens/${tokenId}`, { method: "DELETE" }),

  createAgent: (
    graphId: string,
    name: string,
    role: GraphRole,
    description?: string
  ) =>
    request<AgentCreated>(`/api/graphs/${graphId}/agents`, {
      method: "POST",
      body: JSON.stringify({ name, role, description }),
    }),

  rotateAgentToken: (graphId: string, agentUserId: string) =>
    request<AgentTokenRotated>(
      `/api/graphs/${graphId}/agents/${agentUserId}/rotate-token`,
      { method: "POST" }
    ),

  removeAgent: (graphId: string, agentUserId: string) =>
    request<void>(`/api/graphs/${graphId}/agents/${agentUserId}`, {
      method: "DELETE",
    }),

  getScratchpad: (graphId: string) =>
    request<ScratchpadOut>(`/api/graphs/${graphId}/scratchpad`),

  /**
   * Patch the scratchpad. If `expectedVersion` is supplied and the server's
   * current version is different, the server returns 409 and this function
   * throws `ScratchpadConflictError` with the server's current state attached.
   */
  updateScratchpad: async (
    graphId: string,
    content: string,
    expectedVersion?: string
  ): Promise<ScratchpadOut> => {
    const body: { content: string; expected_version?: string } = { content };
    if (expectedVersion !== undefined) body.expected_version = expectedVersion;
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    const token = getToken();
    if (token) headers["Authorization"] = `Bearer ${token}`;
    const res = await fetch(`/api/graphs/${graphId}/scratchpad`, {
      method: "PATCH",
      headers,
      body: JSON.stringify(body),
    });
    const text = await res.text();
    const data = text ? JSON.parse(text) : null;
    // FastAPI wraps `HTTPException(detail={...})` as `{"detail": {...}}`, so
    // the conflict body is at `data.detail.current`, not `data.current` (C6).
    if (
      res.status === 409 &&
      data &&
      typeof data === "object" &&
      "detail" in data &&
      data.detail &&
      typeof data.detail === "object" &&
      "current" in (data.detail as Record<string, unknown>)
    ) {
      const detailObj = data.detail as { message?: unknown; current: ScratchpadOut };
      const message =
        typeof detailObj.message === "string" ? detailObj.message : undefined;
      throw new ScratchpadConflictError(detailObj.current, message);
    }
    if (!res.ok) {
      const detail = (data as { detail?: unknown } | null)?.detail ?? res.statusText;
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return data as ScratchpadOut;
  },

  getTodayBundle: (graphId: string) =>
    request<TodayBundleOut>(`/api/graphs/${graphId}/today`),
};
