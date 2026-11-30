"""The four pages of the control window: Listen, Read, Overlay, Engines."""
from __future__ import annotations

import html
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontDatabase, QLinearGradient, QPainter, QPainterPath, QRadialGradient
from PySide6.QtWidgets import (
    QColorDialog, QComboBox, QDialog, QGridLayout, QLabel, QListWidget, QListWidgetItem,
    QPlainTextEdit, QProgressBar, QSizePolicy, QSlider, QTextBrowser, QTextEdit, QVBoxLayout,
    QWidget,
)

from . import theme
from .engines.models import stt_spec, tts_spec
from .engines.tts import FEATURED_VOICES
from .hotkeys import DESCRIPTIONS, HOTKEYS
from .overlay import SubtitleRenderer, Word, words_of
from .settings import MODELS_DIR
from .widgets import (
    Badge, Card, Glyph, LevelMeter, Segmented, SettingRow, StatusLine, Swatch, Toggle, button,
    hbox, label, restyle, vbox,
)

if TYPE_CHECKING:
    from .app import ReadlitApp

def extension_dir() -> Path:
    """The Firefox extension: next to Readlit.exe if you kept a copy there, else the bundled one."""
    from .settings import BUNDLE_DIR, EXE_PATH, FROZEN

    if FROZEN and (EXE_PATH.parent / "extension" / "manifest.json").exists():
        return EXE_PATH.parent / "extension"
    return BUNDLE_DIR / "extension"


def page_header(title: str, subtitle: str) -> QVBoxLayout:
    return vbox(label(title, "h1"), label(subtitle, "muted"), spacing=4)


def slider(lo: int, hi: int, value: int) -> QSlider:
    s = QSlider(Qt.Orientation.Horizontal)
    s.setRange(lo, hi)
    s.setValue(value)
    s.setFixedWidth(180)
    s.setCursor(Qt.CursorShape.PointingHandCursor)
    return s


def open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(str(path))  # noqa: S606
    else:
        subprocess.Popen(["xdg-open", str(path)])


class ListRow(QWidget):
    """Row used inside list widgets: glyph · title/subtitle · trailing text."""

    def __init__(self, glyph: str, title: str, subtitle: str, trailing: str = "", trailing_level: str = "info"):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        icon = Glyph(glyph, 13, theme.TEXT_MUTED)
        icon.setFixedWidth(28)
        t = label(title)
        t.setTextFormat(Qt.TextFormat.PlainText)
        t.setMinimumWidth(10)
        t.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        s = label(subtitle, "faint")
        s.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        text = vbox(t, s, spacing=1)
        lay = hbox(icon, text, spacing=10, margins=(10, 9, 12, 9))
        lay.setStretch(1, 1)
        if trailing:
            lay.addWidget(Badge(trailing, trailing_level))
        self.setLayout(lay)
        self.setMinimumHeight(56)

    def sizeHint(self):  # noqa: N802
        hint = super().sizeHint()
        hint.setHeight(max(hint.height(), 58))
        return hint


