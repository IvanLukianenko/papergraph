import { Link } from "react-router-dom";
import type { TodayBundleOut } from "../lib/types";

interface Props {
  graphId: string;
  digest: TodayBundleOut["digest"];
  /** When known, used to validate `[P-XX]` citation links. */
  validPaperIds?: Set<string>;
  /** Called when the user clicks a `[P-XX]` citation. */
  onCite?: (paperId: string) => void;
}

/**
 * The "answer to what changed" card that lives at the top of the Today surface.
 *
 * - Cited paper IDs in the digest text — anything matching `[P-XX]`,
 *   `[<uuid>]`, or just `P-XX` — are linkified to the canvas paper inspector.
 * - When `digest` is null we render the design-doc empty state with a primary
 *   action and a link to install the skill.
 */
export function DigestCard({ graphId, digest, validPaperIds, onCite }: Props) {
  if (!digest) {
    return (
      <article
        aria-label="Today's digest"
        className="rounded-lg border border-dashed border-slate-300 bg-white p-5 space-y-2"
      >
        <p className="text-base text-slate-700 leading-relaxed">
          No digest yet — install{" "}
          <code className="text-[12px] bg-slate-100 px-1 rounded">
            /papergraph-morning-brief
          </code>{" "}
          in Claude Code to enable overnight synthesis.
        </p>
        <div className="flex items-center gap-3 text-xs">
          <Link
            to={`/graphs/${graphId}/canvas`}
            className="btn btn-primary text-xs"
          >
            Open scratchpad
          </Link>
          <a
            href="https://github.com/IvanLukianenko/Paper_graph#skills"
            target="_blank"
            rel="noreferrer"
            className="text-slate-600 underline hover:text-ink"
          >
            Install the skill →
          </a>
        </div>
      </article>
    );
  }

  return (
    <article
      aria-label={`Today's digest, generated ${new Date(digest.generated_at).toLocaleTimeString()}`}
      className="rounded-lg border border-slate-200 bg-white p-5 space-y-3"
    >
      <div className="flex items-center justify-between text-xs text-slate-500">
        <span>Agent · {new Date(digest.generated_at).toLocaleTimeString()}</span>
        <Link
          to={`/graphs/${graphId}/canvas`}
          className="text-slate-600 hover:text-ink hover:underline"
        >
          open scratchpad →
        </Link>
      </div>

      {digest.warning && (
        <div className="border border-amber-300 bg-amber-50 rounded p-2 text-xs text-amber-800">
          {digest.warning}
        </div>
      )}

      <div className="text-[17px] leading-[1.6] text-ink">
        <DigestProse
          content={digest.content}
          graphId={graphId}
          validPaperIds={validPaperIds}
          onCite={onCite}
        />
      </div>
    </article>
  );
}

/**
 * Render digest text with `[P-XX]` / `[<uuid>]` style citations turned into
 * clickable links. Other text is preserved with its line breaks.
 */
function DigestProse({
  content,
  graphId,
  validPaperIds,
  onCite,
}: {
  content: string;
  graphId: string;
  validPaperIds?: Set<string>;
  onCite?: (paperId: string) => void;
}) {
  const paragraphs = content.split(/\n{2,}/);
  return (
    <div className="space-y-3">
      {paragraphs.map((p, i) => (
        <p key={i} className="whitespace-pre-wrap">
          {linkifyCitations(p, graphId, validPaperIds, onCite)}
        </p>
      ))}
    </div>
  );
}

/**
 * Match either `[P-XX]` (zero-padded ID) or `[<uuid-or-id>]` and turn into a
 * link to the canvas. Keeps unmatched text as-is.
 */
function linkifyCitations(
  text: string,
  graphId: string,
  validPaperIds: Set<string> | undefined,
  onCite: ((id: string) => void) | undefined
): React.ReactNode[] {
  const re = /\[([A-Za-z0-9][A-Za-z0-9_\-]*)\]/g;
  const out: React.ReactNode[] = [];
  let last = 0;
  let m: RegExpExecArray | null;
  let key = 0;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const id = m[1];
    const known = validPaperIds === undefined || validPaperIds.has(id);
    if (known) {
      out.push(
        <Link
          key={key++}
          to={`/graphs/${graphId}/canvas?paper=${encodeURIComponent(id)}`}
          onClick={(e) => {
            if (onCite) {
              e.preventDefault();
              onCite(id);
            }
          }}
          className="text-ink underline decoration-slate-300 underline-offset-2 hover:decoration-ink"
        >
          [{id}]
        </Link>
      );
    } else {
      // Unknown citation — render as muted to flag a possible hallucination.
      out.push(
        <span
          key={key++}
          title="Citation not found in this graph"
          className="text-amber-700 underline decoration-dotted decoration-amber-400"
        >
          [{id}]
        </span>
      );
    }
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
