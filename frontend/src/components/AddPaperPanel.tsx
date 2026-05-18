import { FormEvent, useState } from "react";
import { api } from "../lib/api";
import type { BibtexImportResponse, Edge, Paper } from "../lib/types";
import { BibtexImportModal } from "./BibtexImportModal";

interface Props {
  graphId: string;
  onCreated: (paper: Paper, autoEdges: Edge[]) => void;
  onBibtexImported: (result: BibtexImportResponse) => void;
  defaultPosition: { x: number; y: number };
}

export function AddPaperPanel({
  graphId,
  onCreated,
  onBibtexImported,
  defaultPosition,
}: Props) {
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [linking, setLinking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [showManual, setShowManual] = useState(false);
  const [manualTitle, setManualTitle] = useState("");
  const [manualUrl, setManualUrl] = useState("");
  const [bibtexOpen, setBibtexOpen] = useState(false);

  async function autoLinkAfterCreate(paper: Paper): Promise<{
    edges: Edge[];
    summary: string | null;
  }> {
    if (!paper.doi && !paper.arxiv_id && !paper.semantic_scholar_id) {
      return { edges: [], summary: null };
    }
    setLinking(true);
    try {
      const result = await api.autoLinkPaper(paper.id);
      const n = result.created_edges.length;
      let summary: string | null;
      if (n > 0) {
        summary = `Linked ${n} citation${n === 1 ? "" : "s"} to existing papers.`;
      } else if (result.siblings === 0) {
        summary = null; // first paper in the graph, nothing to compare
      } else if (result.refs_scanned === 0 && result.citations_scanned === 0) {
        summary =
          "Semantic Scholar has no reference data for this paper yet — no edges drawn.";
      } else {
        summary = `Checked ${result.refs_scanned} reference${
          result.refs_scanned === 1 ? "" : "s"
        } and ${result.citations_scanned} citation${
          result.citations_scanned === 1 ? "" : "s"
        } from S2 — none matched the ${result.siblings} other paper${
          result.siblings === 1 ? "" : "s"
        } in this graph.`;
      }
      return { edges: result.created_edges, summary };
    } catch {
      return { edges: [], summary: null }; // S2 down — don't block creation
    } finally {
      setLinking(false);
    }
  }

  async function onAutoFetch(e: FormEvent) {
    e.preventDefault();
    if (!query.trim()) return;
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      const r = await api.fetchPaper(query.trim());
      const { paper, deduped } = await api.createPaper(graphId, {
        title: r.title,
        authors: r.authors,
        year: r.year,
        venue: r.venue,
        abstract: r.abstract,
        url: r.url,
        doi: r.doi,
        arxiv_id: r.arxiv_id,
        semantic_scholar_id: r.semantic_scholar_id,
        x: defaultPosition.x,
        y: defaultPosition.y,
      });
      if (deduped) {
        onCreated(paper, []); // parent dedupes by id
        setInfo(`"${paper.title}" is already in this graph.`);
        setQuery("");
        return;
      }
      const { edges, summary } = await autoLinkAfterCreate(paper);
      onCreated(paper, edges);
      setQuery("");
      if (summary) setInfo(summary);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Fetch failed");
    } finally {
      setBusy(false);
    }
  }

  async function onManual(e: FormEvent) {
    e.preventDefault();
    if (!manualTitle.trim()) return;
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      const { paper, deduped } = await api.createPaper(graphId, {
        title: manualTitle.trim(),
        url: manualUrl.trim() || undefined,
        x: defaultPosition.x,
        y: defaultPosition.y,
      });
      onCreated(paper, []);
      if (deduped) {
        setInfo(`"${paper.title}" is already in this graph.`);
      } else {
        setManualTitle("");
        setManualUrl("");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card p-3 space-y-3">
      <h3 className="text-sm font-semibold">Add paper</h3>
      <form onSubmit={onAutoFetch} className="space-y-2">
        <label className="label">arXiv ID, DOI, URL, or title</label>
        <input
          className="input"
          placeholder="1706.03762 or 10.1038/nature14539"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <button className="btn btn-primary w-full" disabled={busy || !query.trim()}>
          {busy ? (linking ? "Linking citations…" : "Fetching…") : "Auto-fetch & add"}
        </button>
      </form>
      {error && <p className="text-xs text-red-600">{error}</p>}
      {info && <p className="text-xs text-emerald-700">{info}</p>}
      <button
        className="text-xs text-slate-500 underline"
        onClick={() => setShowManual((v) => !v)}
      >
        {showManual ? "Hide manual entry" : "Or add manually"}
      </button>
      {showManual && (
        <form onSubmit={onManual} className="space-y-2">
          <input
            className="input"
            placeholder="Title"
            value={manualTitle}
            onChange={(e) => setManualTitle(e.target.value)}
          />
          <input
            className="input"
            placeholder="URL (optional)"
            value={manualUrl}
            onChange={(e) => setManualUrl(e.target.value)}
          />
          <button
            className="btn btn-secondary w-full"
            disabled={busy || !manualTitle.trim()}
          >
            Add manually
          </button>
        </form>
      )}

      <button
        type="button"
        className="btn btn-secondary w-full text-xs"
        onClick={() => setBibtexOpen(true)}
      >
        Import from BibTeX…
      </button>

      <BibtexImportModal
        open={bibtexOpen}
        onClose={() => setBibtexOpen(false)}
        graphId={graphId}
        origin={defaultPosition}
        onImported={onBibtexImported}
      />
    </div>
  );
}
