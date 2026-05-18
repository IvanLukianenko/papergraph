import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import type {
  Comment,
  HypothesisConnection,
  ImportReferencesResponse,
  Paper,
  RelationKind,
} from "../lib/types";
import { RELATION_KINDS } from "../lib/types";
import { CommentList } from "./CommentList";
import { ReferenceDiscoveryModal } from "./ReferenceDiscoveryModal";

interface Props {
  paper: Paper;
  comments: Comment[];
  onUpdated: (p: Paper) => void;
  onDeleted: () => void;
  onCommentAdded: (c: Comment) => void;
  onCommentDeleted: (id: string) => void;
  onReferencesImported: (result: ImportReferencesResponse) => void;
  currentUserId: string;
  readOnly?: boolean;
}

export function PaperInspector({
  paper,
  comments,
  onUpdated,
  onDeleted,
  onCommentAdded,
  onCommentDeleted,
  onReferencesImported,
  currentUserId,
  readOnly = false,
}: Props) {
  const [title, setTitle] = useState(paper.title);
  const [tagsText, setTagsText] = useState((paper.tags ?? []).join(", "));
  const [notes, setNotes] = useState(paper.notes ?? "");
  const [color, setColor] = useState(paper.color ?? "#0f172a");
  const [methodology, setMethodology] = useState(paper.methodology_summary ?? "");
  const [quotes, setQuotes] = useState<string[]>(paper.result_quotes ?? []);
  const [hypotheses, setHypotheses] = useState<HypothesisConnection[]>(
    paper.connects_to_hypotheses ?? []
  );
  const savingTimer = useRef<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [refModalOpen, setRefModalOpen] = useState(false);

  const canDiscoverRefs = Boolean(
    paper.doi || paper.arxiv_id || paper.semantic_scholar_id
  );

  useEffect(() => {
    setTitle(paper.title);
    setTagsText((paper.tags ?? []).join(", "));
    setNotes(paper.notes ?? "");
    setColor(paper.color ?? "#0f172a");
    setMethodology(paper.methodology_summary ?? "");
    setQuotes(paper.result_quotes ?? []);
    setHypotheses(paper.connects_to_hypotheses ?? []);
  }, [paper.id]);

  function scheduleSave(patch: Partial<Paper>) {
    if (savingTimer.current) window.clearTimeout(savingTimer.current);
    const t = window.setTimeout(async () => {
      setSaving(true);
      setSaveError(null);
      try {
        const updated = await api.updatePaper(paper.id, patch);
        onUpdated(updated);
      } catch (err: unknown) {
        // Surface the failure so the "Saving…" indicator goes away and the
        // user sees why the patch was rejected (e.g. backend validation 422).
        setSaveError(err instanceof Error ? err.message : "Couldn't save");
      } finally {
        setSaving(false);
      }
    }, 500);
    savingTimer.current = t;
  }

  // Empty rows are kept in local state so the user can keep typing into a
  // freshly-added row, but they're filtered out before sending to the server.
  // The backend's HypothesisConnection.hypothesis enforces min_length=1, so an
  // empty entry would 422 every keystroke. Note: on a remote refresh, any
  // in-progress (still-empty) row is dropped — acceptable for v1.
  function cleanQuotes(qs: string[]): string[] {
    return qs.filter((q) => q.trim().length > 0);
  }

  function cleanHypotheses(hs: HypothesisConnection[]): HypothesisConnection[] {
    return hs.filter((h) => h.hypothesis.trim().length > 0);
  }

  function updateQuote(idx: number, value: string) {
    setQuotes((qs) => {
      const next = qs.slice();
      next[idx] = value;
      scheduleSave({ result_quotes: cleanQuotes(next) });
      return next;
    });
  }

  function addQuote() {
    setQuotes((qs) => {
      const next = [...qs, ""];
      // Don't persist an all-blank entry until the user types — but match the
      // existing pattern of saving on change. We'll save when they edit it.
      return next;
    });
  }

  function removeQuote(idx: number) {
    setQuotes((qs) => {
      const next = qs.filter((_, i) => i !== idx);
      scheduleSave({ result_quotes: cleanQuotes(next) });
      return next;
    });
  }

  function updateHypothesis(idx: number, patch: Partial<HypothesisConnection>) {
    setHypotheses((hs) => {
      const next = hs.slice();
      next[idx] = { ...next[idx], ...patch };
      scheduleSave({ connects_to_hypotheses: cleanHypotheses(next) });
      return next;
    });
  }

  function addHypothesis() {
    setHypotheses((hs) => [...hs, { hypothesis: "", relation: "supports" }]);
  }

  function removeHypothesis(idx: number) {
    setHypotheses((hs) => {
      const next = hs.filter((_, i) => i !== idx);
      scheduleSave({ connects_to_hypotheses: cleanHypotheses(next) });
      return next;
    });
  }

  async function onDelete() {
    if (!confirm("Delete this paper and all its edges?")) return;
    await api.deletePaper(paper.id);
    onDeleted();
  }

  return (
    <div className="card p-3 space-y-3 overflow-y-auto">
      <div className="flex items-start justify-between gap-2">
        <h3 className="text-sm font-semibold">Paper</h3>
        {saving && <span className="text-[10px] text-slate-400">Saving…</span>}
      </div>
      {saveError && (
        <p className="text-xs text-red-600">Couldn't save: {saveError}</p>
      )}

      <div>
        <label className="label">Title</label>
        <textarea
          className="input min-h-[44px]"
          value={title}
          disabled={readOnly}
          onChange={(e) => {
            setTitle(e.target.value);
            scheduleSave({ title: e.target.value });
          }}
        />
      </div>

      <div className="text-xs text-slate-600 space-y-1">
        {paper.authors && paper.authors.length > 0 && (
          <div>
            <span className="text-slate-400">Authors:</span> {paper.authors.join(", ")}
          </div>
        )}
        {paper.year && (
          <div>
            <span className="text-slate-400">Year:</span> {paper.year}
          </div>
        )}
        {paper.venue && (
          <div>
            <span className="text-slate-400">Venue:</span> {paper.venue}
          </div>
        )}
        {paper.url && (
          <div>
            <a className="underline break-all" href={paper.url} target="_blank" rel="noreferrer">
              {paper.url}
            </a>
          </div>
        )}
      </div>

      {paper.abstract && (
        <details className="text-xs text-slate-600">
          <summary className="cursor-pointer text-slate-500">Abstract</summary>
          <p className="mt-1 leading-relaxed whitespace-pre-wrap">{paper.abstract}</p>
        </details>
      )}

      <div>
        <label className="label">Tags (comma-separated)</label>
        <input
          className="input"
          value={tagsText}
          disabled={readOnly}
          onChange={(e) => {
            setTagsText(e.target.value);
            const tags = e.target.value
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean);
            scheduleSave({ tags });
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

      <div>
        <label className="label">Methodology summary</label>
        <textarea
          className="input min-h-[60px]"
          value={methodology}
          disabled={readOnly}
          placeholder="agent reads this if filled"
          onChange={(e) => {
            setMethodology(e.target.value);
            scheduleSave({ methodology_summary: e.target.value });
          }}
        />
      </div>

      <div>
        <div className="flex items-center justify-between mb-1">
          <span className="label !mb-0">Result quotes</span>
          {!readOnly && (
            <button
              type="button"
              onClick={addQuote}
              className="text-[11px] text-slate-600 hover:text-ink hover:underline"
              aria-label="Add result quote"
            >
              + add quote
            </button>
          )}
        </div>
        {quotes.length === 0 ? (
          <p className="text-xs text-slate-400">agent reads these if filled</p>
        ) : (
          <ul className="space-y-1.5">
            {quotes.map((q, i) => (
              <li key={i} className="flex items-start gap-1.5">
                <textarea
                  className="input min-h-[40px] text-xs flex-1"
                  value={q}
                  disabled={readOnly}
                  placeholder='"verbatim quote from the paper"'
                  onChange={(e) => updateQuote(i, e.target.value)}
                />
                {!readOnly && (
                  <button
                    type="button"
                    onClick={() => removeQuote(i)}
                    aria-label={`Remove quote ${i + 1}`}
                    className="text-slate-400 hover:text-red-600 text-sm leading-none px-1 py-1"
                  >
                    ×
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <div className="flex items-center justify-between mb-1">
          <span className="label !mb-0">Connects to hypotheses</span>
          {!readOnly && (
            <button
              type="button"
              onClick={addHypothesis}
              className="text-[11px] text-slate-600 hover:text-ink hover:underline"
              aria-label="Add hypothesis connection"
            >
              + add
            </button>
          )}
        </div>
        {hypotheses.length === 0 ? (
          <p className="text-xs text-slate-400">agent reads this if filled</p>
        ) : (
          <ul className="space-y-1.5">
            {hypotheses.map((h, i) => (
              <li key={i} className="space-y-1">
                <div className="flex items-start gap-1.5">
                  <textarea
                    className="input min-h-[40px] text-xs flex-1"
                    value={h.hypothesis}
                    disabled={readOnly}
                    placeholder="hypothesis text (e.g. 'dedup beats filtering')"
                    onChange={(e) => updateHypothesis(i, { hypothesis: e.target.value })}
                  />
                  {!readOnly && (
                    <button
                      type="button"
                      onClick={() => removeHypothesis(i)}
                      aria-label={`Remove hypothesis ${i + 1}`}
                      className="text-slate-400 hover:text-red-600 text-sm leading-none px-1 py-1"
                    >
                      ×
                    </button>
                  )}
                </div>
                <select
                  className="input text-xs py-1"
                  value={h.relation}
                  disabled={readOnly}
                  onChange={(e) =>
                    updateHypothesis(i, { relation: e.target.value as RelationKind })
                  }
                  aria-label={`Relation for hypothesis ${i + 1}`}
                >
                  {RELATION_KINDS.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <label className="label">Accent color</label>
        <input
          type="color"
          className="h-8 w-16 rounded border border-slate-300"
          value={color}
          disabled={readOnly}
          onChange={(e) => {
            setColor(e.target.value);
            scheduleSave({ color: e.target.value });
          }}
        />
      </div>

      {!readOnly && (
        <button
          onClick={() => setRefModalOpen(true)}
          disabled={!canDiscoverRefs}
          className="btn btn-secondary w-full text-xs"
          title={
            canDiscoverRefs
              ? "Pull citation list from Semantic Scholar"
              : "Need a DOI, arXiv ID, or Semantic Scholar ID first"
          }
        >
          {canDiscoverRefs ? "Find references…" : "Find references (no ID)"}
        </button>
      )}

      <CommentList
        comments={comments.filter((c) => c.paper_id === paper.id)}
        target={{ paper_id: paper.id }}
        onAdded={onCommentAdded}
        onDeleted={onCommentDeleted}
        currentUserId={currentUserId}
        readOnly={readOnly}
      />

      {!readOnly && (
        <button onClick={onDelete} className="btn btn-danger w-full">
          Delete paper
        </button>
      )}

      <ReferenceDiscoveryModal
        open={refModalOpen}
        onClose={() => setRefModalOpen(false)}
        paper={paper}
        onImported={onReferencesImported}
      />
    </div>
  );
}
