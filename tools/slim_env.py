"""Trim the Python environment down to what Readlit actually loads.

PySide6-Essentials still ships Qt Quick/QML, Designer, translations, dev
headers and command-line tools. Readlit only uses QtCore, QtGui and QtWidgets.

Instead of guessing, this script reads the DLL import tables of the modules
and Qt plugins Readlit uses, follows them transitively, and removes every Qt
DLL / Python extension that nothing in that set needs.

Usage:   uv run python tools/slim_env.py          (delete)
         uv run python tools/slim_env.py --dry    (just list)
Undo:    uv sync --reinstall-package pyside6-essentials
"""
from __future__ import annotations

import shutil
import struct
import sys
import sysconfig
from pathlib import Path

USED_MODULES = ["QtCore", "QtGui", "QtWidgets"]
USED_PLUGIN_DIRS = ["platforms", "styles", "imageformats", "iconengines", "platforminputcontexts", "generic"]
VC_RUNTIME = ("msvcp140", "vcruntime140", "concrt140", "vccorlib140", "vcomp140")  # always kept (~2 MB)
REMOVE_DIRS = ["translations", "qml", "metatypes", "typesystems", "include", "glue", "scripts", "doc"]
# Test suites and build/conversion helpers in other packages, never imported at runtime.
SITE_DIRS = [
    # numpy/f2py stays: scipy does `from numpy import *`, which touches it.
    "numpy/*/tests", "numpy/_core/tests", "numpy/_pyinstaller",
    "scipy/*/tests", "scipy/*/*/tests", "scipy/*/*/*/tests",
    "onnxruntime/transformers", "onnxruntime/quantization", "onnxruntime/tools",
]
# espeak-ng pronunciation dictionaries: Readlit's Kokoro voices are English only.
KEEP_ESPEAK_DICTS = {"en_dict"}


# ── PE import reader ──────────────────────────────────────────────────────
def pe_imports(path: Path) -> set[str]:
    """Names of DLLs a PE file imports (normal + delay-load), lower-cased."""
    data = path.read_bytes()
    u16 = lambda o: struct.unpack_from("<H", data, o)[0]  # noqa: E731
    u32 = lambda o: struct.unpack_from("<I", data, o)[0]  # noqa: E731
    pe = u32(0x3C)
    if data[pe:pe + 4] != b"PE\0\0":
        return set()
    coff = pe + 4
    n_sections, opt_size = u16(coff + 2), u16(coff + 16)
    opt = coff + 20
    dirs = opt + (96 if u16(opt) == 0x10B else 112)
    sections = [
        (u32(s + 12), max(u32(s + 8), u32(s + 16)), u32(s + 20))
        for s in (opt + opt_size + 40 * i for i in range(n_sections))
    ]

    def off(rva: int) -> int | None:
        for va, size, raw in sections:
            if va <= rva < va + size:
                return rva - va + raw
        return None

    def cstr(rva: int) -> str:
        o = off(rva)
        if o is None:
            return ""
        return data[o:data.index(b"\0", o)].decode("ascii", "ignore").lower()

    names: set[str] = set()
    for index, stride, name_at in ((1, 20, 12), (13, 32, 4)):  # import table, delay-import table
        rva = u32(dirs + 8 * index)
        o = off(rva) if rva else None
        while o is not None and o + stride <= len(data):
            if not any(data[o:o + stride]):
                break
            name_rva = u32(o + name_at)
            if name_rva:
                names.add(cstr(name_rva))
            o += stride
    return names


def closure(roots: list[Path], search: list[Path]) -> set[Path]:
    index: dict[str, Path] = {}
    for d in search:  # earlier folders win when two ship the same DLL name
        for f in d.glob("*.dll"):
            index.setdefault(f.name.lower(), f)
    keep: set[Path] = set()
    todo = list(roots)
    while todo:
        f = todo.pop()
        if f in keep:
            continue
        keep.add(f)
        for dep in pe_imports(f):
            if dep in index and index[dep] not in keep:
                todo.append(index[dep])
    return keep


def size_of(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def main() -> int:
    dry = "--dry" in sys.argv
    site = Path(sysconfig.get_paths()["purelib"])
    pyside = site / "PySide6"
    shiboken = site / "shiboken6"
    if not pyside.exists():
        print("PySide6 not found in", site)
        return 1

    roots = [pyside / f"{m}.pyd" for m in USED_MODULES]
    for d in USED_PLUGIN_DIRS:
        roots += list((pyside / "plugins" / d).glob("*.dll"))
    keep = closure([r for r in roots if r.exists()], [pyside, shiboken])

    targets: list[Path] = [pyside / d for d in REMOVE_DIRS if (pyside / d).exists()]
    plugins = pyside / "plugins"
    targets += [d for d in plugins.iterdir() if d.is_dir() and d.name not in USED_PLUGIN_DIRS]
    used_stems = set(USED_MODULES)
    for f in pyside.iterdir():
        if not f.is_file():
            continue
        suffix = f.suffix.lower()
        if suffix in (".exe", ".lib"):
            targets.append(f)
        elif suffix == ".dll" and f not in keep and not f.name.lower().startswith(VC_RUNTIME):
            targets.append(f)
        elif suffix in (".pyd", ".pyi") and f.stem.startswith("Qt") and f.stem not in used_stems:
            targets.append(f)
    for pattern in SITE_DIRS:
        targets += [p for p in site.glob(pattern) if p.is_dir()]
    espeak = site / "espeakng_loader"
    if espeak.exists():
        targets += [f for f in espeak.rglob("*_dict") if f.is_file() and f.name not in KEEP_ESPEAK_DICTS]

    targets = list(dict.fromkeys(targets))
    total = 0
    for t in targets:
        n = size_of(t)
        total += n
        print(f"{'would remove' if dry else 'removing'}  {n / 1e6:7.1f} MB  {t.relative_to(site)}")
        if not dry:
            if t.is_dir():
                shutil.rmtree(t, ignore_errors=True)
            else:
                t.unlink(missing_ok=True)
    print(f"\nKeeping {len(keep)} DLLs: {', '.join(sorted(k.name for k in keep if k.parent == pyside))}")
    print(f"{'Would free' if dry else 'Freed'} {total / 1e6:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