# ═══════════════════════════════════════════════════════════════════════════
class ListenPage(QWidget):
    def __init__(self, app: "ReadlitApp"):
        super().__init__()
        self.app = app
        s = app.settings
        self.media: list[dict] = []

        # Source card
        intro = label("Readlit listens to what your browser plays through Windows, so the video keeps "
                      "playing normally. Pick a tab, or caption everything the browser plays.", "muted", wrap=True)
        self.list = QListWidget()
        self.list.setMinimumHeight(170)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.itemSelectionChanged.connect(self._update_buttons)
        self.list.itemDoubleClicked.connect(lambda _i: self.toggle())
        self.empty = label("", "faint", wrap=True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mute_others = Toggle(s.get("listen", "mute_others"))
        self.mute_others.toggled.connect(lambda v: s.set("listen", "mute_others", v))
        refresh = button("Refresh", "ghost", "refresh", self.refresh)
        source = Card("What should I caption?", "Source")
        source.header.addWidget(refresh)
        source.add(intro, self.list, self.empty,
                   SettingRow("Mute other tabs while captioning", self.mute_others,
                              "Only the tab you picked is heard; the others un-mute when you stop."))
        self._timer = QTimer(self, interval=4000, timeout=self._auto_refresh)
        self._timer.start()

        # Session card
        self.start_btn = button("Start captions", "primary", "play", self.toggle)
        self.start_btn.setMinimumHeight(44)
        self.status = StatusLine("Idle")
        self.meter = LevelMeter()
        self.engine_info = label("", "faint", wrap=True)
        session = Card("Live captions", "Session")
        session.add(self.start_btn, self.status, vbox(label("Input level", "faint"), self.meter, spacing=6),
                    self.engine_info, None,
                    hbox(Glyph("keyboard", 11, theme.TEXT_FAINT), label(f"{HOTKEYS['listen'][2]} starts / stops from any game", "faint"), None, spacing=6))

        # Transcript card
        self.transcript = QTextEdit()
        self.transcript.setReadOnly(True)
        self.transcript.setMinimumHeight(200)
        self._lines: list[str] = []
        self._partial = ""
        clear = button("Clear", "ghost", None, self._clear)
        transcript = Card("Transcript", "Output")
        transcript.header.addWidget(clear)
        transcript.add(self.transcript)

        row = hbox(source, session, spacing=16)
        row.setStretch(0, 3)
        row.setStretch(1, 2)
        lay = vbox(page_header("Listen", "Turn the sound of a video into live subtitles over your game."),
                   10, row, transcript, spacing=16, margins=(32, 28, 32, 28))
        self.setLayout(lay)

        app.bridge.mediaList.connect(self._on_media)
        app.bridge.connectedChanged.connect(lambda _c: self.refresh())
        app.listen.runningChanged.connect(self._on_running)
        app.listen.status.connect(self.status.set)
        app.listen.level.connect(self.meter.set_value)
        app.listen.partial.connect(self._on_partial)
        app.listen.final.connect(self._on_final)
        self._update_engine_info()
        self.refresh()

    def _update_engine_info(self) -> None:
        spec = stt_spec()
        ready = spec.package_ok() and spec.installed()
        self.engine_info.setText("Engine: Nemotron Streaming EN · CPU"
                                 + ("" if ready else "  —  model not downloaded yet (Engines page)"))

    def showEvent(self, e):  # noqa: N802
        self._update_engine_info()
        self.refresh()
        super().showEvent(e)

    def _auto_refresh(self) -> None:
        if self.isVisible() and not self.app.listen.running:
            self.refresh()

    def refresh(self) -> None:
        if self.app.bridge.connected:
            self.app.bridge.send({"type": "list_media"})
        self._render()

    def _on_media(self, items: list) -> None:
        self.media = items
        if not self.app.listen.running:
            self._render()

    def _add_row(self, data: dict, row: ListRow) -> QListWidgetItem:
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, data)
        item.setSizeHint(row.sizeHint())
        self.list.addItem(item)
        self.list.setItemWidget(item, row)
        return item

    def _render(self) -> None:
        from .engines.capture import running_browsers

        prev = self._selected()
        prev_key = (prev or {}).get("tabId", (prev or {}).get("pid"))
        self.list.clear()
        connected = self.app.bridge.connected
        for m in self.media if connected else []:
            host = urlparse(m.get("url", "")).hostname or ""
            if m.get("muted"):
                state, level = "Muted", "warn"
            elif not m.get("paused", True):
                state, level = "Playing", "ok"
            else:
                state, level = "Paused", "info"
            dur = m.get("duration") or 0
            dur_txt = f" · {int(dur // 60)}:{int(dur % 60):02d}" if dur and dur != float("inf") else ""
            data = {"kind": "video", "tabId": m.get("tabId"), "title": m.get("title") or host}
            item = self._add_row(data, ListRow("video", m.get("title") or "Untitled tab", f"{host}{dur_txt}", state, level))
            if prev_key is not None and m.get("tabId") == prev_key:
                self.list.setCurrentItem(item)
        for name, pid in running_browsers():
            data = {"kind": "app", "pid": pid, "name": name}
            item = self._add_row(data, ListRow("globe", f"Everything {name} plays", "All tabs, no extension needed", "", "info"))
            if prev_key is not None and pid == prev_key:
                self.list.setCurrentItem(item)
        if not connected:
            self.empty.setText("Load the Firefox extension (Engines page) to pick a specific tab.")
        elif not self.media:
            self.empty.setText("No tabs with video or sound right now. Start a video and it shows up here.")
        else:
            self.empty.setText("")
        if not self.list.count():
            self.empty.setText("No browser is running. Open Firefox and play a video.")
        if self.list.count() and self.list.currentRow() < 0:
            self.list.setCurrentRow(0)
        self._update_buttons()

    def _selected(self) -> dict | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _update_buttons(self) -> None:
        if not self.app.listen.running:
            self.start_btn.setEnabled(self._selected() is not None)

    def toggle(self) -> None:
        if self.app.listen.running:
            self.app.listen.stop()
            return
        src = self._selected()
        if src is None:
            self.refresh()
            src = self._selected()
        if src is not None:
            self.app.listen.start(src)

    def _on_running(self, running: bool) -> None:
        self.start_btn.setText("Stop captions" if running else "Start captions")
        self.start_btn.set_glyph("stop" if running else "play")
        self.start_btn.setProperty("kind", "danger" if running else "primary")
        restyle(self.start_btn)
        self.list.setEnabled(not running)
        if not running:
            self.meter.set_value(0)
        self._update_buttons()

    def _on_partial(self, text: str) -> None:
        self._partial = text
        self._render_transcript()

    def _on_final(self, text: str) -> None:
        self._lines.append(text)
        self._lines = self._lines[-300:]
        self._partial = ""
        self._render_transcript()

    def _clear(self) -> None:
        self._lines.clear()
        self._partial = ""
        self._render_transcript()

    def _render_transcript(self) -> None:
        body = "".join(f"<p style='margin:0 0 8px 0'>{html.escape(t)}</p>" for t in self._lines[-60:])
        if self._partial:
            body += f"<p style='margin:0; color:{theme.TEXT_MUTED}'>{html.escape(self._partial)}</p>"
        if not body:
            body = f"<p style='color:{theme.TEXT_FAINT}'>Captions will appear here as they're recognized.</p>"
        self.transcript.setHtml(f"<div style='font-size:11pt; line-height:150%'>{body}</div>")
        sb = self.transcript.verticalScrollBar()
        sb.setValue(sb.maximum())


