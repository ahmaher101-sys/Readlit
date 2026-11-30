"""Model catalog, install status, and a compact background downloader.

Compactness rules:
* archives are extracted while they stream in — the .tar.bz2 never hits disk,
  only the 4 files we need are written;
* partial downloads live in a ".partial-*" folder that is removed on failure;
* only one variant of each model is kept: installing another variant deletes
  the previous one.
"""
from __future__ import annotations

import importlib.util
import shutil
import tarfile
import threading
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from ..settings import MODELS_DIR

SHERPA_BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
KOKORO_BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/"
PARTIAL_PREFIX = ".partial-"


@dataclass
class ModelSpec:
    key: str
    title: str
    blurb: str
    package: str  # python module that must be importable
    size_label: str
    folder: str
    files: list[str]
    downloads: list[tuple[str, str]] = field(default_factory=list)  # (url, kind) kind: file|tar.bz2
    family: str = ""  # variants of one family replace each other
    siblings: list[str] = field(default_factory=list)  # files of other variants sharing the folder

    @property
    def path(self) -> Path:
        return MODELS_DIR / self.folder

    def package_ok(self) -> bool:
        try:
            return importlib.util.find_spec(self.package) is not None
        except (ImportError, ValueError):
            return False

    def installed(self) -> bool:
        return all((self.path / f).exists() for f in self.files)


STT_FOLDER = "nemotron-en-560ms"


def stt_spec() -> ModelSpec:
    # One model, one download: the 560 ms streaming variant. Tested word-perfect on
    # real captured audio, ~7x faster than real time on a Ryzen 7 7700, and text
    # appears about half a second after it's spoken.
    name = "sherpa-onnx-nemotron-speech-streaming-en-0.6b-560ms-int8-2026-04-25"
    return ModelSpec(
        key="stt",
        title="Nemotron Speech Streaming · EN 0.6B",
        blurb="NVIDIA's streaming recognizer: text appears while people talk, with punctuation and "
              "capitals. About 7× faster than real time on your CPU, so the GPU stays free for games.",
        package="sherpa_onnx",
        size_label="≈ 630 MB",
        folder=STT_FOLDER,
        files=["encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"],
        downloads=[(SHERPA_BASE + name + ".tar.bz2", "tar.bz2")],
        family="stt",
    )


# The int8 build is smaller (109 MB) but its quantized ops run at ~0.6x real time on
# CPU, too slow to read aloud, so Readlit uses fp32 (~4.5x real time on a Ryzen 7 7700).
# The int8 name is kept so a leftover copy is cleaned up as a "sibling".
KOKORO_FILES = {"fp32": "kokoro-v1.0.onnx", "int8": "kokoro-v1.0.int8.onnx"}


def tts_spec() -> ModelSpec:
    model = KOKORO_FILES["fp32"]
    return ModelSpec(
        key="tts",
        title="Kokoro 82M · v1.0",
        blurb="The steadiest long-form narrator among open models: natural, consistent for hours, "
              "never skips or invents words. About 4–5× faster than real time on your CPU.",
        package="kokoro_onnx",
        size_label="≈ 335 MB",
        folder="kokoro",
        files=[model, "voices-v1.0.bin"],
        downloads=[(KOKORO_BASE + model, "file"), (KOKORO_BASE + "voices-v1.0.bin", "file")],
        family="tts",
        siblings=[f for f in KOKORO_FILES.values() if f != model],
    )


class _Counting:
    """File-like wrapper that reports bytes read (for streamed tar extraction)."""

    def __init__(self, raw, on_read):
        self.raw = raw
        self.on_read = on_read

    def read(self, n=-1):
        chunk = self.raw.read(n)
        self.on_read(len(chunk))
        return chunk


class Downloader(QObject):
    progress = Signal(str, int, int)  # key, bytes done, bytes total
    finished = Signal(str, bool, str)  # key, ok, error

    def __init__(self):
        super().__init__()
        self.active: set[str] = set()

    def start(self, spec: ModelSpec) -> None:
        if spec.key in self.active:
            return
        self.active.add(spec.key)
        threading.Thread(target=self._run, args=(spec,), daemon=True).start()

    def _run(self, spec: ModelSpec) -> None:
        staging = MODELS_DIR / f"{PARTIAL_PREFIX}{uuid.uuid4().hex[:8]}"
        try:
            staging.mkdir(parents=True, exist_ok=True)
            for url, kind in spec.downloads:
                name = url.rsplit("/", 1)[-1]
                if (spec.path / name).exists() and kind == "file":
                    continue  # e.g. voices file shared between Kokoro variants
                if kind == "tar.bz2":
                    self._fetch_tar(spec.key, url, staging, set(spec.files))
                else:
                    self._fetch(spec.key, url, staging / name)
            spec.path.mkdir(parents=True, exist_ok=True)
            for f in staging.iterdir():
                shutil.move(str(f), spec.path / f.name)
            ok = spec.installed()
            if ok:
                self._drop_other_variants(spec)
            self.finished.emit(spec.key, ok, "" if ok else "Some files were missing after download.")
        except Exception as exc:  # network, disk, archive
            self.finished.emit(spec.key, False, str(exc))
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            self.active.discard(spec.key)

    @staticmethod
    def _drop_other_variants(spec: ModelSpec) -> None:
        for name in spec.siblings:
            (spec.path / name).unlink(missing_ok=True)
        if spec.family == "stt" and MODELS_DIR.exists():  # old latency variants from earlier versions
            for d in MODELS_DIR.glob("nemotron-en-*"):
                if d.name != spec.folder:
                    shutil.rmtree(d, ignore_errors=True)

    @staticmethod
    def _open(url: str):
        req = urllib.request.Request(url, headers={"User-Agent": "Readlit/0.1"})
        return urllib.request.urlopen(req, timeout=30)

    def _fetch(self, key: str, url: str, target: Path) -> None:
        with self._open(url) as resp, open(target, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while chunk := resp.read(1 << 20):
                out.write(chunk)
                done += len(chunk)
                self.progress.emit(key, done, total)

    def _fetch_tar(self, key: str, url: str, dest: Path, wanted: set[str]) -> None:
        with self._open(url) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            done = [0]

            def tick(n: int) -> None:
                done[0] += n
                self.progress.emit(key, done[0], total)

            # "r|bz2" = streaming mode: decompress and extract on the fly.
            with tarfile.open(fileobj=_Counting(resp, tick), mode="r|bz2") as tar:
                for member in tar:
                    name = Path(member.name).name
                    if member.isfile() and name in wanted:
                        src = tar.extractfile(member)
                        if src is None:
                            continue
                        with src, open(dest / name, "wb") as out:
                            shutil.copyfileobj(src, out, 1 << 20)
