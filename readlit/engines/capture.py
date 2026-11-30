"""Per-process audio capture (WASAPI process loopback).

Readlit listens to what the browser *outputs*, so the video keeps playing
normally and nothing inside the page is touched. proc-tap's native extension
is used directly (its Python wrapper drags in scipy, ~100 MB, only for a rare
int16 fallback that our own resampler handles).
"""
from __future__ import annotations

import threading
import time
from typing import Callable

import numpy as np

from .. import win32
from ..log import log
from .stt import Resampler

BROWSERS = {"firefox.exe": "Firefox", "chrome.exe": "Chrome", "msedge.exe": "Edge",
            "brave.exe": "Brave", "opera.exe": "Opera"}


def running_browsers() -> list[tuple[str, int]]:
    """(display name, root pid) for each running browser."""
    out = []
    for exe, name in BROWSERS.items():
        pids = win32.find_app_pids(exe)
        if pids:
            out.append((name, pids[0]))
    return out


def browser_pid(name: str = "Firefox") -> int | None:
    for n, pid in running_browsers():
        if n == name:
            return pid
    return None


class AppAudioCapture:
    """Captures everything one app plays, including its child processes
    (INCLUDE_TARGET_PROCESS_TREE), so the browser's root process covers every tab."""

    def __init__(self, pid: int, sink: Callable[[np.ndarray], None]):
        from proctap._native import ProcessLoopback  # optional dependency

        self.pid = pid
        self.sink = sink
        self.native = ProcessLoopback(pid)
        fmt = self.native.get_format()
        log.info("capture pid=%s format=%s", pid, fmt)
        bits = int(fmt.get("bits_per_sample", 32))
        self._dtype = np.int16 if bits == 16 else np.float32
        self._resampler = Resampler(int(fmt.get("sample_rate", 48000)), int(fmt.get("channels", 2)))
        self._running = False
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self.native.start()
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="readlit-capture", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while self._running:
            try:
                data = self.native.read()
            except Exception:
                log.exception("capture read failed")
                data = None
            if not data:
                time.sleep(0.005)
                continue
            samples = np.frombuffer(data, dtype=self._dtype)
            if self._dtype is np.int16:
                samples = samples.astype(np.float32) / 32768.0
            out = self._resampler(samples)
            if len(out):
                self.sink(out)

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=1)
        try:
            self.native.stop()
        except Exception:
            pass