# ═══════════════════════════════════════════════════════════════════════════
class PasteDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Paste text to read")
        self.resize(640, 480)
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText("Paste a chapter here. Blank lines separate paragraphs.")
        go = button("Read this", "primary", "play", self.accept)
        cancel = button("Cancel", "ghost", None, self.reject)
        lay = vbox(label("Paste text", "h2"), self.edit, hbox(None, cancel, go), spacing=12, margins=(18, 18, 18, 18))
        self.setLayout(lay)

    def paragraphs(self) -> list[str]:
        raw = self.edit.toPlainText().replace("\r\n", "\n")
        blocks = [b.strip() for b in raw.split("\n\n")] if "\n\n" in raw else [b.strip() for b in raw.split("\n")]
        return [b for b in blocks if b]


class ReadPage(QWidget):
    def __init__(self, app: "ReadlitApp"):
        super().__init__()
        self.app = app
        s = app.settings
        r = app.reader

        # Page card
        self.title = label("No chapter loaded", "h2", wrap=True)
        self.meta = label("Open a webnovel chapter in Firefox and press Grab, or paste text.", "muted", wrap=True)
        grab = button("Grab current tab", "primary", "download", self._grab)
        paste = button("Paste text", None, "text", self._paste)
        self.auto_next = Toggle(s.get("read", "auto_next"))
        self.auto_next.toggled.connect(lambda v: s.set("read", "auto_next", v))
        self.highlight = Toggle(s.get("read", "highlight_in_page"))
        self.highlight.toggled.connect(lambda v: s.set("read", "highlight_in_page", v))
        page = Card("Chapter", "Page")
        page.add(self.title, self.meta, hbox(grab, paste, None),
                 SettingRow("Continue to next chapter", self.auto_next, "Opens the next chapter link when this one ends."),
                 SettingRow("Highlight in page", self.highlight, "Marks the paragraph being read in Firefox."))

        # Player card
        self.prev_btn = button("", "ghost", "prev", r.prev, "Previous sentence")
        self.play_btn = button("", "primary", "play", r.toggle, "Play / pause")
        self.play_btn.setFixedSize(52, 52)
        self.next_btn = button("", "ghost", "next", r.next, "Next sentence")
        self.position = label("0 / 0", "value")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.speed = slider(50, 200, int(s.get("read", "speed") * 100))
        self.speed_val = label(f"{s.get('read', 'speed'):.2f}×", "value")
        self.speed.valueChanged.connect(self._on_speed)
        self.speed.sliderReleased.connect(r.invalidate_audio)
        self.voice = QComboBox()
        self.voice.setMinimumWidth(200)
        for v, desc in FEATURED_VOICES:
            self.voice.addItem(desc, v)
        idx = self.voice.findData(s.get("read", "voice"))
        self.voice.setCurrentIndex(max(0, idx))
        self.voice.currentIndexChanged.connect(self._on_voice)
        self.status = StatusLine("Ready")
        player = Card("Player", "Voice")
        player.add(hbox(None, self.prev_btn, self.play_btn, self.next_btn, None, spacing=14),
                   hbox(label("Sentence", "faint"), None, self.position), self.bar,
                   SettingRow("Speed", self.speed, value_label=self.speed_val),
                   SettingRow("Voice", self.voice), self.status, None,
                   hbox(Glyph("keyboard", 11, theme.TEXT_FAINT),
                        label(f"{HOTKEYS['play_pause'][2]} play/pause · Ctrl+Alt+←/→ skip", "faint"), None, spacing=6))

        # Text card
        self.text = QTextBrowser()
        self.text.setOpenLinks(False)
        self.text.anchorClicked.connect(lambda url: r.jump(int(url.toString()[1:])))
        self.text.setMinimumHeight(260)
        text = Card("Text", "Click any sentence to jump")
        text.add(self.text)

        row = hbox(page, player, spacing=16)
        row.setStretch(0, 3)
        row.setStretch(1, 2)
        lay = vbox(page_header("Read", "Have webnovel chapters read aloud, with every line on screen."),
                   10, row, text, spacing=16, margins=(32, 28, 32, 28))
        self.setLayout(lay)

        r.loaded.connect(self._on_loaded)
        r.sentenceChanged.connect(self._on_sentence)
        r.progress.connect(self._on_progress)
        r.stateChanged.connect(self._on_state)
        r.status.connect(self.status.set)
        self._render_text(-1)

    def _grab(self) -> None:
        if not self.app.bridge.connected:
            self.status.set("Firefox extension not connected (see Engines)", "error")
            return
        self.app.request_page()
        self.status.set("Getting the chapter from Firefox's current tab…", "info")

    def _paste(self) -> None:
        dlg = PasteDialog(self)
        if dlg.exec() and dlg.paragraphs():
            self.app.reader.load({"title": "Pasted text", "url": "", "paragraphs": dlg.paragraphs()}, autoplay=True)

    def _on_speed(self, v: int) -> None:
        sp = round(v / 100, 2)
        self.speed_val.setText(f"{sp:.2f}×")
        self.app.settings.set("read", "speed", sp)

    def _on_voice(self, _i: int) -> None:
        self.app.settings.set("read", "voice", self.voice.currentData())
        self.app.reader.invalidate_audio()

    def _on_loaded(self, page: dict) -> None:
        r = self.app.reader
        self.title.setText(page.get("title") or "Untitled chapter")
        host = urlparse(page.get("url", "")).hostname or "pasted"
        words = sum(len(s.text.split()) for s in r.sentences)
        mins = max(1, round(words / (165 * r.speed)))
        nxt = " · next chapter found" if page.get("nextUrl") else ""
        self.meta.setText(f"{host} · {len(r.sentences)} sentences · about {mins} min{nxt}")
        self.position.setText(f"0 / {len(r.sentences)}")
        self.bar.setValue(0)
        self._render_text(-1)

    def _on_sentence(self, i: int, _text: str, _para: int) -> None:
        n = len(self.app.reader.sentences)
        self.position.setText(f"{i + 1} / {n}")
        self.bar.setValue(int(1000 * i / max(1, n)))
        self._render_text(i)

    def _on_progress(self, p: float) -> None:
        r = self.app.reader
        n = max(1, len(r.sentences))
        self.bar.setValue(int(1000 * (r.index + p) / n))

    def _on_state(self, state: str) -> None:
        playing = state in ("playing", "loading")
        self.play_btn.set_glyph("pause" if playing else "play")
        if state == "loading":
            self.status.set("Preparing voice…", "info")
        elif state == "playing":
            self.status.set("Reading", "ok")
        elif state == "paused":
            self.status.set("Paused", "info")

    def _render_text(self, current: int) -> None:
        r = self.app.reader
        if not r.sentences:
            self.text.setHtml(f"<p style='color:{theme.TEXT_FAINT}'>The chapter text will appear here.</p>")
            return
        parts, para = [], -1
        for i, s in enumerate(r.sentences):
            if s.paragraph != para:
                if para != -1:
                    parts.append("</p>")
                parts.append("<p style='margin-top:0px; margin-bottom:14px;'>")
                para = s.paragraph
            color = theme.TEXT if i == current else (theme.TEXT_MUTED if i > current else theme.TEXT_FAINT)
            style = f"color:{color}; text-decoration:none;"
            if i == current:
                style += f" background-color:rgba(233,179,95,0.22);"
            parts.append(f"<a name='s{i}' href='#{i}' style='{style}'>{html.escape(s.text)}</a> ")
        parts.append("</p>")
        self.text.setHtml(f"<div style='font-size:11.5pt; line-height:160%'>{''.join(parts)}</div>")
        if current >= 0:
            self.text.scrollToAnchor(f"s{max(0, current - 2)}")


