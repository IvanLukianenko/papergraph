import { useCallback, useEffect, useState } from "react";
import {
  Navigate,
  NavLink,
  Route,
  Routes,
  useNavigate,
  useParams,
} from "react-router-dom";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { GraphSyncProvider, useGraphSyncStatus } from "../lib/graphSyncContext";
import type { Graph, GraphRole } from "../lib/types";
import { PresenceIndicator } from "../components/PresenceIndicator";
import GraphTodayPage from "./GraphToday";
import GraphCanvasPage from "./GraphCanvas";

/**
 * Page wrapper for `/graphs/:graphId/*`. Owns:
 * - Graph metadata fetch (title, description, role)
 * - Top page chrome: title pill, [Today | Canvas] tabs, presence indicator
 * - Single WebSocket connection (via `GraphSyncProvider`) shared by both tabs
 *
 * `/graphs/:graphId` redirects to `/graphs/:graphId/today`.
 */
export default function GraphPage() {
  const { graphId } = useParams<{ graphId: string }>();
  const { user } = useAuth();
  const navigate = useNavigate();

  const [graph, setGraph] = useState<Graph | null>(null);
  const [myRole, setMyRole] = useState<GraphRole | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    if (!graphId) return;
    try {
      const [bundle, all] = await Promise.all([
        api.getGraph(graphId),
        api.listGraphs(),
      ]);
      setGraph(bundle.graph);
      const me = all.find((g) => g.id === graphId);
      setMyRole(me?.role ?? null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    }
  }, [graphId]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  if (error)
    return (
      <div className="p-8 text-red-600">
        {error}
        <button onClick={() => navigate("/")} className="btn btn-secondary ml-3">
          Back
        </button>
      </div>
    );
  if (!graphId || !graph || !user || !myRole)
    return <div className="p-8 text-slate-500">Loading…</div>;

  return (
    <GraphSyncProvider graphId={graphId}>
      <div className="h-full flex flex-col">
        <GraphHeader graph={graph} myRole={myRole} />
        <div className="flex-1 min-h-0">
          <Routes>
            <Route index element={<Navigate to="today" replace />} />
            <Route
              path="today"
              element={<GraphTodayPage graphId={graphId} graph={graph} />}
            />
            <Route
              path="canvas"
              element={
                <GraphCanvasPage graphId={graphId} graph={graph} myRole={myRole} />
              }
            />
            <Route path="*" element={<Navigate to="today" replace />} />
          </Routes>
        </div>
      </div>
    </GraphSyncProvider>
  );
}

function GraphHeader({ graph, myRole }: { graph: Graph; myRole: GraphRole }) {
  const { status, presence } = useGraphSyncStatus();
  const navigate = useNavigate();
  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="px-4 py-2.5 flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={() => navigate("/")}
            className="text-slate-400 hover:text-ink text-sm"
            aria-label="Back to dashboard"
          >
            ←
          </button>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="font-semibold tracking-tight text-ink truncate">
                {graph.title}
              </span>
              <span className="text-[10px] uppercase tracking-wide bg-slate-100 text-slate-600 rounded px-1.5 py-0.5">
                {myRole}
              </span>
            </div>
            {graph.description && (
              <p className="text-xs text-slate-500 truncate">{graph.description}</p>
            )}
          </div>
        </div>

        <nav aria-label="Graph views" className="flex items-center gap-1">
          <TabLink to="today" label="Today" />
          <TabLink to="canvas" label="Canvas" />
        </nav>

        <div className="flex items-center gap-2">
          <PresenceIndicator status={status} presence={presence} />
        </div>
      </div>
    </header>
  );
}

function TabLink({ to, label }: { to: string; label: string }) {
  return (
    <NavLink
      to={to}
      className={({ isActive }) =>
        `text-sm px-3 py-1.5 rounded-md focus:outline-none focus:ring-2 focus:ring-ink/20 ${
          isActive
            ? "bg-slate-100 text-ink font-medium"
            : "text-slate-600 hover:text-ink"
        }`
      }
    >
      {label}
    </NavLink>
  );
}
