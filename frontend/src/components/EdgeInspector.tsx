import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { Comment, Edge, EdgeKind, Paper } from "../lib/types";
import { CommentList } from "./CommentList";

const EDGE_KINDS: EdgeKind[] = ["cites", "related", "contradicts", "extends", "custom"];

interface Props {
  edge: Edge;
  papers: Paper[];
  comments: Comment[];
  onUpdated: (e: Edge) => void;
  onDeleted: () => void;
  onCommentAdded: (c: Comment) => void;
  onCommentDeleted: (id: string) => void;
  currentUserId: string;
  readOnly?: boolean;
}

export function EdgeInspector({
  edge,
  papers,
  comments,
  onUpdated,
  onDeleted,
  onCommentAdded,
  onCommentDeleted,
  currentUserId,
  readOnly = false,
}: Props) {
  const [kind, setKind] = useState<EdgeKind>(edge.kind);
  const [label, setLabel] = useState(edge.label ?? "");
  const [notes, setNotes] = useState(edge.notes ?? "");
  const [savingTimer, setSavingTimer] = useState<number | null>(null);

  useEffect(() => {
    setKind(edge.kind);
    setLabel(edge.label ?? "");
    setNotes(edge.notes ?? "");
  }, [edge.id]);

  function scheduleSave(patch: { kind?: EdgeKind; label?: string; notes?: string }) {
    if (savingTimer) window.clearTimeout(savingTimer);
    const t = window.setTimeout(async () => {
      const updated = await api.updateEdge(edge.id, patch);
      onUpdated(updated as Edge);
    }, 500);
    setSavingTimer(t);
  }

  async function onDelete() {
    if (!confirm("Delete this connection?")) return;
    await api.deleteEdge(edge.id);
    onDeleted();
  }

  const source = papers.find((p) => p.id === edge.source_id);
  const target = papers.find((p) => p.id === edge.target_id);

  return (
    <div className="card p-3 space-y-3 overflow-y-auto">
      <h3 className="text-sm font-semibold">Connection</h3>
      <div className="text-xs text-slate-600 space-y-1">
        <div>
          <span className="text-slate-400">From:</span> {source?.title ?? "?"}
        </div>
        <div>
          <span className="text-slate-400">To:</span> {target?.title ?? "?"}
        </div>
      </div>

      <div>
        <label className="label">Type</label>
        <select
          className="input"
          value={kind}
          disabled={readOnly}
          onChange={(e) => {
            const k = e.target.value as EdgeKind;
            setKind(k);
            scheduleSave({ kind: k });
          }}
        >
          {EDGE_KINDS.map((k) => (
            <option key={k} value={k}>
              {k}
            </option>
          ))}
        </select>
      </div>

      <div>
        <label className="label">Label</label>
        <input
          className="input"
          value={label}
          disabled={readOnly}
          onChange={(e) => {
            setLabel(e.target.value);
            scheduleSave({ label: e.target.value });
          }}
        />
      </div>

      <div>
        <label className="label">Notes</label>
        <textarea
          className="input min-h-[80px]"
          value={notes}
          disabled={readOnly}
          onChange={(e) => {
            setNotes(e.target.value);
            scheduleSave({ notes: e.target.value });
          }}
        />
      </div>

      <CommentList
        comments={comments.filter((c) => c.edge_id === edge.id)}
        target={{ edge_id: edge.id }}
        onAdded={onCommentAdded}
        onDeleted={onCommentDeleted}
        currentUserId={currentUserId}
        readOnly={readOnly}
      />

      {!readOnly && (
        <button onClick={onDelete} className="btn btn-danger w-full">
          Delete connection
        </button>
      )}
    </div>
  );
}
