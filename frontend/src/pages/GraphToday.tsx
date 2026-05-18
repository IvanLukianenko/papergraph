import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useGraphSyncEvents } from "../lib/graphSyncContext";
import type {
  ActivityEvent,
  Graph,
  SyncEvent,
  TodayBundleOut,
} from "../lib/types";
import { ActivityFeed } from "../components/ActivityFeed";
import { DigestCard } from "../components/DigestCard";
import { HypothesisCard } from "../components/HypothesisCard";

interface Props {
  graphId: string;
  graph: Graph;
}

/**
 * Today surface — single column. Digest first, then hypotheses, activity,
 * contested + gaps. Scannable in 5 seconds; the page becomes the team's
 * morning homepage.
 */
export default function GraphTodayPage({ graphId, graph }: Props) {
  const { user } = useAuth();
  const [bundle, setBundle] = useState<TodayBundleOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  /** Activity prepended live (paper.created/updated, comment.created, etc.). */
  const [liveEvents, setLiveEvents] = useState<ActivityEvent[]>([]);
  /** Mirrors the digest's `generated_at` so we can show "last digest HH:MM". */
  const [digestRefreshKey, setDigestRefreshKey] = useState(0);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const b = await api.getTodayBundle(graphId);
      setBundle(b);
      setLiveEvents([]);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load today");
    } finally {
      setLoading(false);
    }
  }, [graphId]);

  useEffect(() => {
    refresh();
  }, [refresh, digestRefreshKey]);

  const handleSyncEvent = useCallback(
    (e: SyncEvent) => {
      if (user && "actor_id" in e && e.actor_id === user.id) return;

      // When the scratchpad updates from outside, refetch the digest — it's
      // cheap and reliably re-extracts the latest "## Digest" block.
      if (e.type === "scratchpad.updated") {
        setDigestRefreshKey((k) => k + 1);
        return;
      }

      // Map a few sync events into activity rows for live prepend. All event
      // types we handle below carry `actor_id`; until we plumb names through
      // the sync payload, render a generic placeholder.
      const actorName = "Someone";

      if (e.type === "paper.created") {
        setLiveEvents((prev) => [
          {
            kind: "paper.created",
            at: e.paper.created_at,
            actor_id: e.actor_id,
            actor_name: actorName,
            paper_id: e.paper.id,
            paper_title: e.paper.title,
          },
          ...prev,
        ]);
      } else if (e.type === "paper.updated") {
        setLiveEvents((prev) => [
          {
            kind: "paper.updated",
            at: e.paper.updated_at,
            actor_id: e.actor_id,
            actor_name: actorName,
            paper_id: e.paper.id,
            paper_title: e.paper.title,
            fields: [],
          },
          ...prev,
        ]);
      } else if (e.type === "edge.created") {
        // Activity row needs paper titles; we fall back to "a paper" because
        // the sync event doesn't carry them. The Today fetch will replace
        // these placeholders next refresh.
        const sourceTitle = e.edge.source_id;
        const targetTitle = e.edge.target_id;
        setLiveEvents((prev) => [
          {
            kind: "edge.created",
            at: e.edge.created_at,
            actor_id: e.actor_id,
            actor_name: actorName,
            edge_id: e.edge.id,
            edge_kind: e.edge.kind,
            source_id: e.edge.source_id,
            source_title: sourceTitle,
            target_id: e.edge.target_id,
            target_title: targetTitle,
          },
          ...prev,
        ]);
      } else if (e.type === "comment.created") {
        setLiveEvents((prev) => [
          {
            kind: "comment.created",
            at: e.comment.created_at,
            actor_id: e.actor_id,
            actor_name: e.comment.author_name,
            comment_id: e.comment.id,
            paper_id: e.comment.paper_id,
            paper_title: null,
            edge_id: e.comment.edge_id,
            body: e.comment.body,
          },
          ...prev,
        ]);
      }
    },
    [user]
  );

  useGraphSyncEvents(handleSyncEvent);

  // Combined feed: live first, then server-fetched.
  const events: ActivityEvent[] = useMemo(() => {
    if (!bundle) return liveEvents;
    return [...liveEvents, ...bundle.activity.events];
  }, [bundle, liveEvents]);

  const validPaperIds = useMemo(() => {
    if (!bundle) return undefined;
    const set = new Set<string>();
    for (const ev of bundle.activity.events) {
      if (ev.kind === "paper.created" || ev.kind === "paper.updated") {
        set.add(ev.paper_id);
      } else if (ev.kind === "edge.created") {
        set.add(ev.source_id);
        set.add(ev.target_id);
      } else if (ev.kind === "comment.created" && ev.paper_id) {
        set.add(ev.paper_id);
      }
    }
    if (bundle.digest) {
      for (const id of bundle.digest.cited_paper_ids) set.add(id);
    }
    for (const c of bundle.contested) {
      set.add(c.source_id);
      set.add(c.target_id);
    }
    for (const h of bundle.hypotheses) {
      for (const id of h.paper_ids) set.add(id);
    }
    return set;
  }, [bundle]);

  if (loading && !bundle) {
    return <div className="p-8 text-slate-500">Loading today…</div>;
  }
  if (error && !bundle) {
    return (
      <div className="p-8 space-y-2">
        <p className="text-red-600 text-sm">{error}</p>
        <button onClick={refresh} className="btn btn-secondary text-xs">
          Retry
        </button>
      </div>
    );
  }
  if (!bundle) return null;

  const today = new Date(bundle.generated_at);
  const lastDigest = bundle.digest ? new Date(bundle.digest.generated_at) : null;
  const dateLabel = today.toISOString().slice(0, 10);

  return (
    <div className="max-w-3xl mx-auto px-6 py-8 space-y-8">
      <header className="text-xs text-slate-500 uppercase tracking-wider">
        Today · {dateLabel}
        {lastDigest && (
          <>
            {" · "}last digest{" "}
            {lastDigest.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
          </>
        )}
      </header>

      <DigestCard
        graphId={graph.id}
        digest={bundle.digest}
        validPaperIds={validPaperIds}
      />

      <section aria-labelledby="hypotheses-heading" className="space-y-3">
        <h2
          id="hypotheses-heading"
          className="text-[12px] uppercase tracking-wider text-slate-500"
        >
          Hypotheses
        </h2>
        {bundle.hypotheses.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-300 bg-white p-4 text-sm text-slate-600">
            No hypotheses tagged yet. Open a paper inspector and fill in{" "}
            <span className="font-medium">Connects to hypotheses</span>, or write them in
            the scratchpad.
            <div className="mt-2">
              <Link
                to={`/graphs/${graph.id}/canvas`}
                className="btn btn-primary text-xs"
              >
                Open canvas
              </Link>
            </div>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {bundle.hypotheses.map((h, i) => (
              <HypothesisCard
                key={h.canonical}
                graphId={graph.id}
                hypothesis={h}
                ordinal={i + 1}
              />
            ))}
          </div>
        )}
      </section>

      <section aria-labelledby="activity-heading" className="space-y-3">
        <div className="flex items-baseline justify-between">
          <h2
            id="activity-heading"
            className="text-[12px] uppercase tracking-wider text-slate-500"
          >
            Activity
          </h2>
          <span className="text-[11px] text-slate-400">
            last {bundle.activity.window_hours}h
          </span>
        </div>
        <ActivityFeed
          graphId={graph.id}
          events={events}
          emptyReason={bundle.activity.reason ?? null}
        />
        {/* TODO: link `/graphs/{id}/activity` once the full-history view ships. */}
        <div>
          <span
            className="text-xs text-slate-400 cursor-not-allowed"
            title="Full activity history is on the roadmap"
          >
            see all activity →
          </span>
        </div>
      </section>

      <section className="grid gap-6 sm:grid-cols-2">
        <div className="space-y-2">
          <h2 className="text-[12px] uppercase tracking-wider text-slate-500">
            Contested
          </h2>
          {bundle.contested.length === 0 ? (
            <p className="text-sm text-slate-600">
              No contradictions yet — draw a{" "}
              <span className="font-medium text-red-600">contradicts</span> edge between
              two papers to surface it here.
            </p>
          ) : (
            <ul className="space-y-1.5">
              {bundle.contested.map((c) => (
                <li key={c.edge_id} className="text-sm text-ink leading-snug">
                  <Link
                    to={`/graphs/${graph.id}/canvas?paper=${encodeURIComponent(c.source_id)}`}
                    className="underline decoration-slate-300 underline-offset-2 hover:decoration-ink"
                  >
                    {c.source_title}
                  </Link>
                  <span aria-hidden className="mx-1.5 text-red-600">
                    ↔
                  </span>
                  <Link
                    to={`/graphs/${graph.id}/canvas?paper=${encodeURIComponent(c.target_id)}`}
                    className="underline decoration-slate-300 underline-offset-2 hover:decoration-ink"
                  >
                    {c.target_title}
                  </Link>
                  <span className="ml-2 text-xs text-slate-500">{c.edge_kind}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="space-y-2">
          <h2 className="text-[12px] uppercase tracking-wider text-slate-500">Gaps</h2>
          {bundle.gaps.length === 0 ? (
            <p className="text-sm text-slate-600">Substrate is full. Nice work.</p>
          ) : (
            <ul className="space-y-1.5 text-sm text-ink leading-snug">
              {bundle.gaps.map((g, i) => (
                <li key={`${g.kind}-${i}`}>{g.label}</li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <hr className="border-slate-200" />
      <div className="text-xs text-slate-500">
        <Link
          to={`/graphs/${graph.id}/canvas`}
          className="underline decoration-slate-300 underline-offset-2 hover:decoration-ink"
        >
          open canvas →
        </Link>
      </div>
    </div>
  );
}
