import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { ShareLink } from "../lib/types";

interface Props {
  graphId: string;
}

export function SharePanel({ graphId }: Props) {
  const [links, setLinks] = useState<ShareLink[]>([]);
  const [loading, setLoading] = useState(false);

  async function refresh() {
    setLoading(true);
    try {
      setLinks(await api.listShares(graphId));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
  }, [graphId]);

  async function onCreate() {
    await api.createShare(graphId, false);
    await refresh();
  }

  async function onDelete(id: string) {
    if (!confirm("Revoke this share link?")) return;
    await api.deleteShare(id);
    await refresh();
  }

  function shareUrl(slug: string) {
    return `${window.location.origin}/share/${slug}`;
  }

  return (
    <div className="card p-3 space-y-2">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold">Share</h3>
        <button onClick={onCreate} className="btn btn-secondary text-xs">
          New link
        </button>
      </div>
      {loading ? (
        <p className="text-xs text-slate-400">Loading…</p>
      ) : links.length === 0 ? (
        <p className="text-xs text-slate-500">
          No share links yet. Click <em>New link</em> to create a read-only public URL.
        </p>
      ) : (
        <ul className="space-y-1">
          {links.map((l) => (
            <li key={l.id} className="text-xs flex items-center gap-1">
              <input
                readOnly
                value={shareUrl(l.slug)}
                className="input text-[11px] py-1 flex-1"
                onFocus={(e) => e.currentTarget.select()}
              />
              <button
                className="btn btn-secondary text-[11px] py-1 px-2"
                onClick={() => navigator.clipboard.writeText(shareUrl(l.slug))}
              >
                Copy
              </button>
              <button
                className="btn btn-danger text-[11px] py-1 px-2"
                onClick={() => onDelete(l.id)}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
