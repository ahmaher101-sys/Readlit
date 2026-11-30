"""Local WebSocket server the Firefox extension connects to.

Only extension origins (moz-extension:// / chrome-extension://) are accepted,
so ordinary web pages can't talk to Readlit over localhost.
"""
from __future__ import annotations

import asyncio
import json
import threading
from typing import Callable

import numpy as np
from PySide6.QtCore import QObject, Signal

PORT = 47811
ALLOWED_ORIGIN_PREFIXES = ("moz-extension://", "chrome-extension://")


class Bridge(QObject):
    connectedChanged = Signal(bool)
    mediaList = Signal(list)
    pageText = Signal(dict)
    captions = Signal(dict)
    captureState = Signal(dict)
    tabsList = Signal(list)
    message = Signal(dict)
    error = Signal(str)

    def __init__(self, port: int = PORT):
        super().__init__()
        self.port = port
        self._clients: set = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread = threading.Thread(target=self._run, name="readlit-bridge", daemon=True)
        # Called from the bridge thread with float32 mono 16 kHz audio.
        self.audio_sink: Callable[[np.ndarray], None] | None = None
        self.client_info: dict = {}

    @property
    def connected(self) -> bool:
        return bool(self._clients)

    def start(self) -> None:
        self._thread.start()

    def _run(self) -> None:
        try:
            from websockets.asyncio.server import serve
        except ImportError as exc:  # pragma: no cover
            self.error.emit(f"websockets not installed: {exc}")
            return

        async def main():
            self._loop = asyncio.get_running_loop()
            try:
                async with serve(self._handler, "127.0.0.1", self.port, max_size=8 * 1024 * 1024,
                                 process_request=self._check_origin):
                    await asyncio.Future()
            except OSError as exc:
                self.error.emit(f"Bridge port {self.port} unavailable: {exc}")

        asyncio.run(main())

    def _check_origin(self, connection, request):
        origin = request.headers.get("Origin", "")
        if not origin.startswith(ALLOWED_ORIGIN_PREFIXES):
            return connection.respond(403, "Forbidden origin\n")
        return None

    async def _handler(self, ws):
        self._clients.add(ws)
        self.connectedChanged.emit(True)
        try:
            async for raw in ws:
                if isinstance(raw, (bytes, bytearray)):
                    if self.audio_sink is not None and len(raw) >= 4:
                        self.audio_sink(np.frombuffer(raw, dtype=np.float32).copy())
                    continue
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                self._dispatch(msg)
        except Exception:  # connection dropped
            pass
        finally:
            self._clients.discard(ws)
            self.connectedChanged.emit(bool(self._clients))

    def _dispatch(self, msg: dict) -> None:
        t = msg.get("type")
        if t == "hello":
            self.client_info = msg
        elif t == "media_list":
            self.mediaList.emit(msg.get("items", []))
        elif t == "page_text":
            self.pageText.emit(msg)
        elif t == "captions":
            self.captions.emit(msg)
        elif t == "capture_state":
            self.captureState.emit(msg)
        elif t == "tabs":
            self.tabsList.emit(msg.get("items", []))
        self.message.emit(msg)

    def send(self, msg: dict) -> None:
        if not self._loop or not self._clients:
            return
        data = json.dumps(msg)

        async def _send():
            for ws in list(self._clients):
                try:
                    await ws.send(data)
                except Exception:
                    pass

        asyncio.run_coroutine_threadsafe(_send(), self._loop)
