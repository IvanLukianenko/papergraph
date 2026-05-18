import type { ConnectionStatus } from "../lib/sync";
import type { PresenceActor } from "../lib/types";

interface Props {
  status: ConnectionStatus;
  presence: PresenceActor[];
}

const STATUS_DOT: Record<ConnectionStatus, string> = {
  connecting: "bg-amber-400",
  connected: "bg-emerald-500",
  disconnected: "bg-slate-300",
};

const STATUS_LABEL: Record<ConnectionStatus, string> = {
  connecting: "Connecting…",
  connected: "Live",
  disconnected: "Offline",
};

function initials(name: string): string {
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? "")
    .join("");
}

function ActorPill({ actor }: { actor: PresenceActor }) {
  const isAgent = actor.kind === "agent";
  return (
    <span
      title={`${actor.display_name}${isAgent ? " (agent)" : ""}`}
      className={`h-5 w-5 rounded-full text-white text-[9px] flex items-center justify-center border border-white ${
        isAgent ? "bg-violet-600" : "bg-ink"
      }`}
    >
      {isAgent ? "🤖" : initials(actor.display_name) || "?"}
    </span>
  );
}

export function PresenceIndicator({ status, presence }: Props) {
  return (
    <div className="card px-2 py-1 flex items-center gap-2 pointer-events-auto text-xs">
      <span className={`inline-block h-2 w-2 rounded-full ${STATUS_DOT[status]}`} />
      <span className="text-slate-500">{STATUS_LABEL[status]}</span>
      {presence.length > 0 && (
        <div className="flex -space-x-1.5 ml-1">
          {presence.slice(0, 5).map((a) => (
            <ActorPill key={a.id} actor={a} />
          ))}
          {presence.length > 5 && (
            <span className="h-5 w-5 rounded-full bg-slate-200 text-[9px] flex items-center justify-center border border-white">
              +{presence.length - 5}
            </span>
          )}
        </div>
      )}
    </div>
  );
}
