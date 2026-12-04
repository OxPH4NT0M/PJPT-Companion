"""Pushes live events to every open browser tab over a WebSocket."""
from __future__ import annotations

import asyncio
import json
from typing import Any

from starlette.websockets import WebSocket, WebSocketDisconnect


class Hub:
    def __init__(self) -> None:
        self._queues: dict[WebSocket, asyncio.Queue[str]] = {}
        self.loop: asyncio.AbstractEventLoop | None = None

    async def serve(self, ws: WebSocket) -> None:
        """Keep one client connected; each client has its own ordered queue."""
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=10000)
        self._queues[ws] = queue
        sender = asyncio.create_task(self._sender(ws, queue))
        try:
            while True:
                await ws.receive_text()
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            self._queues.pop(ws, None)
            sender.cancel()

    @staticmethod
    async def _sender(ws: WebSocket, queue: asyncio.Queue[str]) -> None:
        try:
            while True:
                await ws.send_text(await queue.get())
        except Exception:
            return

    def publish(self, message: dict[str, Any]) -> None:
        """Queue a message for every client. Safe to call from any thread."""
        loop = self.loop
        if loop is None or not self._queues:
            return
        data = json.dumps(message, default=str)

        def deliver() -> None:
            for queue in list(self._queues.values()):
                try:
                    queue.put_nowait(data)
                except asyncio.QueueFull:
                    pass

        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            deliver()
        elif not loop.is_closed():
            loop.call_soon_threadsafe(deliver)
