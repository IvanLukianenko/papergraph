"""In-process WebSocket fan-out for graph collaboration.

Single backend container today; swap with Redis pub/sub when we scale to
multiple replicas (interface stays the same).
"""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import WebSocket


class Broadcaster:
    def __init__(self) -> None:
        self._subs: dict[str, set[WebSocket]] = {}
        self._lock = asyncio.Lock()

    async def subscribe(self, graph_id: str, ws: WebSocket) -> None:
        async with self._lock:
            self._subs.setdefault(graph_id, set()).add(ws)

    async def unsubscribe(self, graph_id: str, ws: WebSocket) -> None:
        async with self._lock:
            subs = self._subs.get(graph_id)
            if not subs:
                return
            subs.discard(ws)
            if not subs:
                self._subs.pop(graph_id, None)

    async def publish(self, graph_id: str, event: dict[str, Any]) -> None:
        async with self._lock:
            targets = list(self._subs.get(graph_id, set()))
        if not targets:
            return
        await asyncio.gather(
            *(self._safe_send(ws, event) for ws in targets),
            return_exceptions=True,
        )

    async def _safe_send(self, ws: WebSocket, event: dict[str, Any]) -> None:
        try:
            await ws.send_json(event)
        except Exception:
            # Connection probably dead; cleanup happens on disconnect.
            pass

    def subscriber_count(self, graph_id: str) -> int:
        return len(self._subs.get(graph_id, set()))


broadcaster = Broadcaster()