# ═══════════════════════════════════════════════════════════════════════════
class SubtitlePreview(QWidget):
    """A painted 'game scene' with the subtitle style applied on top."""

    SAMPLE = words_of("She lowered the lantern and whispered,") + words_of("“We're not alone down here.”", "dim")

    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.renderer = SubtitleRenderer(settings.section("overlay"))
        self.setMinimumHeight(300)
        settings.changed.connect(lambda sec, *_: sec == "overlay" and self.update())

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = QPainterPath()
        clip.addRoundedRect(r, 5, 5)
        p.setClipPath(clip)
        # dusk sky
        sky = QLinearGradient(r.topLeft(), r.bottomLeft())
        sky.setColorAt(0.0, QColor("#1D2733"))
        sky.setColorAt(0.55, QColor("#4A4A57"))
        sky.setColorAt(0.8, QColor("#B9785A"))
        sky.setColorAt(1.0, QColor("#2A1E1C"))
        p.fillRect(r, sky)
        sun = QRadialGradient(QPointF(r.width() * 0.68, r.height() * 0.7), r.height() * 0.45)
        sun.setColorAt(0.0, QColor(255, 196, 130, 150))
        sun.setColorAt(1.0, QColor(255, 196, 130, 0))
        p.fillRect(r, sun)
        # hills
        for i, (color, base, amp) in enumerate((("#2B2630", 0.70, 0.08), ("#1E1B22", 0.80, 0.06), ("#141216", 0.90, 0.05))):
            path = QPainterPath(QPointF(r.left(), r.bottom()))
            steps = 14
            for k in range(steps + 1):
                x = r.left() + r.width() * k / steps
                y = r.top() + r.height() * (base - amp * (0.5 + 0.5 * ((k * (i + 3)) % 5) / 4))
                path.lineTo(x, y)
            path.lineTo(r.right(), r.bottom())
            p.fillPath(path, QColor(color))
        p.drawTiledPixmap(r.toRect(), theme.grain_pixmap(160, 7))
        # faux HUD
        p.setPen(QColor(255, 255, 255, 120))
        p.setFont(theme.font("display", 8.5))
        p.drawText(r.adjusted(14, 10, -14, -10), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, "♥ ♥ ♥ ♥ ♡")
        p.drawText(r.adjusted(14, 10, -14, -10), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop, "Day 12 · 18:42")
        scale = max(0.45, min(1.0, self.width() / 1100))
        area = r.adjusted(r.width() * 0.08, 16, -r.width() * 0.08, -r.height() * 0.06)
        self.renderer.paint(p, area, self.SAMPLE, None, 1.0, scale)
        p.end()


