import { useCallback, useEffect, useRef, useState } from "react";
import { api, ScratchpadConflictError } from "../lib/api";
import type { ScratchpadOut } from "../lib/types";

interface Props {
  graphId: string;
  currentUserId: string;
  readOnly?: boolean;
  /** Optional: parent can register an external broadcaster event handler here. */
  externalEvent?: {
    actor_id: string;
    content: string;
    version: string;
    updated_at: string;
  } | null;
}

/**
 * Collapsible scratchpad panel.
 *
 * - View mode renders the markdown with whitespace preserved + URL autolink.
 * - Click to focus → switches to a `<textarea>`. Saves on blur (debounced).
 * - On 409, shows a conflict banner with the server's current content as a
 *   read-only block; the user's draft remains in the editor so they can merge
 *   manually.
 * - Live updates: when `externalEvent` arrives from a different actor, we
 *   replace the panel content unless the user is mid-edit (we keep the draft
 *   intact in that case and surface a "remote update" banner instead).
 */
export function ScratchpadPanel({
  graphId,
  currentUserId,
  readOnly = false,
  externalEvent = null,
}: Props) {
  const [open, setOpen] = useState(true);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<string>("");
  const [server, setServer] = useState<ScratchpadOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [conflict, setConflict] = useState<ScratchpadOut | null>(null);
  const [remoteUpdate, setRemoteUpdate] = useState<ScratchpadOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  const draftRef = useRef(draft);
  draftRef.current = draft;
  const editingRef = useRef(editing);
  editingRef.current = editing;
  const saveTimer = useRef<number | null>(null);

  // Initial load.
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    api
      .getScratchpad(graphId)
      .then((s) => {
        if (cancelled) return;
        setServer(s);
        setDraft(s.content ?? "");
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Failed to load scratchpad");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [graphId]);

  // React to incoming WebSocket updates from other actors.
  useEffect(() => {
    if (!externalEvent) return;
    if (externalEvent.actor_id === currentUserId) return;
    const incoming: ScratchpadOut = {
      content: externalEvent.content,
      version: externalEvent.version,
      updated_at: externalEvent.updated_at,
    };
    if (editingRef.current) {
      // User is mid-edit: keep their draft intact, surface a banner instead.
      setRemoteUpdate(incoming);
      setServer(incoming);
    } else {
      setServer(incoming);
      setDraft(incoming.content ?? "");
      setRemoteUpdate(null);
    }
  }, [externalEvent, currentUserId]);

  const persist = useCallback(
    async (next: string) => {
      if (!server) return;
      setSaving(true);
      setError(null);
      try {
        const updated = await api.updateScratchpad(graphId, next, server.version);
        setServer(updated);
        setConflict(null);
        setRemoteUpdate(null);
      } catch (err: unknown) {
        if (err instanceof ScratchpadConflictError) {
          setConflict(err.current);
          setServer(err.current);
        } else {
          setError(err instanceof Error ? err.message : "Save failed");
        }
      } finally {
        setSaving(false);
      }
    },
    [graphId, server]
  );

  function scheduleSave(next: string) {
    if (saveTimer.current !== null) window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => {
      saveTimer.current = null;
      void persist(next);
    }, 600);
  }

  function onBlur() {
    setEditing(false);
    if (saveTimer.current !== null) {
      window.clearTimeout(saveTimer.current);
      saveTimer.current = null;
    }
    if (server && draftRef.current !== (server.content ?? "")) {
      void persist(draftRef.current);
    }
  }

  function onResolveConflict(strategy: "keep-mine" | "take-theirs") {
    if (!conflict) return;
    if (strategy === "take-theirs") {
      setDraft(conflict.content ?? "");
      setConflict(null);
      return;
    }
    // keep-mine: re-attempt save with the server's new version as the base.
    setServer(conflict);
    setConflict(null);
    void (async () => {
      setSaving(true);
      try {
        const updated = await api.updateScratchpad(
          graphId,
          draftRef.current,
          conflict.version
        );
        setServer(updated);
      } catch (err: unknown) {
        if (err instanceof ScratchpadConflictError) {
          // Someone slipped in again; show the new conflict.
          setConflict(err.current);
          setServer(err.current);
        } else {
          setError(err instanceof Error ? err.message : "Save failed");
        }
      } finally {
        setSaving(false);
      }
    })();
  }

  return (
    <section className="card p-3 space-y-2">
      <header className="flex items-center justify-between">
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          className="flex items-center gap-1.5 text-sm font-semibold focus:outline-none focus:ring-2 focus:ring-ink/20 rounded"
          aria-expanded={open}
          aria-controls="scratchpad-body"
        >
          <span aria-hidden className="text-slate-400 text-xs">
            {open ? "▾" : "▸"}
          </span>
          Scratchpad
        </button>
        <div className="flex items-center gap-2">
          {saving && <span className="text-[10px] text-slate-400">Saving…</span>}
          {!saving && server?.updated_at && (
            <span className="text-[10px] text-slate-400">
              Updated {new Date(server.updated_at).toLocaleTimeString()}
            </span>
          )}
        </div>
      </header>

      {open && (
        <div id="scratchpad-body" className="space-y-2">
          {loading && <p className="text-xs text-slate-400">Loading…</p>}
          {error && <p className="text-xs text-red-600">{error}</p>}

          {conflict && (
            <div className="border border-amber-300 bg-amber-50 rounded p-2 text-xs space-y-2">
              <p className="text-amber-800">
                Someone else edited the scratchpad. Their changes are below. Merge yours
                and save again.
              </p>
              <pre className="whitespace-pre-wrap font-mono text-[11px] text-slate-700 bg-white border border-amber-200 rounded p-2 max-h-48 overflow-auto">
                {conflict.content ?? "(empty)"}
              </pre>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => onResolveConflict("keep-mine")}
                  className="btn btn-secondary text-[11px] py-0.5 px-2"
                >
                  Keep my draft, save over theirs
                </button>
                <button
                  type="button"
                  onClick={() => onResolveConflict("take-theirs")}
                  className="btn btn-secondary text-[11px] py-0.5 px-2"
                >
                  Discard mine, take theirs
                </button>
              </div>
            </div>
          )}

          {remoteUpdate && !conflict && (
            <div className="border border-slate-200 bg-slate-50 rounded p-2 text-xs text-slate-600">
              Someone else just updated the scratchpad. Your draft is preserved — when
              you blur the editor, your version will save.
            </div>
          )}

          {!loading && (
            editing && !readOnly ? (
              <textarea
                className="input min-h-[180px] font-mono text-[12px] leading-relaxed"
                value={draft}
                onChange={(e) => {
                  setDraft(e.target.value);
                  scheduleSave(e.target.value);
                }}
                onBlur={onBlur}
                autoFocus
                placeholder="Hypotheses, gaps, patterns. The agent reads this every morning."
              />
            ) : (
              <button
                type="button"
                onClick={() => !readOnly && setEditing(true)}
                disabled={readOnly}
                className={`block w-full text-left rounded border border-slate-200 bg-white p-2 min-h-[120px] text-xs leading-relaxed focus:outline-none focus:ring-2 focus:ring-ink/20 ${
                  readOnly ? "cursor-default" : "hover:border-slate-300 cursor-text"
                }`}
                aria-label="Edit scratchpad"
              >
                {draft.trim() ? (
                  <ScratchpadView content={draft} />
                ) : (
                  <span className="text-slate-400">
                    {readOnly
                      ? "No scratchpad yet."
                      : "Click to start the team's running agenda. Hypotheses, gaps, patterns — the agent reads this every morning."}
                  </span>
                )}
              </button>
            )
          )}
        </div>
      )}
    </section>
  );
}

