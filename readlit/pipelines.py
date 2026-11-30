"""The two Readlit modes: Listen (audio → text) and Read (text → audio)."""
from __future__ import annotations

import queue
import threading
import time

import numpy as np
from PySide6.QtCore import QObject, Signal

from .bridge import Bridge
from .engines.models import stt_spec, tts_spec
from .log import log
from .settings import Settings
from .text import Sentence, to_sentences


# ═══════════════════════════════════════════════════════════════════════════
class ListenPipeline(QObject):
    """Live captions from what the browser plays.

    Audio comes from Windows (WASAPI process loopback of the browser), never from
    inside the page, so the video keeps playing exactly as before. Picking one
    video mutes Firefox's other tabs while captioning, so only that video is heard.
    """

    partial = Signal(str)
    final = Signal(str)
    status = Signal(str, str)  # text, level: info | ok | warn | error
    level = Signal(float)
    runningChanged = Signal(bool)

    SILENCE_WARN_AFTER = 8.0  # seconds without sound before telling the user

    def __init__(self, settings: Settings, bridge: Bridge):
        super().__init__()
        self.settings = settings
        self.bridge = bridge
        self.running = False
        self._q: queue.Queue[np.ndarray] = queue.Queue(maxsize=400)
        self._worker: threading.Thread | None = None
        self._stt = None
        self._capture = None
        self._soloed = False
        bridge.captureState.connect(self._on_capture_state)

    def _say(self, text: str, level: str = "info") -> None:
        log.info("listen: %s", text)
        self.status.emit(text, level)

    # -- control --
    def start(self, source: dict) -> None:
        if self.running:
            self.stop()
        self.running = True
        self.runningChanged.emit(True)
        self._q = queue.Queue(maxsize=400)
        self._worker = threading.Thread(target=self._run, args=(dict(source),), name="readlit-listen", daemon=True)
        self._worker.start()

    def stop(self) -> None:
        if not self.running:
            return
        self.running = False
        if self._capture is not None:
            self._capture.stop()
            self._capture = None
        if self._soloed:
            self.bridge.send({"type": "unsolo"})
            self._soloed = False
        self.runningChanged.emit(False)
        self._say("Stopped")

    def unload(self) -> None:
        """Stop and release the speech model so its files can be deleted."""
        self.stop()
        if self._worker is not None:
            self._worker.join(timeout=2)
        self._stt = None
        import gc

        gc.collect()

    def _push(self, samples: np.ndarray) -> None:
        try:
            self._q.put_nowait(samples)
        except queue.Full:
            pass  # drop audio rather than fall behind

    # -- worker --
    def _load_stt(self) -> bool:
        if self._stt is not None:
            return True
        spec = stt_spec()
        if not spec.package_ok():
            self._say("Speech engine missing from this build", "error")
            return False
        if not spec.installed():
            self._say("Speech model not downloaded yet — get it on the Engines page", "error")
            return False
        self._say("Loading speech model…")
        try:
            from .engines.stt import StreamingSTT

            self._stt = StreamingSTT(spec.path, threads=int(self.settings.get("engines", "stt_threads")))
            return True
        except Exception as exc:
            log.exception("loading STT failed")
            self._say(f"Couldn't load speech model: {exc}", "error")
            return False

    def _fail(self) -> None:
        self.running = False
        self.runningChanged.emit(False)

    def _run(self, source: dict) -> None:
        if not self._load_stt():
            return self._fail()
        try:
            from .engines.capture import AppAudioCapture, browser_pid

            if source.get("kind") == "video":
                pid = browser_pid("Firefox")
                if pid is None:
                    self._say("Firefox isn't running", "error")
                    return self._fail()
                if self.settings.get("listen", "mute_others") and source.get("tabId") is not None:
                    self.bridge.send({"type": "solo", "tabId": source["tabId"]})
                    self._soloed = True
                what = source.get("title") or "the video"
            else:
                pid = int(source["pid"])
                what = f"everything {source.get('name', 'the browser')} plays"
            if not self.running:
                return
            self._capture = AppAudioCapture(pid, self._push)
            self._capture.start()
            self._say(f"Listening to {what}", "ok")
        except Exception as exc:
            log.exception("starting capture failed")
            self._say(f"Couldn't capture audio: {exc}", "error")
            return self._fail()

        last_level = 0.0
        last_sound = time.monotonic()
        warned = False
        while self.running:
            try:
                chunk = self._q.get(timeout=0.25)
            except queue.Empty:
                chunk = None
            now = time.monotonic()
            if chunk is None:
                if not warned and now - last_sound > self.SILENCE_WARN_AFTER:
                    self._say("No sound yet — is the video playing, and not muted in Firefox?", "warn")
                    warned = True
                continue
            # Merge whatever is queued so we decode in bigger, cheaper steps.
            parts = [chunk]
            while not self._q.empty() and len(parts) < 20:
                parts.append(self._q.get_nowait())
            audio = np.concatenate(parts)
            rms = float(np.sqrt(np.mean(audio ** 2))) if len(audio) else 0.0
            if rms > 0.003:
                last_sound = now
                if warned:
                    self._say("Hearing audio", "ok")
                    warned = False
            elif not warned and now - last_sound > self.SILENCE_WARN_AFTER:
                self._say("No sound yet — is the video playing, and not muted in Firefox?", "warn")
                warned = True
            if now - last_level > 0.08:
                self.level.emit(min(1.0, rms * 6))
                last_level = now
            try:
                partial, final = self._stt.feed(audio)
            except Exception as exc:
                log.exception("recognition failed")
                self._say(f"Recognition error: {exc}", "error")
                break
            if partial is not None:
                self.partial.emit(partial)
            if final:
                self.final.emit(final)

    def _on_capture_state(self, msg: dict) -> None:
        if msg.get("error"):
            self._say(msg["error"], "error")