class OverlayPage(QWidget):
    FONTS = ["Segoe UI Variable Display", "Segoe UI", "Bahnschrift", "Georgia", "Cambria",
             "Verdana", "Trebuchet MS", "Cascadia Code", "Consolas", "Arial"]
    COLORS = ["#F6F1E7", "#FFFFFF", "#FFE08A", "#BFE3C6", "#A9D4FF", "#F2B8C6"]

    def __init__(self, app: "ReadlitApp"):
        super().__init__()
        self.app = app
        s = app.settings
        o = s.section("overlay")

        # Preview card
        self.preview = SubtitlePreview(s)
        self.move_btn = button("Move & resize", "primary", "unlock", app.overlay.toggle_locked)
        reset = button("Reset position", None, "refresh", app.overlay.reset_position)
        test = button("Show test line", "ghost", "text", app.overlay.show_test)
        self.shown = Toggle(o["visible"])
        self.shown.toggled.connect(app.overlay.set_shown)
        preview = Card("Preview", "Overlay")
        preview.add(self.preview, hbox(self.move_btn, reset, test, None),
                    SettingRow("Show overlay", self.shown,
                               f"{HOTKEYS['toggle_overlay'][2]} hides it, {HOTKEYS['toggle_lock'][2]} unlocks it to move."))

        # Style card
        self.font_box = QComboBox()
        installed = set(QFontDatabase.families())
        for f in self.FONTS:
            if f in installed:
                self.font_box.addItem(f, f)
        if self.font_box.findData(o["font_family"]) < 0:
            self.font_box.insertItem(0, o["font_family"], o["font_family"])
        self.font_box.setCurrentIndex(max(0, self.font_box.findData(o["font_family"])))
        self.font_box.currentIndexChanged.connect(lambda _i: s.set("overlay", "font_family", self.font_box.currentData()))
        self.font_box.setFixedWidth(180)

        self.size_val = label(f"{o['font_size']} px", "value")
        size = slider(14, 72, int(o["font_size"]))
        size.valueChanged.connect(lambda v: (s.set("overlay", "font_size", v), self.size_val.setText(f"{v} px")))
        s.changed.connect(lambda sec, key, v: sec == "overlay" and key == "font_size" and (
            size.blockSignals(True), size.setValue(int(v)), size.blockSignals(False), self.size_val.setText(f"{v} px")))

        weight = Segmented([(400, "Regular"), (600, "Semibold"), (700, "Bold")], int(o["font_weight"]))
        weight.changed.connect(lambda v: s.set("overlay", "font_weight", v))

        swatches = hbox(spacing=6)
        self.swatches: list[Swatch] = []
        for c in self.COLORS:
            sw = Swatch(c)
            sw.setChecked(c.lower() == o["text_color"].lower())
            sw.clicked.connect(lambda _=False, col=c: self._set_color(col))
            self.swatches.append(sw)
            swatches.addWidget(sw)
        custom = button("", "ghost", "", self._pick_color, "Custom color")
        swatches.addWidget(custom)
        colors_w = QWidget()
        colors_w.setLayout(swatches)

        self.outline_val = label(f"{o['outline_width']:.1f}", "value")
        outline = slider(0, 60, int(o["outline_width"] * 10))
        outline.valueChanged.connect(lambda v: (s.set("overlay", "outline_width", v / 10), self.outline_val.setText(f"{v / 10:.1f}")))

        self.bg_val = label(f"{int(o['bg_opacity'] * 100)}%", "value")
        bg = slider(0, 100, int(o["bg_opacity"] * 100))
        bg.valueChanged.connect(lambda v: (s.set("overlay", "bg_opacity", v / 100), self.bg_val.setText(f"{v}%")))

        lines = Segmented([(1, "1"), (2, "2"), (3, "3")], int(o["max_lines"]))
        lines.changed.connect(lambda v: s.set("overlay", "max_lines", v))
        align = Segmented([("left", "Left"), ("center", "Center"), ("right", "Right")], o["align"])
        align.changed.connect(lambda v: s.set("overlay", "align", v))

        self.clear_val = label(f"{o['clear_after']:.0f} s", "value")
        clear = slider(2, 20, int(o["clear_after"]))
        clear.valueChanged.connect(lambda v: (s.set("overlay", "clear_after", float(v)), self.clear_val.setText(f"{v} s")))

        style = Card("Text style", "Look")
        style.add(SettingRow("Font", self.font_box),
                  SettingRow("Size", size, value_label=self.size_val),
                  SettingRow("Weight", weight),
                  SettingRow("Color", colors_w),
                  SettingRow("Outline", outline, value_label=self.outline_val),
                  SettingRow("Backdrop", bg, value_label=self.bg_val),
                  SettingRow("Lines", lines),
                  SettingRow("Align", align),
                  SettingRow("Fade after silence", clear, value_label=self.clear_val))

        row = hbox(preview, style, spacing=16)
        row.setStretch(0, 3)
        row.setStretch(1, 2)
        lay = vbox(page_header("Overlay", "Style your subtitles and put them anywhere on screen."),
                   10, row, None, spacing=16, margins=(32, 28, 32, 28))
        self.setLayout(lay)

        app.overlay.lockedChanged.connect(self._on_locked)
        app.overlay.visibilityChanged.connect(lambda v: (self.shown.blockSignals(True), self.shown.setChecked(v), self.shown.blockSignals(False)))
        self._on_locked(app.overlay.locked)

    def _set_color(self, color: str) -> None:
        self.app.settings.set("overlay", "text_color", color)
        for sw in self.swatches:
            sw.setChecked(sw.color.lower() == color.lower())

    def _pick_color(self) -> None:
        c = QColorDialog.getColor(QColor(self.app.settings.get("overlay", "text_color")), self, "Subtitle color")
        if c.isValid():
            self._set_color(c.name())

    def _on_locked(self, locked: bool) -> None:
        self.move_btn.setText("Move & resize" if locked else "Lock in place")
        self.move_btn.set_glyph("unlock" if locked else "lock")


