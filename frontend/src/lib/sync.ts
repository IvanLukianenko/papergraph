import { useEffect, useRef, useState } from "react";
import { getToken } from "./api";
import type { PresenceActor, SyncEvent } from "./types";

export type ConnectionStatus = "connecting" | "connected" | "disconnected";

interface UseGraphSyncResult {
  status: ConnectionStatus;
  presence: PresenceActor[];
}

function wsUrl(graphId: string, token: string) {
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${window.location.host}/api/graphs/${graphId}/ws?token=${encodeURIComponent(
    token
  )}`;
}

/**
 * Subscribe to a graph's collaboration channel. Reconnects with exponential
 * backoff (1s → 2s → 4s, capped at 15s) until the component unmounts.
 */
export function useGraphSync(
  graphId: string | undefined,
  onEvent: (e: SyncEvent) => void
): UseGraphSyncResult {
  const [status, setStatus] = useState<ConnectionStatus>("disconnected");
  const [presence, setPresence] = useState<PresenceActor[]>([]);
  const handlerRef = useRef(onEvent);
  handlerRef.current = onEvent;

  useEffect(() => {
    if (!graphId) return;
    const token = getToken();
    if (!token) return;

    let attempt = 0;
    let cancelled = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;

    const open = () => {
      if (cancelled) return;
      setStatus("connecting");
      ws = new WebSocket(wsUrl(graphId, token));

      ws.onopen = () => {
        attempt = 0;
        setStatus("connected");
      };

      ws.onmessage = (msg) => {
        try {
          const event = JSON.parse(msg.data) as SyncEvent;
          if (event.type === "presence.joined") {
            setPresence((prev) =>
              prev.some((a) => a.id === event.actor.id) ? prev : [...prev, event.actor]
            );
          } else if (event.type === "presence.left") {
            setPresence((prev) => prev.filter((a) => a.id !== event.actor.id));
          }
          handlerRef.current(event);
        } catch {
          /* ignore malformed */
        }
      };

      ws.onclose = () => {
        if (cancelled) return;
        setStatus("disconnected");
        setPresence([]);
        const delay = Math.min(15000, 1000 * 2 ** attempt);
        attempt += 1;
        reconnectTimer = window.setTimeout(open, delay);
      };

      ws.onerror = () => {
        // close handler will trigger reconnect
        ws?.close();
      };
    };

    open();

    return () => {
      cancelled = true;
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      if (ws && ws.readyState !== WebSocket.CLOSED) ws.close(1000, "unmount");
    };
  }, [graphId]);

  return { status, presence };
}
