"""Streaming speech-to-text with sherpa-onnx (Nemotron streaming transducer)."""
from __future__ import annotations

from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000


class StreamingSTT:
    def __init__(self, model_dir: Path, threads: int = 4, provider: str = "cpu"):
        import sherpa_onnx  # imported lazily: optional dependency

        self.rec = sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=str(model_dir / "tokens.txt"),
            encoder=str(model_dir / "encoder.int8.onnx"),
            decoder=str(model_dir / "decoder.int8.onnx"),
            joiner=str(model_dir / "joiner.int8.onnx"),
            num_threads=threads,
            sample_rate=SAMPLE_RATE,
            feature_dim=80,
            decoding_method="greedy_search",
            provider=provider,
            enable_endpoint_detection=True,
            rule1_min_trailing_silence=2.0,
            rule2_min_trailing_silence=0.8,  # finalize a line after 0.8 s pause
            rule3_min_utterance_length=18.0,  # never let one line run past ~18 s
        )
        self.stream = self.rec.create_stream()
        self._last = ""

    def feed(self, samples: np.ndarray) -> tuple[str | None, str | None]:
        """Feed 16 kHz float32 mono audio.

        Returns (partial, final): partial when the in-progress text changed,
        final when an utterance just ended.
        """
        self.stream.accept_waveform(SAMPLE_RATE, samples)
        while self.rec.is_ready(self.stream):
            self.rec.decode_stream(self.stream)
        text = self.rec.get_result(self.stream)
        if not isinstance(text, str):  # older APIs return an object
            text = getattr(text, "text", str(text))
        text = text.strip()
        partial = None
        if text != self._last:
            partial = text
            self._last = text
        final = None
        if self.rec.is_endpoint(self.stream):
            if text:
                final = text
            self.rec.reset(self.stream)
            self._last = ""
        return partial, final


class Resampler:
    """Cheap streaming resampler to 16 kHz mono (good enough for speech)."""

    def __init__(self, rate: int, channels: int):
        self.rate = rate
        self.channels = channels
        self._carry = np.zeros(0, dtype=np.float32)

    def __call__(self, data: np.ndarray) -> np.ndarray:
        if self.channels > 1:
            data = data.reshape(-1, self.channels).mean(axis=1)
        data = data.astype(np.float32, copy=False)
        if self.rate == SAMPLE_RATE:
            return data
        if self.rate % SAMPLE_RATE == 0:
            f = self.rate // SAMPLE_RATE
            data = np.concatenate([self._carry, data])
            usable = (len(data) // f) * f
            self._carry = data[usable:]
            return data[:usable].reshape(-1, f).mean(axis=1)
        n_out = int(len(data) * SAMPLE_RATE / self.rate)
        if n_out <= 0:
            return np.zeros(0, dtype=np.float32)
        x_old = np.linspace(0, 1, len(data), endpoint=False)
        x_new = np.linspace(0, 1, n_out, endpoint=False)
        return np.interp(x_new, x_old, data).astype(np.float32)
