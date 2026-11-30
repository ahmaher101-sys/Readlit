"""Small rotating log at %LOCALAPPDATA%\\Readlit\\readlit.log (max ~1 MB total).

Every thread's uncaught exception lands here, so a silent failure always
leaves a trace instead of "nothing happened".
"""
from __future__ import annotations

import logging
import logging.handlers
import sys
import threading

from .settings import LOG_FILE

log = logging.getLogger("readlit")


def setup() -> None:
    if log.handlers:
        return
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=512_000, backupCount=1, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(threadName)s: %(message)s"))
        log.addHandler(handler)
    except OSError:
        log.addHandler(logging.NullHandler())
    log.setLevel(logging.INFO)

    def hook(exc_type, exc, tb):
        log.error("Uncaught exception", exc_info=(exc_type, exc, tb))

    sys.excepthook = hook
    threading.excepthook = lambda args: log.error(
        "Uncaught exception in thread %s", args.thread.name if args.thread else "?",
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
