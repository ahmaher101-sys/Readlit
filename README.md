<div align="center">

<img src="extension/icon.svg" width="96" alt="Readlit icon">

# Readlit

**Subtitles over anything. Novels read aloud.**

[![Download](https://img.shields.io/badge/Download-Readlit.exe-E9B35F?style=for-the-badge&logo=windows&logoColor=white)](../../releases/latest/download/Readlit.exe)

![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?style=flat-square&logo=windows)
![Firefox](https://img.shields.io/badge/Firefox-115+-FF7139?style=flat-square&logo=firefoxbrowser&logoColor=white)
![Offline AI](https://img.shields.io/badge/AI-100%25%20offline-444?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-green?style=flat-square)

</div>

---

Readlit puts a transparent, click-through subtitle bar on top of your games and apps. All AI runs **locally on your CPU**, with no account, no cloud and no GPU needed.

- 🎧 **Listen:** live captions for any video playing in your browser. Watch a stream in the background while you game and read along on the overlay.
- 📖 **Read:** sends a webnovel chapter to a natural-sounding narrator, shows the current sentence on the overlay, and moves on to the next chapter by itself.
- 🎮 **Game friendly:** stays on top of windowed and borderless games, and never injects into them.

## Requirements

- Windows 10 version 2004 (20H1) or newer
- Firefox 115+ with the bundled **Readlit Connector** add-on
- About 1 GB of disk space for the AI models (downloaded once, on first use)

## Getting started

1. Run `Readlit.exe`. It unpacks itself once to `%LOCALAPPDATA%\Readlit`.
2. In Firefox, open `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on…** → pick `manifest.json` (Readlit's **Open extension folder** button takes you there).
3. Download the models from Readlit's **Storage** page, then pick a tab or a chapter.

## Hotkeys

| Keys | Action | | Keys | Action |
|---|---|---|---|---|
| `Ctrl+Alt+C` | Start captions | | `Ctrl+Alt+P` | Play / pause reading |
| `Ctrl+Alt+H` | Show / hide overlay | | `Ctrl+Alt+→` / `←` | Next / previous sentence |
| `Ctrl+Alt+L` | Lock / move overlay | | | |

## Run from source

```powershell
uv sync --extra ai
uv run python -m readlit
```

<details>
<summary>Engines & build notes</summary>

| | Model | Speed (Ryzen 7 7700) |
|---|---|---|
| Speech → text | NVIDIA Nemotron Speech Streaming EN 0.6B, int8 (sherpa-onnx) | ~7× real time |
| Text → speech | Kokoro 82M v1.0 (kokoro-onnx) | ~4.5× real time |

To build the portable exe: `uv pip install pyinstaller`, then follow the scripts in `tools/build` (`make_icon.py` → PyInstaller → `package.py`). See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how the pieces fit together.

</details>

<div align="center"><sub>MIT License</sub></div>