# ═══════════════════════════════════════════════════════════════════════════
class ModelCard(Card):
    def __init__(self, app: "ReadlitApp", eyebrow: str, spec_fn, extra: QWidget | None = None):
        super().__init__(None, eyebrow)
        self.app = app
        self.spec_fn = spec_fn
        self.badge = Badge()
        self.header.addWidget(self.badge)
        self.title = label("", "h2")
        self.blurb = label("", "muted", wrap=True)
        self.size = label("", "faint")
        self.dl = button("Download model", "primary", "download", self._download)
        self.folder = button("Open folder", "ghost", "folder", lambda: open_folder(self.spec_fn().path))
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.hide()
        self.note = label("", "faint", wrap=True)
        self.add(self.title, self.blurb)
        if extra is not None:
            self.add(extra)
        self.add(hbox(self.dl, self.folder, None, self.size), self.bar, self.note)
        app.downloader.progress.connect(self._on_progress)
        app.downloader.finished.connect(self._on_finished)
        self.refresh()

    def refresh(self) -> None:
        spec = self.spec_fn()
        self.title.setText(spec.title)
        self.blurb.setText(spec.blurb)
        self.size.setText(spec.size_label)
        downloading = spec.key in self.app.downloader.active
        if not spec.package_ok():
            self.badge.set("Engine missing", "error")
            self.note.setText("This build doesn't include the engine.")
        elif spec.installed():
            self.badge.set("Ready", "ok")
            self.note.setText(f"Stored in {spec.path}")
        else:
            self.badge.set("Downloading" if downloading else "Not downloaded", "warn")
            self.note.setText("Downloads from GitHub releases into your local app data folder.")
        self.dl.setVisible(not spec.installed())
        self.dl.setEnabled(not downloading)
        self.bar.setVisible(downloading)

    def _download(self) -> None:
        spec = self.spec_fn()
        self.app.downloader.start(spec)
        self.refresh()

    def _on_progress(self, key: str, done: int, total: int) -> None:
        if key != self.spec_fn().key:
            return
        self.bar.show()
        self.bar.setValue(int(1000 * done / total) if total else 0)
        self.note.setText(f"Downloading… {done / 1e6:.0f} MB" + (f" of {total / 1e6:.0f} MB" if total else ""))

    def _on_finished(self, key: str, ok: bool, err: str) -> None:
        if key != self.spec_fn().key:
            return
        self.refresh()
        if not ok:
            self.note.setText(f"Download failed: {err}")


