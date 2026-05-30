import { useCallback, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useGraphSyncEvents } from "../lib/graphSyncContext";
import type {
  Comment,
  Edge,
  Graph,
  GraphBundle,
  GraphRole,
  Paper,
  SyncEvent,
} from "../lib/types";
import { GraphCanvas as GraphFlowCanvas } from "../components/GraphCanvas";
import { TimelineStrip } from "../components/TimelineStrip";
import { AddPaperPanel } from "../components/AddPaperPanel";
import { PaperInspector } from "../components/PaperInspector";
import { EdgeInspector } from "../components/EdgeInspector";
import { SharePanel } from "../components/SharePanel";
import { MembersPanel } from "../components/MembersPanel";
import { ScratchpadPanel } from "../components/ScratchpadPanel";

interface Props {
  graphId: string;
  /** Wrapper-resolved metadata; spares us a refetch and lets the wrapper own
   *  the title bar / tabs. We still fetch the bundle here for papers/edges. */
  graph: Graph;
  myRole: GraphRole;
}

/**
 * Canvas tab. Owns the React Flow surface, right-rail panels, and the
 * realtime bundle state. Mirrors the original `Graph.tsx` body — minus the
 * page chrome which now lives in `Graph.tsx` (the tab wrapper).
 */
export default function GraphCanvasPage({ graphId, graph, myRole }: Props) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const [bundle, setBundle] = useState<GraphBundle | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<{ kind: "paper" | "edge"; id: string } | null>(
    null
  );
  // Cross-component highlight driven by the TimelineStrip:
  // - `hoveredPaperId` is ephemeral and shared bidirectionally (timeline hover
  //   highlights a canvas node; canvas hover highlights a timeline dot).
  // - `brushedIds` is the multi-select set from a horizontal drag on the
  //   timeline; empty set means no brush is active.
  const [hoveredPaperId, setHoveredPaperId] = useState<string | null>(null);
  const [brushedIds, setBrushedIds] = useState<Set<string>>(() => new Set());
  const [scratchpadEvent, setScratchpadEvent] = useState<{
    actor_id: string;
    content: string;
    version: string;
    updated_at: string;
  } | null>(null);

  // Fetch bundle.
  const refresh = useCallback(async () => {
    try {
      const b = await api.getGraph(graphId);
      setBundle(b);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    }
  }, [graphId]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Honour `?paper=<id>` for digest/activity-feed links from Today.
  useEffect(() => {
    const paperParam = searchParams.get("paper");
    if (paperParam && bundle?.papers.some((p) => p.id === paperParam)) {
      setSelected({ kind: "paper", id: paperParam });
    }
  }, [searchParams, bundle]);

  const handleSyncEvent = useCallback(
    (e: SyncEvent) => {
      // Surface scratchpad events to the panel regardless of actor — the panel
      // self-filters echoes.
      if (e.type === "scratchpad.updated") {
        setScratchpadEvent({
          actor_id: e.actor_id,
          content: e.content,
          version: e.version,
          updated_at: e.updated_at,
        });
        return;
      }
      if (user && "actor_id" in e && e.actor_id === user.id) return;
      setBundle((prev) => {
        if (!prev) return prev;
        switch (e.type) {
          case "paper.created":
            if (prev.papers.some((p) => p.id === e.paper.id)) return prev;
            return { ...prev, papers: [...prev.papers, e.paper] };
          case "paper.updated":
            return {
              ...prev,
              papers: prev.papers.map((p) => (p.id === e.paper.id ? e.paper : p)),
            };
          case "paper.deleted":
            return {
              ...prev,
              papers: prev.papers.filter((p) => p.id !== e.paper_id),
              edges: prev.edges.filter(
                (ed) => ed.source_id !== e.paper_id && ed.target_id !== e.paper_id
              ),
            };
          case "edge.created":
            if (prev.edges.some((ed) => ed.id === e.edge.id)) return prev;
            return { ...prev, edges: [...prev.edges, e.edge] };
          case "edge.updated":
            return {
              ...prev,
              edges: prev.edges.map((ed) => (ed.id === e.edge.id ? e.edge : ed)),
            };
          case "edge.deleted":
            return { ...prev, edges: prev.edges.filter((ed) => ed.id !== e.edge_id) };
          case "comment.created":
            if (prev.comments.some((c) => c.id === e.comment.id)) return prev;
            return { ...prev, comments: [...prev.comments, e.comment] };
          case "comment.deleted":
            return {
              ...prev,
              comments: prev.comments.filter((c) => c.id !== e.comment_id),
            };
          case "bulk.imported": {
            const existingPaperIds = new Set(prev.papers.map((p) => p.id));
            const existingEdgeIds = new Set(prev.edges.map((ed) => ed.id));
            return {
              ...prev,
              papers: [
                ...prev.papers,
                ...e.papers.filter((p) => !existingPaperIds.has(p.id)),
              ],
              edges: [
                ...prev.edges,
                ...e.edges.filter((ed) => !existingEdgeIds.has(ed.id)),
              ],
            };
          }
          case "graph.updated":
            return { ...prev, graph: e.graph };
          default:
            return prev;
        }
      });
    },
    [user]
  );

  useGraphSyncEvents(handleSyncEvent);

  if (error)
    return (
      <div className="p-8 text-red-600">
        {error}
        <button onClick={() => navigate("/")} className="btn btn-secondary ml-3">
          Back
        </button>
      </div>
    );
  if (!bundle || !user) return <div className="p-8 text-slate-500">Loading…</div>;

  const { papers, edges, comments } = bundle;
  const canEdit = myRole === "owner" || myRole === "editor";

  const updatePapers = (fn: (prev: Paper[]) => Paper[]) =>
    setBundle((b) => (b ? { ...b, papers: fn(b.papers) } : b));
  const updateEdges = (fn: (prev: Edge[]) => Edge[]) =>
    setBundle((b) => (b ? { ...b, edges: fn(b.edges) } : b));
  const updateComments = (fn: (prev: Comment[]) => Comment[]) =>
    setBundle((b) => (b ? { ...b, comments: fn(b.comments) } : b));

  async function onNodeMoved(id: string, x: number, y: number) {
    if (!canEdit) return;
    const updated = await api.updatePaper(id, { x, y });
    updatePapers((ps) => ps.map((p) => (p.id === id ? updated : p)));
  }

  async function onConnect(source: string, target: string) {
    if (!canEdit) return;
    const exists = edges.find(
      (ed) => ed.source_id === source && ed.target_id === target
    );
    if (exists) return;
    const created = (await api.createEdge(graph.id, source, target, "related")) as Edge;
    updateEdges((es) => [...es, created]);
  }

  function clearPaperParam() {
    if (searchParams.get("paper")) {
      const next = new URLSearchParams(searchParams);
      next.delete("paper");
      setSearchParams(next, { replace: true });
    }
  }

  const selectedPaper =
    selected?.kind === "paper" ? papers.find((p) => p.id === selected.id) : undefined;
  const selectedEdge =
    selected?.kind === "edge" ? edges.find((ed) => ed.id === selected.id) : undefined;

  return (
    <div className="h-full flex">
      <div className="flex-1 min-w-0 relative flex flex-col">
        <TimelineStrip
          papers={papers}
          selectedId={selected?.kind === "paper" ? selected.id : null}
          hoveredId={hoveredPaperId}
          brushedIds={brushedIds}
          onHover={setHoveredPaperId}
          onSelect={(id) => {
            setSelected({ kind: "paper", id });
            clearPaperParam();
          }}
          onBrush={setBrushedIds}
        />
        <div className="flex-1 min-h-0 relative">
          <GraphFlowCanvas
            papers={papers}
            edges={edges}
            selectedId={selected?.id ?? null}
            onSelect={(kind, id) => {
              setSelected(kind && id ? { kind, id } : null);
              clearPaperParam();
            }}
            onNodeMoved={canEdit ? onNodeMoved : undefined}
            onConnect={canEdit ? onConnect : undefined}
            readOnly={!canEdit}
            hoveredId={hoveredPaperId}
            brushedIds={brushedIds}
            onNodeHover={setHoveredPaperId}
          />
        </div>
      </div>
      <aside className="w-80 shrink-0 border-l border-slate-200 bg-slate-50 overflow-y-auto p-3 space-y-3">
        <ScratchpadPanel
          graphId={graph.id}
          currentUserId={user.id}
          readOnly={!canEdit}
          externalEvent={scratchpadEvent}
        />
        <MembersPanel
          graphId={graph.id}
          ownerId={graph.owner_id}
          myRole={myRole}
          myUserId={user.id}
          onLeft={() => navigate("/")}
        />
        {myRole === "owner" && <SharePanel graphId={graph.id} />}
        {canEdit && (
          <AddPaperPanel
            graphId={graph.id}
            defaultPosition={{ x: 60 + Math.random() * 200, y: 60 + Math.random() * 200 }}
            onCreated={(p, autoEdges) => {
              updatePapers((ps) =>
                ps.some((x) => x.id === p.id) ? ps : [...ps, p]
              );
              if (autoEdges.length > 0) {
                updateEdges((es) => {
                  const have = new Set(es.map((ed) => ed.id));
                  return [...es, ...autoEdges.filter((ed) => !have.has(ed.id))];
                });
              }
            }}
            onBibtexImported={(result) => {
              if (result.created_papers.length > 0) {
                updatePapers((ps) => [...ps, ...result.created_papers]);
              }
            }}
          />
        )}
        {selectedPaper && (
          <PaperInspector
            paper={selectedPaper}
            comments={comments}
            currentUserId={user.id}
            readOnly={!canEdit}
            onUpdated={(p) =>
              updatePapers((ps) => ps.map((x) => (x.id === p.id ? p : x)))
            }
            onDeleted={() => {
              updatePapers((ps) => ps.filter((x) => x.id !== selectedPaper.id));
              updateEdges((es) =>
                es.filter(
                  (ed) =>
                    ed.source_id !== selectedPaper.id && ed.target_id !== selectedPaper.id
                )
              );
              setSelected(null);
            }}
            onCommentAdded={(c) => updateComments((cs) => [...cs, c])}
            onCommentDeleted={(id) => updateComments((cs) => cs.filter((c) => c.id !== id))}
            onReferencesImported={(result) => {
              if (result.created_papers.length > 0) {
                updatePapers((ps) => [...ps, ...result.created_papers]);
              }
              if (result.created_edges.length > 0) {
                updateEdges((es) => [...es, ...result.created_edges]);
              }
            }}
          />
        )}
        {selectedEdge && (
          <EdgeInspector
            edge={selectedEdge}
            papers={papers}
            comments={comments}
            currentUserId={user.id}
            readOnly={!canEdit}
            onUpdated={(ed) =>
              updateEdges((es) => es.map((x) => (x.id === ed.id ? ed : x)))
            }
            onDeleted={() => {
              updateEdges((es) => es.filter((x) => x.id !== selectedEdge.id));
              setSelected(null);
            }}
            onCommentAdded={(c) => updateComments((cs) => [...cs, c])}
            onCommentDeleted={(id) => updateComments((cs) => cs.filter((c) => c.id !== id))}
          />
        )}
        {!selectedPaper && !selectedEdge && (
          <div className="card p-3 text-xs text-slate-500">
            {canEdit
              ? "Click a paper or connection to edit it. Drag from the bottom of one paper to the top of another to connect them."
              : "You're a viewer — click any node or edge to read its notes and add comments."}
          </div>
        )}
      </aside>
    </div>
  );
}
