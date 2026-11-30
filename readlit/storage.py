"""Inventory of every file Readlit puts on the PC, plus delete / uninstall."""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .engines.models import KOKORO_FILES, PARTIAL_PREFIX, STT_FOLDER
from .settings import (DATA_DIR, EXE_PATH, FROZEN, LOG_FILE, MODELS_DIR, RUNTIME_DIR, SETTINGS_FILE,
                       SOURCE_ROOT)

CREATE_NO_WINDOW = 0x08000000


@dataclass
class Item:
    key: str
    title: str
    detail: str
    path: Path
    size: int
    kind: str  # model | leftover | settings | env | runtime | app
    action: str = "none"  # delete | none
    note: str = ""


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}" if n < 10 else f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def dir_size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    stack = [path]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir():
                            stack.append(Path(e.path))
                        else:
                            total += e.stat().st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


def scan() -> list[Item]:
    items: list[Item] = []

    # ── models ──
    if MODELS_DIR.exists():
        for d in sorted(MODELS_DIR.iterdir(), key=lambda p: p.name):
            size = dir_size(d)
            if d.name.startswith(PARTIAL_PREFIX):
                items.append(Item(d.name, "Unfinished download", "Left over from an interrupted download",
                                  d, size, "leftover", "delete"))
            elif d.is_dir() and d.name == STT_FOLDER:
                items.append(Item(d.name, "Speech model", "Nemotron streaming EN — live captions",
                                  d, size, "model", "delete", "Live captions need it. Re-download from Engines."))
            elif d.is_dir() and d.name.startswith("nemotron-en-"):
                items.append(Item(d.name, "Old speech model", "A latency variant from an earlier version",
                                  d, size, "leftover", "delete"))
            elif d.is_dir() and d.name == "kokoro":
                kind = "v1.0" if (d / KOKORO_FILES["fp32"]).exists() else "incomplete"
                if (d / KOKORO_FILES["int8"]).exists():
                    kind += " + unused int8 copy"
                items.append(Item(d.name, "Voice model", f"Kokoro 82M {kind} — read aloud",
                                  d, size, "model", "delete", "Read aloud needs it. Re-download from Engines."))
            else:
                items.append(Item(d.name, "Unknown " + ("file" if d.is_file() else "folder"),
                                  "Not used by this version of Readlit", d, size, "leftover", "delete"))

    # ── settings + log ──
    if SETTINGS_FILE.exists():
        items.append(Item("settings", "Settings", "Overlay position, style, voice and other choices",
                          SETTINGS_FILE, SETTINGS_FILE.stat().st_size, "settings", "delete",
                          "Deleting resets everything to defaults."))
    logs = [p for p in DATA_DIR.glob(LOG_FILE.name + "*")] if DATA_DIR.exists() else []
    if logs:
        items.append(Item("log", "Log", "What happened, in case something goes wrong (max 1 MB)",
                          LOG_FILE, sum(p.stat().st_size for p in logs), "settings", "none",
                          "Recreated while Readlit runs. Removed by Uninstall."))

    # ── unpacked app (one folder per version; older ones are leftovers) ──
    current = Path(sys.executable).resolve().parent if FROZEN else None
    if RUNTIME_DIR.exists():
        for d in sorted(RUNTIME_DIR.iterdir(), key=lambda p: p.name):
            size = dir_size(d)
            if current is not None and d.resolve() == current:
                items.append(Item(d.name, "App runtime", "Unpacked from Readlit.exe on first launch — makes later starts instant",
                                  d, size, "runtime", "none", "In use while Readlit runs. Removed by Uninstall below."))
            else:
                items.append(Item(d.name, "Old app version", "Unpacked by an earlier Readlit.exe; no longer used",
                                  d, size, "leftover", "delete"))

    # ── anything else in the data folder ──
    known = {MODELS_DIR.name, RUNTIME_DIR.name, SETTINGS_FILE.name}
    if DATA_DIR.exists():
        for f in DATA_DIR.iterdir():
            if f.name not in known and not f.name.startswith(LOG_FILE.name) and not f.name.endswith(".tmp"):
                items.append(Item(f.name, "Unknown " + ("folder" if f.is_dir() else "file"),
                                  "Not used by this version of Readlit", f, dir_size(f), "leftover", "delete"))

    # ── the portable exe itself ──
    exe = portable_exe()
    if exe is not None:
        items.append(Item("exe", "Readlit.exe", "The portable app — move it anywhere",
                          exe, exe.stat().st_size, "app", "none",
                          "Delete it yourself, or tick the option under Uninstall."))
    elif not FROZEN:
        venv = SOURCE_ROOT / ".venv"
        if venv.exists():
            items.append(Item("venv", "Development environment", "Python packages used when running from source",
                              venv, dir_size(venv), "env", "none", "In use while Readlit runs."))
    return items


def delete(item: Item) -> str | None:
    """Delete one item. Returns an error message, or None on success."""
    try:
        if item.action != "delete":
            return "This item can't be deleted from inside the app."
        if item.path.is_dir():
            shutil.rmtree(item.path)
        else:
            item.path.unlink(missing_ok=True)
        for d in (MODELS_DIR, DATA_DIR):  # don't leave empty folders behind
            if d.exists() and not any(d.iterdir()):
                d.rmdir()
        return None
    except OSError as exc:
        return f"{exc.strerror or exc} — close anything using it and try again."


def portable_exe() -> Path | None:
    return EXE_PATH if FROZEN and os.environ.get("READLIT_EXE") and EXE_PATH.exists() else None


def uninstall_targets(include_exe: bool) -> list[Path]:
    targets = [DATA_DIR]
    exe = portable_exe()
    if include_exe and exe is not None:
        targets.append(exe)
    return targets


def launch_uninstaller(pid: int, targets: list[Path]) -> None:
    """Start a hidden PowerShell that waits for Readlit to exit, then deletes targets."""
    quoted = ",".join("'" + str(t).replace("'", "''") + "'" for t in targets)
    script = f"""
$ErrorActionPreference = 'SilentlyContinue'
while (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ Start-Sleep -Milliseconds 300 }}
Start-Sleep -Milliseconds 600
$targets = @({quoted})
for ($try = 0; $try -lt 6; $try++) {{
  foreach ($p in $targets) {{
    if (Test-Path -LiteralPath $p) {{ Remove-Item -LiteralPath $p -Recurse -Force -Confirm:$false }}
  }}
  if (-not ($targets | Where-Object {{ Test-Path -LiteralPath $_ }})) {{ break }}
  Start-Sleep -Seconds 1
}}
$left = @($targets | Where-Object {{ Test-Path -LiteralPath $_ }})
Add-Type -AssemblyName System.Windows.Forms
if ($left.Count -eq 0) {{
  [System.Windows.Forms.MessageBox]::Show("Readlit was removed from this PC.`n`nIf you kept Readlit.exe, running it again sets everything up from scratch.", 'Readlit uninstalled') | Out-Null
}} else {{
  [System.Windows.Forms.MessageBox]::Show("Some items could not be removed:`n" + ($left -join "`n"), 'Readlit') | Out-Null
}}
"""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-EncodedCommand", encoded],
        creationflags=CREATE_NO_WINDOW | 0x00000008,  # DETACHED_PROCESS
        close_fds=True,
    )