class EnginesPage(QWidget):
    def __init__(self, app: "ReadlitApp"):
        super().__init__()
        self.app = app
        s = app.settings

        self.stt = ModelCard(app, "Speech to text · live captions", stt_spec)
        test = button("Test sound", None, "volume", self._test_voice,
                      "Reads one sentence aloud so you can check your speakers")
        self.tts = ModelCard(app, "Text to speech · read aloud", tts_spec, hbox(test, None))

        # Extension card
        self.ext_badge = Badge()
        ext = Card(None, "Browser")
        ext.header.addWidget(self.ext_badge)
        steps = label(
            "1. In Firefox open <b>about:debugging#/runtime/this-firefox</b><br>"
            "2. Click <b>Load Temporary Add-on…</b><br>"
            "3. Pick <b>manifest.json</b> in the extension folder (button below)<br>"
            "4. The badge above turns green when it connects.", "muted", wrap=True)
        steps.setTextFormat(Qt.TextFormat.RichText)
        ext.add(label("Firefox extension", "h2"),
                label("Lists the tabs playing video, mutes the others while you caption one, and sends "
                      "chapter text from novel sites.", "muted", wrap=True),
                steps,
                hbox(button("Open extension folder", None, "folder", lambda: open_folder(extension_dir())), None,
                     label(f"ws://127.0.0.1:{app.bridge.port}", "mono")))

        # Hotkeys card
        keys = Card(None, "Hotkeys")
        keys.add(label("Work everywhere, even inside games", "h2"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        for i, (action, (_m, _vk, text)) in enumerate(HOTKEYS.items()):
            chip = QLabel(text)
            chip.setStyleSheet(
                f"background:{theme.BG}; border:1px solid {theme.BORDER_STRONG}; border-radius:4px;"
                f"padding:3px 8px; font-family:'{theme.family('mono')}'; font-size:9pt; color:{theme.TEXT};")
            failed = action in app.hotkeys.failed
            grid.addWidget(label(DESCRIPTIONS[action] + ("  (taken by another app)" if failed else ""),
                                 "faint" if failed else "muted"), i, 0)
            grid.addWidget(chip, i, 1, Qt.AlignmentFlag.AlignRight)
        keys.add(grid)

        grid_cards = QGridLayout()
        grid_cards.setSpacing(16)
        for i, card in enumerate((self.stt, self.tts, ext, keys)):
            card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            grid_cards.addWidget(card, i // 2, i % 2)
        grid_cards.setColumnStretch(0, 1)
        grid_cards.setColumnStretch(1, 1)
        self.get_all = button("Download both models · about 1 GB", "primary", "download", self._download_all)
        lay = vbox(page_header("Engines", "Everything runs on your PC. No audio or text leaves your machine."),
                   hbox(self.get_all, None), grid_cards, None, spacing=16, margins=(32, 28, 32, 28))
        self.setLayout(lay)

        app.bridge.connectedChanged.connect(self._on_conn)
        app.downloader.finished.connect(lambda *_: self._update_get_all())
        self._on_conn(app.bridge.connected)
        self._update_get_all()

    def _download_all(self) -> None:
        for card in (self.stt, self.tts):
            if not card.spec_fn().installed():
                card._download()
        self._update_get_all()

    def _update_get_all(self) -> None:
        missing = [c for c in (self.stt, self.tts) if not c.spec_fn().installed()]
        self.get_all.setVisible(bool(missing))
        self.get_all.setEnabled(not any(c.spec_fn().key in self.app.downloader.active for c in missing))

    def _test_voice(self) -> None:
        self.app.reader.load({"title": "Sound test", "url": "", "paragraphs": [
            "Hi, this is Readlit. If you can hear me, the voice is working."]}, autoplay=True)

    def _on_conn(self, connected: bool) -> None:
        self.ext_badge.set("Connected" if connected else "Waiting", "ok" if connected else "warn")

    def showEvent(self, e):  # noqa: N802
        self.stt.refresh()
        self.tts.refresh()
        self._update_get_all()
        super().showEvent(e)


__all__ = ["ListenPage", "ReadPage", "OverlayPage", "EnginesPage", "MODELS_DIR", "Word"]
