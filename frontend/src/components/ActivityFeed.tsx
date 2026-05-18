import { Link } from "react-router-dom";
import type { ActivityEvent } from "../lib/types";

interface Props {
  graphId: string;
  events: ActivityEvent[];
  /** When the backend sets `reason: "no_activity_in_window"`, fall through to this. */
  emptyReason?: string | null;
}

/**
 * The 24h activity feed for the Today surface.
 *
 * Renders as `<ol role="feed">` with `divide-y divide-slate-200` rows. No card
 * decoration — the wireframe explicitly says list rows here, not cards.
 *
 * Each row is ≥44px tall (touch-target minimum) and links the paper to the
 * canvas inspector when relevant.
 */
export function ActivityFeed({ graphId, events, emptyReason }: Props) {
  if (events.length === 0) {
    return (
      <p className="text-sm text-slate-500">
        Quiet last 24h. Add a paper or open one to see it here.
        {emptyReason ? <span className="ml-1 text-slate-400">({emptyReason})</span> : null}
      </p>
    );
  }
  return (
    <ol role="feed" aria-label="Recent activity, last 24 hours" className="divide-y divide-slate-200">
      {events.map((e, i) => (
        <li key={`${e.kind}-${i}-${e.at}`} className="py-2.5 min-h-[44px]">
          <ActivityRow graphId={graphId} event={e} />
        </li>
      ))}
    </ol>
  );
}

function ActivityRow({
  graphId,
  event,
}: {
  graphId: string;
  event: ActivityEvent;
}) {
  switch (event.kind) {
    case "paper.created":
      return (
        <p className="text-sm text-ink leading-snug">
          <span className="font-medium">{event.actor_name}</span> added{" "}
          <PaperLink graphId={graphId} id={event.paper_id} title={event.paper_title} />
          <RelTime at={event.at} />
        </p>
      );
    case "paper.updated":
      return (
        <p className="text-sm text-ink leading-snug">
          <span className="font-medium">{event.actor_name}</span>{" "}
          {fieldsLabel(event.fields)} on{" "}
          <PaperLink graphId={graphId} id={event.paper_id} title={event.paper_title} />
          <RelTime at={event.at} />
        </p>
      );
    case "edge.created":
      return (
        <p className="text-sm text-ink leading-snug">
          <span className="font-medium">{event.actor_name}</span> drew{" "}
          <span className="text-slate-600">{event.edge_kind}</span> between{" "}
          <PaperLink
            graphId={graphId}
            id={event.source_id}
            title={event.source_title}
          />{" "}
          and{" "}
          <PaperLink
            graphId={graphId}
            id={event.target_id}
            title={event.target_title}
          />
          <RelTime at={event.at} />
        </p>
      );
    case "comment.created":
      return (
        <p className="text-sm text-ink leading-snug">
          <span className="font-medium">{event.actor_name}</span> commented
          {event.paper_id && event.paper_title ? (
            <>
              {" "}on{" "}
              <PaperLink graphId={graphId} id={event.paper_id} title={event.paper_title} />
            </>
          ) : null}
          {": "}
          <span className="text-slate-600 italic line-clamp-1">{event.body}</span>
          <RelTime at={event.at} />
        </p>
      );
  }
}

function PaperLink({
  graphId,
  id,
  title,
}: {
  graphId: string;
  id: string;
  title: string;
}) {
  return (
    <Link
      to={`/graphs/${graphId}/canvas?paper=${encodeURIComponent(id)}`}
      className="underline decoration-slate-300 underline-offset-2 hover:decoration-ink"
    >
      {title}
    </Link>
  );
}

function RelTime({ at }: { at: string }) {
  return (
    <span className="ml-2 text-xs text-slate-500" title={new Date(at).toLocaleString()}>
      {formatRelative(at)}
    </span>
  );
}

function formatRelative(iso: string): string {
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return "";
  const diff = Date.now() - t;
  const min = Math.round(diff / 60_000);
  if (min < 1) return "just now";
  if (min < 60) return `${min}m ago`;
  const h = Math.round(min / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.round(h / 24);
  return `${d}d ago`;
}

function fieldsLabel(fields: string[]): string {
  if (fields.length === 0) return "edited";
  const known: Record<string, string> = {
    notes: "noted",
    tags: "tagged",
    title: "renamed",
    methodology_summary: "filled methodology on",
    result_quotes: "added a quote to",
    connects_to_hypotheses: "linked hypotheses on",
  };
  if (fields.length === 1) {
    return known[fields[0]] ?? `edited ${fields[0]} on`;
  }
  return `edited ${fields.join(", ")} on`;
}
