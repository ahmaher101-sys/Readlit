# Readlit — architecture & decisions

Target machine: Windows 11, Ryzen 7 7700, 32 GB DDR5, RTX 5060 (8 GB, Blackwell / sm_120).

## Shape

```
Firefox extension ──ws://127.0.0.1:47811──► Readlit (Python, one process)
  content.js  finds <video>/<audio>,         bridge.py      WebSocket server
              streams PCM, reads captions,   pipelines/     Listen (STT) + Read (TTS)
              extracts novel chapter text    engines/       capture / stt / tts
  background.js  owns the WebSocket          overlay.py     transparent subtitle window
                                             main_window.py control window
```

## Why Python + Qt (PySide6), not Tauri/Electron

* Every engine we want (sherpa-onnx, kokoro-onnx, proc-tap, onnxruntime) is a
  Python wheel. One process, no sidecar, no IPC between UI and engines.
* Qt gives a native, reliable transparent / click-through / always-on-top window
  on Windows, plus system-wide hotkeys via `RegisterHotKey`.
* The machine already had `uv`; no Rust/MSVC/Node toolchain needed.

## Engine choices

| Job | Pick | Why | Runs on |
|---|---|---|---|
| Live speech → text | **NVIDIA Nemotron Speech Streaming EN 0.6B** (int8, 560 ms chunks) via sherpa-onnx | True cache-aware streaming (not chunked Whisper), punctuation + casing, English WER around Parakeet level. Larger chunk = more accurate; 560 ms is the latency/accuracy sweet spot for subtitles. | CPU (4 threads) — leaves the GPU for games. |
| Other languages (later) | Nemotron 3.5 ASR streaming (multilingual, same API) | Drop-in model swap. | CPU |
| Text → speech | **Kokoro-82M v1.0** via kokoro-onnx | Most stable long-form narrator among open models (no hallucinated words, consistent voice for hours), top of the open TTS leaderboards for its size, Apache-2.0. Runs many times faster than real time. | CPU by default, CUDA optional |
| Expressive/cloned voice (later) | Qwen3-TTS 0.6B or Chatterbox | Better emotion + voice cloning, but heavier and less stable over a long chapter. Fits in 8 GB. | GPU |
| Audio source A | Extension taps the exact `<video>` (Web Audio) | Exactly the video you pick. | — |
| Audio source B | `proc-tap` per-process WASAPI loopback of firefox.exe | Works on DRM/odd players; captures all of Firefox. | — |
| Audio source C | Site's own captions (`textTracks`) | Free and perfectly synced when they exist. | — |

GPU note: PyTorch needs cu128 builds for sm_120; CTranslate2 ≥ 4.5 works. We avoid
both by default; Kokoro/Nemotron quality is identical on CPU, only speed differs,
and both are faster than real time on the 7700.

## Overlay rules

* Frameless, translucent, `WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`.
* Locked = `WS_EX_TRANSPARENT` (click-through). Unlocked = draggable/resizable.
* Works over windowed / borderless-fullscreen games. Exclusive fullscreen can't be
  drawn over without injecting into the game (anti-cheat risk) — not doing that.
* Re-asserts topmost every 2 s while visible (some games steal it).

## Bridge protocol (JSON text frames, binary frames = PCM)

ext → app: `hello`, `media_list{items}`, `captions{sourceId,text}`,
`page_text{tabId,url,title,paragraphs,nextUrl}`, `capture_state`, binary
`Float32 mono 16 kHz` audio while capturing.

app → ext: `list_media`, `start_capture{sourceId,mode}`, `stop_capture`,
`get_page_text{tabId?}`, `open_url{tabId,url}`, `highlight{tabId,index}`.

## GPU findings

Tested on an RTX 5060: DirectML fails on Kokoro's ConvTranspose layers; CUDA needs
~2 GB of NVIDIA libraries for an identical voice. Kokoro int8 ran at 0.6× real time
(too slow), so fp32 is used.

## Development

```powershell
uv sync --extra ai
uv run python tools/slim_env.py
uv run python -m readlit
uv run python -m readlit --selftest out.json --audio   # plays one sentence and captions it
```

## Building the portable exe

```powershell
uv pip install pyinstaller
# then: tools/build/make_icon.py -> pyinstaller -> tools/build/package.py <out.exe>
```

PyInstaller flags: `--windowed --name Readlit --exclude-module scipy
--collect-all espeakng_loader --collect-data kokoro_onnx --collect-binaries sherpa_onnx
--hidden-import proctap._native --add-data "extension;extension"`.

`package.py` zips the bundle and compiles `Launcher.cs` with the built-in .NET Framework
`csc.exe` into one `Readlit.exe` that unpacks itself once to `%LOCALAPPDATA%\Readlit\runtime`.

All data lives in `%LOCALAPPDATA%\Readlit` (runtime, models, settings.json, readlit.log).