/**
 * Minimal markdown view: preserves whitespace, autolinks URLs, and renders
 * `## Heading` / `# Heading` lines as bold. Intentionally tiny — anything more
 * is a real markdown lib decision and the design doc says v1 doesn't need one.
 */
function ScratchpadView({ content }: { content: string }) {
  const lines = content.split("\n");
  return (
    <div className="space-y-1">
      {lines.map((line, i) => {
        const heading = /^(#{1,3})\s+(.*)$/.exec(line);
        if (heading) {
          const level = heading[1].length;
          const text = heading[2];
          const cls =
            level === 1
              ? "text-sm font-semibold text-ink"
              : level === 2
                ? "text-[13px] font-semibold text-ink"
                : "text-xs font-semibold text-slate-700";
          return (
            <p key={i} className={cls}>
              {text}
            </p>
          );
        }
        if (line.trim() === "") {
          return <div key={i} className="h-2" aria-hidden />;
        }
        return (
          <p key={i} className="text-xs text-slate-700 whitespace-pre-wrap leading-relaxed">
            {linkify(line)}
          </p>
        );
      })}
    </div>
  );
}

function linkify(line: string): React.ReactNode[] {
  const re = /(https?:\/\/[^\s)]+)/g;
  const out: React.ReactNode[] = [];
  let last = 0;
  let m: RegExpExecArray | null;
  let key = 0;
  while ((m = re.exec(line)) !== null) {
    if (m.index > last) out.push(line.slice(last, m.index));
    out.push(
      <a
        key={key++}
        href={m[0]}
        target="_blank"
        rel="noreferrer"
        className="underline text-ink hover:text-slate-700"
      >
        {m[0]}
      </a>
    );
    last = m.index + m[0].length;
  }
  if (last < line.length) out.push(line.slice(last));
  return out;
}
