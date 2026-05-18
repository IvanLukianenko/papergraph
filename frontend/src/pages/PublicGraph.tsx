import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "../lib/api";
import type { PublicGraphBundle } from "../lib/types";
import { GraphCanvas } from "../components/GraphCanvas";

export default function PublicGraphPage() {
  const { slug } = useParams<{ slug: string }>();
  const [bundle, setBundle] = useState<PublicGraphBundle | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<{ kind: "paper" | "edge"; id: string } | null>(null);

  useEffect(() => {
    if (!slug) return;
    api.publicGraph(slug).then(setBundle).catch((e) => setError(e.message));
  }, [slug]);

  if (error) return <div className="p-8 text-red-600">{error}</div>;
  if (!bundle) return <div className="p-8 text-slate-500">Loading…</div>;

  const { graph, papers, edges, comments } = bundle;

  const sel =
    selected?.kind === "paper"
      ? papers.find((p) => p.id === selected.id)
      : selected?.kind === "edge"
      ? edges.find((e) => e.id === selected.id)
      : undefined;

  return (
    <div className="h-full flex">
      <div className="flex-1 min-w-0 relative">
        <div className="absolute z-10 left-3 top-3 card px-3 py-1.5 text-sm">
          <span className="font-medium">{graph.title}</span>
          <span className="ml-2 text-xs text-slate-500">(read-only)</span>
        </div>
        <GraphCanvas
          papers={papers}
          edges={edges}
          selectedId={selected?.id ?? null}
          onSelect={(kind, id) => setSelected(kind && id ? { kind, id } : null)}
          readOnly
        />
      </div>
      <aside className="w-80 shrink-0 border-l border-slate-200 bg-slate-50 overflow-y-auto p-3 space-y-3">
        {graph.description && (
          <div className="card p-3 text-xs text-slate-600">{graph.description}</div>
        )}
        {sel && "title" in sel && (
          <div className="card p-3 space-y-2 text-xs">
            <div className="font-medium text-sm">{sel.title}</div>
            {sel.authors && sel.authors.length > 0 && (
              <div className="text-slate-600">{sel.authors.join(", ")}</div>
            )}
            {sel.year && <div className="text-slate-500">{sel.year}</div>}
            {sel.url && (
              <a
                className="underline break-all text-slate-600"
                href={sel.url}
                target="_blank"
                rel="noreferrer"
              >
                {sel.url}
              </a>
            )}
            {/* `notes` is intentionally absent on PublicPaper — the public
                share never exposes the team's internal annotations. The
                abstract, when set, is the public-safe alternative. */}
            {sel.abstract && (
              <div className="border-t border-slate-200 pt-2 whitespace-pre-wrap text-slate-700">
                {sel.abstract}
              </div>
            )}
            <CommentsReadOnly
              items={comments.filter((c) => c.paper_id === sel.id)}
            />
          </div>
        )}
        {sel && "kind" in sel && (
          <div className="card p-3 space-y-2 text-xs">
            <div className="font-medium text-sm">Connection: {sel.kind}</div>
            {sel.label && <div className="text-slate-600">{sel.label}</div>}
            {sel.notes && (
              <div className="border-t border-slate-200 pt-2 whitespace-pre-wrap text-slate-700">
                {sel.notes}
              </div>
            )}
            <CommentsReadOnly
              items={comments.filter((c) => c.edge_id === sel.id)}
            />
          </div>
        )}
        {!sel && (
          <div className="card p-3 text-xs text-slate-500">
            Click a paper or connection to view its notes and comments.
          </div>
        )}
      </aside>
    </div>
  );
}

function CommentsReadOnly({ items }: { items: { id: string; author_name: string; body: string; created_at: string }[] }) {
  if (items.length === 0) return null;
  return (
    <div className="border-t border-slate-200 pt-2 space-y-2">
      <div className="text-[11px] font-medium text-slate-600">
        Comments ({items.length})
      </div>
      <ul className="space-y-1">
        {items.map((c) => (
          <li key={c.id} className="rounded border border-slate-200 bg-slate-50 p-2">
            <div className="flex items-baseline justify-between">
              <span className="font-medium">{c.author_name}</span>
              <span className="text-slate-400 text-[10px]">
                {new Date(c.created_at).toLocaleDateString()}
              </span>
            </div>
            <p className="whitespace-pre-wrap text-slate-700 mt-1">{c.body}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}