# ═══════════════════════════════════════════════════════════════════════════
class _Speaker:
    """Audio output that survives picky devices.

    Opens the default device at the voice's own rate; if Windows refuses, reopens
    at the device's native rate and resamples. Errors are raised to the caller
    with a readable message instead of silently producing nothing.
    """

    def __init__(self):
        import sounddevice as sd

        self.sd = sd
        self.stream = None
        self.in_rate = 0
        self.out_rate = 0

    def _open(self, rate: int) -> None:
        self.close()
        try:
            self.stream = self.sd.OutputStream(samplerate=rate, channels=1, dtype="float32", blocksize=0)
            self.out_rate = rate
        except Exception:
            native = int(self.sd.query_devices(kind="output")["default_samplerate"])
            log.warning("output at %s Hz refused, using device rate %s Hz", rate, native)
            self.stream = self.sd.OutputStream(samplerate=native, channels=1, dtype="float32", blocksize=0)
            self.out_rate = native
        self.stream.start()
        self.in_rate = rate
        dev = self.sd.query_devices(kind="output")
        log.info("audio output: %s @ %s Hz", dev.get("name"), self.out_rate)

    def prepare(self, samples: np.ndarray, rate: int) -> np.ndarray:
        if self.stream is None or rate != self.in_rate:
            self._open(rate)
        if self.out_rate != rate:
            n = int(round(len(samples) * self.out_rate / rate))
            x = np.linspace(0, len(samples) - 1, n)
            samples = np.interp(x, np.arange(len(samples)), samples).astype(np.float32)
        return samples

    def write(self, block: np.ndarray) -> None:
        self.stream.write(block.reshape(-1, 1))

    def close(self) -> None:
        if self.stream is not None:
            try:
                self.stream.close()
            except Exception:
                pass
            self.stream = None


