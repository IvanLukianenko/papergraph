import { Link } from "react-router-dom";
import type { AggregatedHypothesis } from "../lib/types";

interface Props {
  graphId: string;
  hypothesis: AggregatedHypothesis;
  /** 1-based ordinal — e.g. "H1", "H2" used as the card title. */
  ordinal: number;
}

/**
 * One aggregated hypothesis card.
 *
 * Title is `H{ordinal}`; body is the hypothesis text (truncated at three
 * lines); footer counts supports/refutes and offers a link to the canvas
 * filtered to papers connected to this hypothesis.
 */
export function HypothesisCard({ graphId, hypothesis, ordinal }: Props) {
  const supports = hypothesis.counts.supports ?? 0;
  const refutes = hypothesis.counts.refutes ?? 0;
  const tests = hypothesis.counts.tests ?? 0;
  const introduces = hypothesis.counts.introduces ?? 0;
  const extendsCount = hypothesis.counts.extends ?? 0;
  const totalEvidence = supports + refutes + tests + introduces + extendsCount;
  const refuted = refutes > 0;

  const ariaLabel = `Hypothesis ${ordinal}: ${hypothesis.label}, ${supports} supports, ${refutes} refutes`;

  return (
    <article
      aria-label={ariaLabel}
      className="rounded-lg border border-slate-200 bg-white p-4 min-h-[44px] flex flex-col gap-2"
    >
      <header className="flex items-center justify-between text-xs">
        <span className="font-semibold text-ink">H{ordinal}</span>
        {totalEvidence === 0 && (
          <span className="text-slate-400">no evidence yet</span>
        )}
      </header>
      <p className="text-sm text-ink leading-snug line-clamp-3">{hypothesis.label}</p>
      <footer className="flex items-center justify-between text-xs">
        <div className="flex items-center gap-2 text-slate-600">
          <span>{supports} supports</span>
          <span aria-hidden className="text-slate-300">
            ·
          </span>
          <span className={refuted ? "text-red-600 font-medium" : "text-slate-600"}>
            {refutes} refutes
          </span>
          {refuted && (
            <span
              aria-hidden
              className="ml-1 inline-flex items-center justify-center rounded-full bg-red-50 text-red-600 border border-red-200 text-[10px] h-4 px-1.5"
              title="At least one refutation"
            >
              ⚠
            </span>
          )}
        </div>
        <Link
          to={`/graphs/${graphId}/canvas?hypothesis=${encodeURIComponent(hypothesis.canonical)}`}
          className="text-slate-600 hover:text-ink hover:underline"
        >
          filter graph →
        </Link>
      </footer>
    </article>
  );
}
