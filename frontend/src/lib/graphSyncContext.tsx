import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  type ReactNode,
} from "react";
import type { ConnectionStatus } from "./sync";
import { useGraphSync } from "./sync";
import type { PresenceActor, SyncEvent } from "./types";

interface GraphSyncContextValue {
  status: ConnectionStatus;
  presence: PresenceActor[];
  /**
   * Subscribe to sync events. Returns an unsubscribe callback. Multiple pages
   * can subscribe; the context fans out the underlying single WebSocket.
   */
  subscribe: (handler: (e: SyncEvent) => void) => () => void;
}

const GraphSyncContext = createContext<GraphSyncContextValue | null>(null);

export function GraphSyncProvider({
  graphId,
  children,
}: {
  graphId: string;
  children: ReactNode;
}) {
  // Identity-stable Set so adding/removing handlers doesn't re-fire the WS.
  const handlersRef = useRef<Set<(e: SyncEvent) => void>>(new Set());

  const onEvent = useCallback((e: SyncEvent) => {
    for (const h of handlersRef.current) {
      try {
        h(e);
      } catch {
        // A misbehaving subscriber shouldn't break the others.
      }
    }
  }, []);

  const { status, presence } = useGraphSync(graphId, onEvent);

  // Identity-stable across renders — only reads/writes the stable handlersRef.
  const subscribe = useCallback((handler: (e: SyncEvent) => void) => {
    handlersRef.current.add(handler);
    return () => {
      handlersRef.current.delete(handler);
    };
  }, []);

  // Produce a NEW value reference whenever status/presence change so React
  // Context's Object.is comparison detects the change and notifies consumers.
  const value = useMemo<GraphSyncContextValue>(
    () => ({ status, presence, subscribe }),
    [status, presence, subscribe],
  );

  return (
    <GraphSyncContext.Provider value={value}>{children}</GraphSyncContext.Provider>
  );
}

/** Read connection status + presence. */
export function useGraphSyncStatus(): {
  status: ConnectionStatus;
  presence: PresenceActor[];
} {
  const ctx = useContext(GraphSyncContext);
  if (!ctx) throw new Error("useGraphSyncStatus must be used inside GraphSyncProvider");
  return { status: ctx.status, presence: ctx.presence };
}

/** Subscribe to sync events for the lifetime of the calling component. */
export function useGraphSyncEvents(handler: (e: SyncEvent) => void) {
  const ctx = useContext(GraphSyncContext);
  if (!ctx) throw new Error("useGraphSyncEvents must be used inside GraphSyncProvider");
  // Wrap in a ref so the subscription doesn't re-fire if the caller passes a
  // fresh function on each render.
  const handlerRef = useRef(handler);
  handlerRef.current = handler;
  useEffect(() => {
    const unsubscribe = ctx.subscribe((e) => handlerRef.current(e));
    return unsubscribe;
    // Subscribe identity is stable by design (memoized inside the provider);
    // depending on the whole `ctx` would tear down the subscription on every
    // presence tick and risk dropping events during the swap.
  }, [ctx.subscribe]);
}
