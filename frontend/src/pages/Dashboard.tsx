import { FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import type { GraphSummary } from "../lib/types";

export default function DashboardPage() {
  const [graphs, setGraphs] = useState<GraphSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    setLoading(true);
    try {
      setGraphs(await api.listGraphs());
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    if (!title.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await api.createGraph(title.trim(), description.trim() || undefined);
      setTitle("");
      setDescription("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed");
    } finally {
      setBusy(false);
    }
  }

  async function onDelete(id: string) {
    if (!confirm("Delete this graph and everything in it?")) return;
    await api.deleteGraph(id);
    await refresh();
  }

  async function onLeave(id: string) {
    if (!confirm("Leave this graph?")) return;
    await api.leaveGraph(id);
    await refresh();
  }

  return (
    <div className="max-w-4xl mx-auto p-6 space-y-6">
      <section className="card p-5">
        <h2 className="text-base font-semibold mb-3">New graph</h2>
        <form onSubmit={onCreate} className="space-y-3">
          <div>
            <label className="label">Title</label>
            <input
              className="input"
              placeholder="e.g. Diffusion models survey"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              required
            />
          </div>
          <div>
            <label className="label">Description (optional)</label>
            <textarea
              className="input min-h-[60px]"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>
          {error && <p className="text-sm text-red-600">{error}</p>}
          <button className="btn btn-primary" disabled={busy}>
            {busy ? "Creating…" : "Create graph"}
          </button>
        </form>
      </section>

      <section>
        <h2 className="text-base font-semibold mb-3">Your graphs</h2>
        {loading ? (
          <p className="text-slate-500 text-sm">Loading…</p>
        ) : graphs.length === 0 ? (
          <p className="text-slate-500 text-sm">No graphs yet — create one above.</p>
        ) : (
          <ul className="grid gap-3 sm:grid-cols-2">
            {graphs.map((g) => (
              <li key={g.id} className="card p-4 flex flex-col gap-1">
                <div className="flex items-start justify-between gap-2">
                  <Link to={`/graphs/${g.id}`} className="font-medium hover:underline">
                    {g.title}
                  </Link>
                  <span className="text-[10px] uppercase tracking-wide bg-slate-100 text-slate-600 rounded px-1.5 py-0.5 shrink-0">
                    {g.role}
                  </span>
                </div>
                {g.description && (
                  <p className="text-xs text-slate-600 line-clamp-2">{g.description}</p>
                )}
                <div className="text-xs text-slate-400 mt-2 flex items-center justify-between">
                  <span>
                    {g.member_count} {g.member_count === 1 ? "member" : "members"} · Updated{" "}
                    {new Date(g.updated_at).toLocaleDateString()}
                  </span>
                  {g.role === "owner" ? (
                    <button
                      onClick={() => onDelete(g.id)}
                      className="text-red-600 hover:underline"
                    >
                      Delete
                    </button>
                  ) : (
                    <button
                      onClick={() => onLeave(g.id)}
                      className="text-red-600 hover:underline"
                    >
                      Leave
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