class ReaderPipeline(QObject):
    """Reads a chapter sentence by sentence with Kokoro, prefetching ahead."""

    loaded = Signal(dict)
    sentenceChanged = Signal(int, str, int)  # index, text, paragraph
    progress = Signal(float)
    stateChanged = Signal(str)  # stopped | loading | playing | paused
    finished = Signal()
    status = Signal(str, str)

    PREFETCH = 3

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.page: dict = {}
        self.sentences: list[Sentence] = []
        self.index = 0
        self.state = "stopped"
        self._tts = None
        self._tts_failed = False
        self._cache: dict[tuple, tuple[np.ndarray | None, int]] = {}
        self._lock = threading.Condition()
        self._jump: int | None = None
        self._alive = True
        self._gen = 0
        threading.Thread(target=self._synth_loop, name="readlit-synth", daemon=True).start()
        threading.Thread(target=self._play_loop, name="readlit-play", daemon=True).start()

    def _say(self, text: str, level: str = "info") -> None:
        log.info("read: %s", text)
        self.status.emit(text, level)

    # -- public --
    @property
    def voice(self) -> str:
        return self.settings.get("read", "voice")

    @property
    def speed(self) -> float:
        return float(self.settings.get("read", "speed"))

    def load(self, page: dict, autoplay: bool = False) -> None:
        with self._lock:
            self.page = page
            self.sentences = to_sentences(page.get("paragraphs", []))
            self.index = 0
            self._jump = 0
            self._cache.clear()
            self._gen += 1
            self._set_state("playing" if autoplay and self.sentences else "paused" if self.sentences else "stopped")
            self._lock.notify_all()
        log.info("read: loaded %r (%d sentences, autoplay=%s)", page.get("title"), len(self.sentences), autoplay)
        self.loaded.emit(page)

    def play(self) -> None:
        if not self.sentences:
            self._say("Nothing to read yet — grab a chapter or paste text first", "warn")
            return
        with self._lock:
            if self.index >= len(self.sentences):
                self.index = 0
                self._jump = 0
            self._set_state("playing")
            self._lock.notify_all()

    def pause(self) -> None:
        with self._lock:
            if self.state in ("playing", "loading"):
                self._set_state("paused")
            self._lock.notify_all()

    def toggle(self) -> None:
        self.pause() if self.state in ("playing", "loading") else self.play()

    def jump(self, index: int) -> None:
        if not self.sentences:
            return
        with self._lock:
            self._jump = max(0, min(len(self.sentences) - 1, index))
            self._lock.notify_all()

    def next(self) -> None:
        self.jump(self.index + 1)

    def prev(self) -> None:
        self.jump(self.index - 1)

    def invalidate_audio(self) -> None:
        """Voice or speed changed: drop prefetched audio."""
        with self._lock:
            self._cache.clear()
            self._lock.notify_all()

    def unload(self) -> None:
        """Release the voice model so its files can be deleted or replaced."""
        self.pause()
        with self._lock:
            self._tts = None
            self._tts_failed = False
            self._cache.clear()
        import gc

        gc.collect()

    def shutdown(self) -> None:
        self._alive = False
        with self._lock:
            self._lock.notify_all()

    # -- internals --
    def _set_state(self, s: str) -> None:
        if s != self.state:
            self.state = s
            self.stateChanged.emit(s)

    def _ensure_tts(self) -> None:
        if self._tts is not None or self._tts_failed:
            return
        spec = tts_spec()
        if not (spec.package_ok() and spec.installed()):
            self._tts_failed = True
            self._say("Voice not downloaded — showing text silently. Get the voice on the Engines page.", "warn")
            return
        try:
            from .engines.tts import KokoroTTS

            self._say("Loading voice…")
            self._tts = KokoroTTS(spec.path, spec.files[0])
            self._say("Voice ready", "ok")
        except Exception as exc:
            log.exception("loading TTS failed")
            self._tts_failed = True
            self._say(f"Couldn't load voice: {exc}", "error")

    def retry_tts(self) -> None:
        self._tts_failed = False
        self._tts = None
        self.invalidate_audio()

    def _key(self, i: int) -> tuple:
        return (self._gen, i, self.voice, round(self.speed, 2))

    def _synth_loop(self) -> None:
        while self._alive:
            with self._lock:
                target = None
                base = self.index
                if self.state in ("playing", "loading", "paused") and self.sentences:
                    base = self._jump if self._jump is not None else self.index
                    for i in range(base, min(len(self.sentences), base + self.PREFETCH)):
                        if self._key(i) not in self._cache:
                            target = i
                            break
                if target is None:
                    self._lock.wait(0.3)
                    continue
                key = self._key(target)
                text = self.sentences[target].text
                for k in [k for k in self._cache if k[0] != self._gen or k[1] < base - 1]:
                    del self._cache[k]
            self._ensure_tts()
            audio: tuple[np.ndarray | None, int] = (None, 0)
            if self._tts is not None:
                try:
                    audio = self._tts.synth(text, key[2], key[3])
                except Exception as exc:
                    log.exception("synthesis failed for %r", text[:60])
                    self._say(f"Voice error: {exc}", "error")
            with self._lock:
                self._cache[key] = audio
                self._lock.notify_all()

    def _play_loop(self) -> None:
        speaker: _Speaker | None = None
        speaker_error = False
        while self._alive:
            with self._lock:
                if self._jump is not None:
                    self.index = self._jump
                    self._jump = None
                if self.state not in ("playing", "loading") or self.index >= len(self.sentences):
                    self._lock.wait(0.2)
                    continue
                key = self._key(self.index)
                if key not in self._cache:
                    self._set_state("loading")
                    self._lock.wait(0.1)
                    continue
                self._set_state("playing")
                samples, rate = self._cache[key]
                sent = self.sentences[self.index]
                idx = self.index
                gen = self._gen
            self.sentenceChanged.emit(idx, sent.text, sent.paragraph)

            # Prepare audio output (once); report problems instead of going silent.
            if samples is not None and len(samples) and not speaker_error:
                try:
                    if speaker is None:
                        speaker = _Speaker()
                    samples = speaker.prepare(samples, rate)
                except Exception as exc:
                    log.exception("opening audio output failed")
                    self._say(f"Can't play sound on your output device: {exc}", "error")
                    speaker_error = True

            interrupted = False
            if samples is not None and len(samples) and speaker is not None and not speaker_error:
                total = len(samples)
                pos = 0
                last_emit = 0.0
                block_len = max(1024, speaker.out_rate // 20)  # ~50 ms
                while pos < total:
                    if not self._alive or self._jump is not None or gen != self._gen:
                        interrupted = True
                        break
                    if self.state == "paused":
                        time.sleep(0.05)
                        continue
                    block = samples[pos:pos + block_len]
                    try:
                        speaker.write(block)
                    except Exception as exc:
                        log.exception("audio write failed")
                        self._say(f"Sound stopped: {exc}", "error")
                        speaker.close()
                        speaker = None
                        break
                    pos += len(block)
                    now = time.monotonic()
                    if now - last_emit > 0.1:
                        self.progress.emit(pos / total)
                        last_emit = now
            else:
                words = max(1, len(sent.text.split()))
                duration = max(1.2, words / (2.7 * self.speed))
                t = 0.0
                while t < duration:
                    if not self._alive or self._jump is not None or gen != self._gen:
                        interrupted = True
                        break
                    if self.state == "paused":
                        time.sleep(0.05)
                        continue
                    time.sleep(0.05)
                    t += 0.05
                    self.progress.emit(t / duration)
            if interrupted:
                continue
            self.progress.emit(1.0)
            para_break = False
            with self._lock:
                if self._jump is None and gen == self._gen:
                    nxt = self.index + 1
                    para_break = nxt < len(self.sentences) and self.sentences[nxt].paragraph != sent.paragraph
                    self.index = nxt
                    if self.index >= len(self.sentences):
                        self._set_state("stopped")
                        self.finished.emit()
                        continue
            time.sleep(0.32 if para_break else 0.08)
        if speaker is not None:
            speaker.close()
