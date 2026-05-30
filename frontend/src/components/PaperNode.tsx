import { Handle, Position, type NodeProps } from "@xyflow/react";
import type { CSSProperties } from "react";
import type { Paper, PublicPaper } from "../lib/types";

export interface PaperNodeData {
  /** Either an authenticated `Paper` or a public-share `PublicPaper`.
   *  PaperNode only reads fields present on both. */
  paper: Paper | PublicPaper;
  /** Incoming `cites` edges from other papers in the same graph. */
  citesIn?: number;
  /** Max incoming `cites` count across the graph (for relative scaling). */
  citesInMax?: number;
  /** Hover state mirrored from the timeline strip. */
  hovered?: boolean;
  /** Inside the timeline brush selection. */
  brushed?: boolean;
  /** A brush is active and this paper is outside it. */
  dimmed?: boolean;
  [key: string]: unknown;
}

export function PaperNode({ data, selected }: NodeProps) {
  const d = data as PaperNodeData;
  const paper = d.paper;
  const citesIn = d.citesIn ?? 0;
  const citesInMax = d.citesInMax ?? 0;
  const accent = paper.color || "#0f172a";

  // Highlight only when there's a meaningful spread (≥2 citations on the
  // top paper). One stray cites edge shouldn't make a node look fundamental.
  const isFundamental = citesIn >= 2 && citesInMax >= 2;
  const prominence = citesInMax > 0 ? citesIn / citesInMax : 0;

  const style: CSSProperties & { ["--prominence"]?: string } = {
    borderTopColor: accent,
    borderTopWidth: 3,
    "--prominence": prominence.toFixed(2),
  };

  const classes = [
    "react-flow__node-paper",
    selected ? "selected" : "",
    isFundamental ? "fundamental" : "",
    d.hovered ? "tl-hovered" : "",
    d.brushed ? "tl-brushed" : "",
    d.dimmed ? "tl-dimmed" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={classes} style={style}>
      <Handle type="target" position={Position.Top} />
      <div className="flex items-start justify-between gap-1.5">
        <div className="font-medium text-[12px] leading-snug line-clamp-3 flex-1 min-w-0">
          {paper.title}
        </div>
        {citesIn >= 1 && (
          <span
            title={`Cited by ${citesIn} ${citesIn === 1 ? "paper" : "papers"} in this graph`}
            className={`shrink-0 inline-flex items-center gap-0.5 rounded-full border px-1.5 py-[1px] text-[10px] font-semibold leading-none ${
              isFundamental
                ? "bg-amber-100 text-amber-800 border-amber-300"
                : "bg-slate-100 text-slate-600 border-slate-300"
            }`}
          >
            <span aria-hidden>★</span>
            {citesIn}
          </span>
        )}
      </div>
      <div className="text-[10px] text-slate-500 mt-1 line-clamp-1">
        {(paper.authors ?? []).slice(0, 3).join(", ")}
        {paper.year ? ` · ${paper.year}` : ""}
      </div>
      {paper.tags && paper.tags.length > 0 && (
        <div className="flex flex-wrap gap-1 mt-1">
          {paper.tags.slice(0, 3).map((t) => (
            <span
              key={t}
              className="text-[9px] bg-slate-100 text-slate-600 rounded px-1 py-[1px]"
            >
              {t}
            </span>
          ))}
        </div>
      )}
      <Handle type="source" position={Position.Bottom} />
    </div>
  );
}
