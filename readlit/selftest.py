"""`Readlit.exe --selftest <out.json> [--audio]`: checks the packaged app.

Builds every page offscreen, speaks a sentence with Kokoro, transcribes it with
Nemotron, and opens/closes a per-process audio capture. With --audio it also
plays the sentence through the speakers and captions that real playback.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import traceback

SENTENCE = "Readlit turns any voice into subtitles."


def _play_child() -> int:
    """Child mode for the audio check: speak SENTENCE through the speakers."""
    import sounddevice as sd

    from .engines.models import tts_spec
    from .engines.tts import KokoroTTS

    ts = tts_spec()
    audio, sr = KokoroTTS(ts.path, ts.files[0]).synth(SENTENCE, "af_heart", 1.0)
    time.sleep(0.8)
    sd.play(audio, sr)
    sd.wait()
    return 0


def run(out_path: str) -> int:
    if "--play-child" in sys.argv:
        return _play_child()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    report: dict = {"frozen": bool(getattr(sys, "frozen", False)), "checks": {}}

    def check(name, fn):
        t = time.time()
        try:
            report["checks"][name] = {"ok": True, "detail": fn(), "seconds": round(time.time() - t, 2)}
        except Exception:
            report["checks"][name] = {"ok": False, "detail": traceback.format_exc(limit=4)}

    def ui():
        from PySide6.QtWidgets import QApplication

        from .app import ReadlitApp

        app = ReadlitApp([sys.argv[0]], start_bridge=False)
        for i in range(len(app.window.pages)):
            app.window.show_page(i)
            QApplication.processEvents()
        n = len(app.window.pages)
        app.hotkeys.unregister()
        app.reader.shutdown()
        return f"{n} pages built"

    def transcribe(pcm16k):
        import numpy as np

        from .engines.models import stt_spec
        from .engines.stt import StreamingSTT

        stt = StreamingSTT(stt_spec().path)
        pcm = np.concatenate([pcm16k, np.zeros(16000 * 3, np.float32)])
        finals = []
        for i in range(0, len(pcm), 1600):
            _, f = stt.feed(pcm[i:i + 1600])
            if f:
                finals.append(f)
        return " ".join(finals)

    def roundtrip():
        from .engines.models import tts_spec
        from .engines.stt import Resampler
        from .engines.tts import KokoroTTS

        ts = tts_spec()
        tts = KokoroTTS(ts.path, ts.files[0])
        t = time.time()
        audio, sr = tts.synth(SENTENCE, "af_heart", 1.0)
        speed = len(audio) / sr / (time.time() - t)
        return {"said": SENTENCE, "heard": transcribe(Resampler(sr, 1)(audio)), "tts_x_realtime": round(speed, 1)}

    def real_audio():
        """Play through the speakers in a child process and caption that process."""
        import numpy as np

        from .engines.capture import AppAudioCapture

        cmd = [sys.executable] + ([] if report["frozen"] else ["-m", "readlit"]) + ["--selftest", "x", "--play-child"]
        child = subprocess.Popen(cmd)
        got = []
        cap = AppAudioCapture(child.pid, got.append)
        cap.start()
        child.wait(timeout=60)
        time.sleep(0.3)
        cap.stop()
        pcm = np.concatenate(got) if got else np.zeros(0, np.float32)
        return {"captured_seconds": round(len(pcm) / 16000, 1),
                "peak": round(float(np.abs(pcm).max()) if len(pcm) else 0.0, 3),
                "heard": transcribe(pcm)}

    def capture():
        from .engines.capture import AppAudioCapture

        cap = AppAudioCapture(os.getpid(), lambda a: None)
        cap.start()
        time.sleep(0.4)
        cap.stop()
        return "process loopback opened and closed"

    def bundle():
        import importlib.util

        return "scipy not bundled" if importlib.util.find_spec("scipy") is None else "scipy present (dev env)"

    check("ui", ui)
    check("tts_stt_roundtrip", roundtrip)
    check("process_capture", capture)
    if "--audio" in sys.argv:
        check("speakers_and_live_captions", real_audio)
    check("bundle", bundle)
    report["ok"] = all(c["ok"] for c in report["checks"].values())
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    return 0 if report["ok"] else 1
