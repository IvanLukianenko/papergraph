import { useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import type {
  DiscoveredReference,
  ImportReferencesResponse,
  Paper,
} from "../lib/types";
import { Modal } from "./Modal";

interface Props {
  open: boolean;
  onClose: () => void;
  paper: Paper;
  onImported: (result: ImportReferencesResponse) => void;
}

export function ReferenceDiscoveryModal({ open, onClose, paper, onImported }: Props) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refs, setRefs] = useState<DiscoveredReference[]>([]);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [importing, setImporting] = useState(false);

  useEffect(() => {
    if (!open) return;
    setError(null);
    setRefs([]);
    setSelected(new Set());
    setLoading(true);
    api
      .discoverReferences(paper.id)
      .then((d) => {
        setRefs(d.references);
        // Pre-select everything that doesn't already exist in the graph.
        setSelected(
          new Set(
            d.references
              .map((_, i) => i)
              .filter((i) => d.references[i].existing_paper_id === null)
          )
        );
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, [open, paper.id]);

  const counts = useMemo(() => {
    const newOnes = refs.filter((r) => r.existing_paper_id === null).length;
    return { total: refs.length, new: newOnes, existing: refs.length - newOnes };
  }, [refs]);

  function toggle(i: number) {
    const next = new Set(selected);
    if (next.has(i)) next.delete(i);
    else next.add(i);
    setSelected(next);
  }

  function selectAll() {
    setSelected(new Set(refs.map((_, i) => i)));
  }
  function selectNone() {
    setSelected(new Set());
  }
  function selectNewOnly() {
    setSelected(
      new Set(refs.map((_, i) => i).filter((i) => refs[i].existing_paper_id === null))
    );
  }

  async function onImport() {
    if (selected.size === 0) return;
    setImporting(true);
    setError(null);
    try {
      const candidates = [...selected].map((i) => {
        const { existing_paper_id: _ignored, ...rest } = refs[i];
        void _ignored;
        return rest;
      });
      const result = await api.importReferences(paper.id, candidates);
      onImported(result);
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Import failed");
    } finally {
      setImporting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Find references" width="max-w-3xl">
      <p className="text-xs text-slate-500 mb-3">
        Pulling references for <span className="font-medium text-ink">{paper.title}</span> from
        Semantic Scholar.
      </p>

      {loading ? (
        <p className="text-sm text-slate-500">Loading…</p>
      ) : error ? (
        <p className="text-sm text-red-600">{error}</p>
      ) : refs.length === 0 ? (
        <p className="text-sm text-slate-500">
          No references found. The paper may not be indexed by Semantic Scholar yet, or its IDs
          might not match.
        </p>
      ) : (
        <>
          <div className="flex items-center justify-between mb-2 text-xs text-slate-500">
            <div>
              <strong>{counts.total}</strong> references — {counts.new} new, {counts.existing}{" "}
              already in graph.
            </div>
            <div className="flex gap-2">
              <button onClick={selectAll} className="hover:underline">
                All
              </button>
              <button onClick={selectNone} className="hover:underline">
                None
              </button>
              <button onClick={selectNewOnly} className="hover:underline">
                Only new
              </button>
            </div>
          </div>

          <ul className="border border-slate-200 rounded divide-y divide-slate-200 max-h-[50vh] overflow-y-auto">
            {refs.map((r, i) => (
              <li
                key={i}
                className={`flex items-start gap-2 p-2 text-xs ${
                  r.existing_paper_id ? "bg-slate-50" : ""
                }`}
              >
                <input
                  type="checkbox"
                  checked={selected.has(i)}
                  onChange={() => toggle(i)}
                  className="mt-0.5"
                />
                <div className="flex-1 min-w-0">
                  <div className="font-medium text-ink truncate">{r.title}</div>
                  <div className="text-slate-500 truncate">
                    {(r.authors ?? []).slice(0, 4).join(", ")}
                    {r.year ? ` · ${r.year}` : ""}
                    {r.venue ? ` · ${r.venue}` : ""}
                  </div>
                  <div className="text-slate-400 truncate">
                    {r.doi ? `doi:${r.doi}` : r.arxiv_id ? `arXiv:${r.arxiv_id}` : ""}
                  </div>
                </div>
                {r.existing_paper_id && (
                  <span className="text-[10px] uppercase tracking-wide bg-slate-200 text-slate-600 rounded px-1.5 py-0.5 self-center">
                    in graph
                  </span>
                )}
              </li>
            ))}
          </ul>

          <div className="mt-3 flex items-center justify-between gap-2">
            <p className="text-xs text-slate-500">
              {selected.size} selected · existing papers will be reused, only the{" "}
              <code>cites</code> edge gets added.
            </p>
            <div className="flex gap-2">
              <button onClick={onClose} className="btn btn-secondary">
                Cancel
              </button>
              <button
                onClick={onImport}
                disabled={importing || selected.size === 0}
                className="btn btn-primary"
              >
                {importing ? "Importing…" : `Import ${selected.size}`}
              </button>
            </div>
          </div>
        </>
      )}
    </Modal>
  );
}
