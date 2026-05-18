import { useState, type DragEvent } from "react";
import { api } from "../lib/api";
import type { BibtexImportResponse } from "../lib/types";
import { Modal } from "./Modal";

interface Props {
  open: boolean;
  onClose: () => void;
  graphId: string;
  origin?: { x: number; y: number };
  onImported: (result: BibtexImportResponse) => void;
}

export function BibtexImportModal({ open, onClose, graphId, origin, onImported }: Props) {
  const [bibtex, setBibtex] = useState("");
  const [enrich, setEnrich] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);

  async function onSubmit() {
    if (!bibtex.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.importBibtex(graphId, bibtex, enrich, origin);
      onImported(result);
      setBibtex("");
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Import failed");
    } finally {
      setBusy(false);
    }
  }

  function onDrop(e: DragEvent<HTMLTextAreaElement>) {
    e.preventDefault();
    setDragOver(false);
    const file = e.dataTransfer.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") setBibtex(reader.result);
    };
    reader.readAsText(file);
  }

  return (
    <Modal open={open} onClose={onClose} title="Import from BibTeX" width="max-w-2xl">
      <p className="text-xs text-slate-500 mb-2">
        Paste BibTeX or drag a <code>.bib</code> file. Each entry becomes a paper node.
      </p>
      <textarea
        className={`input min-h-[280px] font-mono text-[11px] ${
          dragOver ? "ring-2 ring-ink/30" : ""
        }`}
        placeholder="@inproceedings{vaswani2017,&#10;  title = {Attention Is All You Need},&#10;  ...&#10;}"
        value={bibtex}
        onChange={(e) => setBibtex(e.target.value)}
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={onDrop}
      />
      <label className="mt-3 flex items-center gap-2 text-xs text-slate-600">
        <input
          type="checkbox"
          checked={enrich}
          onChange={(e) => setEnrich(e.target.checked)}
        />
        Enrich missing metadata via arXiv / CrossRef / Semantic Scholar (slower).
      </label>
      {error && <p className="mt-2 text-xs text-red-600">{error}</p>}
      <div className="mt-4 flex items-center justify-end gap-2">
        <button onClick={onClose} className="btn btn-secondary">
          Cancel
        </button>
        <button
          onClick={onSubmit}
          disabled={busy || !bibtex.trim()}
          className="btn btn-primary"
        >
          {busy ? (enrich ? "Importing & enriching…" : "Importing…") : "Import"}
        </button>
      </div>
    </Modal>
  );
}
