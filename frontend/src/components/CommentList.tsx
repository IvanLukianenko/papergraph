import { FormEvent, useState } from "react";
import { api } from "../lib/api";
import type { Comment } from "../lib/types";

interface Props {
  comments: Comment[];
  target: { paper_id?: string; edge_id?: string };
  onAdded: (c: Comment) => void;
  onDeleted: (id: string) => void;
  currentUserId: string;
  readOnly?: boolean;
}

export function CommentList({
  comments,
  target,
  onAdded,
  onDeleted,
  currentUserId,
  readOnly = false,
}: Props) {
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!body.trim()) return;
    setBusy(true);
    try {
      const c = await api.createComment(body.trim(), target);
      onAdded(c);
      setBody("");
    } finally {
      setBusy(false);
    }
  }

  async function onDelete(id: string) {
    await api.deleteComment(id);
    onDeleted(id);
  }

  return (
    <div className="space-y-2">
      <div className="text-xs font-medium text-slate-600">
        Comments ({comments.length})
      </div>
      <ul className="space-y-2 max-h-48 overflow-y-auto pr-1">
        {comments.map((c) => (
          <li key={c.id} className="rounded border border-slate-200 p-2 text-xs bg-slate-50">
            <div className="flex items-baseline justify-between">
              <span className="font-medium">{c.author_name}</span>
              <span className="text-slate-400 text-[10px]">
                {new Date(c.created_at).toLocaleDateString()}
              </span>
            </div>
            <p className="whitespace-pre-wrap text-slate-700 mt-1">{c.body}</p>
            {!readOnly && c.author_id === currentUserId && (
              <button
                onClick={() => onDelete(c.id)}
                className="mt-1 text-[10px] text-red-600 hover:underline"
              >
                Delete
              </button>
            )}
          </li>
        ))}
      </ul>
      {!readOnly && (
        <form onSubmit={onSubmit} className="space-y-1">
          <textarea
            className="input min-h-[60px] text-xs"
            placeholder="Add a comment…"
            value={body}
            onChange={(e) => setBody(e.target.value)}
          />
          <button className="btn btn-secondary text-xs w-full" disabled={busy || !body.trim()}>
            {busy ? "Posting…" : "Post comment"}
          </button>
        </form>
      )}
    </div>
  );
}
