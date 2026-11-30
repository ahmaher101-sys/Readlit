"""Text-to-speech with Kokoro (kokoro-onnx), CPU.

GPU was evaluated on an RTX 5060: DirectML fails on Kokoro's ConvTranspose
layers, and CUDA needs ~2 GB of NVIDIA libraries for an identical voice. On a
Ryzen 7 7700 the CPU already renders ~5x faster than real time, so CPU it is.
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np

# Curated Kokoro voices (grade A/B in the model card).
FEATURED_VOICES = [
    ("af_heart", "Heart — warm, US female"),
    ("af_bella", "Bella — bright, US female"),
    ("af_nicole", "Nicole — soft, US female"),
    ("am_michael", "Michael — calm, US male"),
    ("am_fenrir", "Fenrir — deep, US male"),
    ("bf_emma", "Emma — UK female"),
    ("bm_george", "George — UK male"),
    ("bm_fable", "Fable — storyteller, UK male"),
]


class KokoroTTS:
    device = "cpu"

    def __init__(self, model_dir: Path, model_file: str):
        import onnxruntime as ort
        from kokoro_onnx import Kokoro

        so = ort.SessionOptions()
        # Leave a couple of cores for the game; Kokoro is still ~5x real time.
        so.intra_op_num_threads = max(2, (os.cpu_count() or 8) - 4)
        sess = ort.InferenceSession(str(model_dir / model_file), so, providers=["CPUExecutionProvider"])
        self.kokoro = Kokoro.from_session(sess, str(model_dir / "voices-v1.0.bin"))

    def voices(self) -> list[str]:
        try:
            return list(self.kokoro.get_voices())
        except Exception:
            return [v for v, _ in FEATURED_VOICES]

    def synth(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, int]:
        lang = "en-gb" if voice.startswith("b") else "en-us"
        speed = max(0.5, min(2.0, float(speed)))
        samples, sr = self.kokoro.create(text, voice=voice, speed=speed, lang=lang)
        return np.asarray(samples, dtype=np.float32), int(sr)
