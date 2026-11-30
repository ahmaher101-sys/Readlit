"""Paths and persistent settings.

Everything Readlit writes lives in ONE folder:  %LOCALAPPDATA%\\Readlit
    runtime\\<version>\\   the unpacked app (created by Readlit.exe on first run)
    models\\               speech + voice models
    settings.json, readlit.log
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Readlit"
MODELS_DIR = DATA_DIR / "models"
RUNTIME_DIR = DATA_DIR / "runtime"
SETTINGS_FILE = DATA_DIR / "settings.json"
LOG_FILE = DATA_DIR / "readlit.log"

FROZEN = bool(getattr(sys, "frozen", False))
SOURCE_ROOT = Path(__file__).resolve().parent.parent
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", SOURCE_ROOT))
# The portable Readlit.exe the user launched (set by the launcher), else this interpreter.
EXE_PATH = Path(os.environ.get("READLIT_EXE") or sys.executable)

DEFAULTS: dict[str, Any] = {
    "overlay": {
        "geometry": None,  # [x, y, w, h]; None = bottom-center of primary screen
        "visible": True,
        "locked": True,
        "font_family": "Segoe UI Variable Display",
        "font_size": 28,
        "font_weight": 600,
        "text_color": "#F6F1E7",
        "outline_color": "#000000",
        "outline_width": 2.0,
        "bg_color": "#0E0F12",
        "bg_opacity": 0.55,
        "max_lines": 2,
        "align": "center",
        "anchor": "bottom",
        "accent_color": "#E9B35F",
        "clear_after": 6.0,  # seconds of silence before captions fade
    },
    "listen": {
        "mute_others": True,  # mute other Firefox tabs while captioning one video
    },
    "read": {
        "voice": "af_heart",
        "speed": 1.0,
        "auto_next": True,
        "highlight_in_page": True,
    },
    "engines": {
        "stt_threads": 4,
    },
    "ui": {
        "page": 0,
    },
}


def _migrate_old_settings() -> None:
    old_dir = Path(os.environ.get("APPDATA", Path.home())) / "Readlit"
    old = old_dir / "settings.json"
    try:
        if old.exists() and not SETTINGS_FILE.exists():
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old), SETTINGS_FILE)
        if old_dir.exists() and not any(old_dir.iterdir()):
            old_dir.rmdir()
    except OSError:
        pass


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        elif k in out:
            out[k] = v
    return out


class Settings(QObject):
    """Dict-backed settings with change notification and debounced saving."""

    changed = Signal(str, str, object)  # section, key, value

    def __init__(self, path: Path | None = None):
        super().__init__()
        if path is None:
            _migrate_old_settings()
        self.path = path or SETTINGS_FILE
        self.data = copy.deepcopy(DEFAULTS)
        self._dirty = False
        try:
            if self.path.exists():
                self.data = _merge(DEFAULTS, json.loads(self.path.read_text("utf-8")))
        except (OSError, ValueError):
            pass
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self.save)

    def get(self, section: str, key: str) -> Any:
        return self.data[section][key]

    def section(self, section: str) -> dict:
        return self.data[section]

    def set(self, section: str, key: str, value: Any) -> None:
        if self.data[section].get(key) == value:
            return
        self.data[section][key] = value
        self._dirty = True
        self.changed.emit(section, key, value)
        self._save_timer.start()

    def reset(self) -> None:
        """Back to defaults in place (widgets keep references to the section dicts)."""
        self._save_timer.stop()
        for section, values in DEFAULTS.items():
            self.data[section].clear()
            self.data[section].update(copy.deepcopy(values))
            for key, value in values.items():
                self.changed.emit(section, key, value)
        self._save_timer.stop()  # don't recreate the file until something changes
        self._dirty = False

    def save(self) -> None:
        if not self._dirty:
            return
        self._dirty = False
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2), "utf-8")
            tmp.replace(self.path)
        except OSError:
            pass
