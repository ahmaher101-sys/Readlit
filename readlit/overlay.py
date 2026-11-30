"""The transparent subtitle overlay and the renderer it shares with the preview."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import (
    QColor, QCursor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen,
)
from PySide6.QtWidgets import QMenu, QWidget

from . import theme, win32
from .settings import Settings


@dataclass
class Word:
    text: str
    kind: str = "normal"  # normal | dim | accent


def words_of(text: str, kind: str = "normal") -> list[Word]:
    return [Word(w, kind) for w in text.split()]


class SubtitleRenderer:
    """Lays out words into rows and paints them TV-subtitle style."""

    def __init__(self, style: dict):
        self.style = style

    def _font(self, scale: float) -> QFont:
        s = self.style
        f = QFont(s["font_family"])
        f.setPixelSize(max(8, round(s["font_size"] * scale)))
        f.setWeight(QFont.Weight(int(s["font_weight"])))
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        return f

    @staticmethod
    def _layout(words: list[Word], fm: QFontMetricsF, max_w: float) -> list[list[Word]]:
        space = fm.horizontalAdvance(" ")
        rows: list[list[Word]] = [[]]
        width = 0.0
        for w in words:
            ww = fm.horizontalAdvance(w.text)
            add = ww if not rows[-1] else space + ww
            if rows[-1] and width + add > max_w:
                rows.append([w])
                width = ww
            else:
                rows[-1].append(w)
                width += add
        return [r for r in rows if r]

    def paint(
        self,
        p: QPainter,
        rect: QRectF,
        words: list[Word],
        progress: float | None = None,
        opacity: float = 1.0,
        scale: float = 1.0,
    ) -> QRectF | None:
        if not words or opacity <= 0.01:
            return None
        s = self.style
        font = self._font(scale)
        fm = QFontMetricsF(font)
        pad_x = round(fm.height() * 0.55)
        pad_y = round(fm.height() * 0.2)
        rows = self._layout(words, fm, rect.width() - pad_x * 2 - 4)
        n = max(1, int(s["max_lines"]))
        if len(rows) > n:
            if progress is None:
                rows = rows[-n:]
            else:
                start = min(len(rows) - n, int(progress * (len(rows) - n + 1)))
                rows = rows[start:start + n]
        space = fm.horizontalAdvance(" ")
        widths = [sum(fm.horizontalAdvance(w.text) for w in r) + space * (len(r) - 1) for r in rows]
        line_h = fm.height() * 1.06
        block_w = max(widths) + pad_x * 2
        block_h = len(rows) * line_h + pad_y * 2

        align = s["align"]
        if align == "left":
            bx = rect.left() + 2
        elif align == "right":
            bx = rect.right() - block_w - 2
        else:
            bx = rect.center().x() - block_w / 2
        anchor = s.get("anchor", "bottom")
        if anchor == "top":
            by = rect.top() + 2
        elif anchor == "center":
            by = rect.center().y() - block_h / 2
        else:
            by = rect.bottom() - block_h - 2
        block = QRectF(bx, by, block_w, block_h)

        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        if s["bg_opacity"] > 0:
            bg = QColor(s["bg_color"])
            bg.setAlphaF(max(0.0, min(1.0, s["bg_opacity"] * opacity)))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(block, 6 * scale, 6 * scale)

        all_path = QPainterPath()
        by_kind: dict[str, QPainterPath] = {}
        for i, (row, rw) in enumerate(zip(rows, widths)):
            if align == "left":
                x = bx + pad_x
            elif align == "right":
                x = bx + block_w - pad_x - rw
            else:
                x = bx + (block_w - rw) / 2
            baseline = by + pad_y + i * line_h + (line_h - fm.height()) / 2 + fm.ascent()
            for w in row:
                path = by_kind.setdefault(w.kind, QPainterPath())
                path.addText(x, baseline, font, w.text)
                all_path.addText(x, baseline, font, w.text)
                x += fm.horizontalAdvance(w.text) + space

        shadow = QColor(0, 0, 0)
        shadow.setAlphaF(0.35 * opacity)
        p.fillPath(all_path.translated(0, 2 * scale), shadow)

        ow = float(s["outline_width"]) * scale
        if ow > 0:
            oc = QColor(s["outline_color"])
            oc.setAlphaF(opacity)
            pen = QPen(oc, ow * 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.strokePath(all_path, pen)

        base = QColor(s["text_color"])
        for kind, path in by_kind.items():
            c = QColor(s["accent_color"]) if kind == "accent" else QColor(base)
            c.setAlphaF((0.6 if kind == "dim" else 1.0) * opacity)
            p.fillPath(path, c)
        p.restore()
        return block


class OverlayWindow(QWidget):
    """Frameless, transparent, always-on-top subtitle window.

    Locked: click-through, invisible except for the text.
    Unlocked: drag anywhere to move, drag edges to resize, Ctrl+wheel for size.
    """

    lockedChanged = Signal(bool)
    visibilityChanged = Signal(bool)
    openSettings = Signal()

    EDGE = 10
    SAMPLE = "Subtitles show up here. Drag me anywhere, and pull the edges to resize."

    def __init__(self, settings: Settings):
        super().__init__(None)
        self.settings = settings
        self.style = settings.section("overlay")
        self.renderer = SubtitleRenderer(self.style)
        self._words: list[Word] = []
        self._progress: float | None = None
        self._opacity = 1.0
        self._hover = False

        self.setWindowTitle("Readlit Overlay")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.NoDropShadowWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setMinimumSize(240, 70)
        self._restore_geometry()

        self._fade = QVariantAnimation(self)
        self._fade.setDuration(450)
        self._fade.valueChanged.connect(self._on_fade)
        self._fade.finished.connect(self._on_fade_done)

        self._clear_timer = QTimer(self)
        self._clear_timer.setSingleShot(True)
        self._clear_timer.timeout.connect(self.fade_out)

        self._top_timer = QTimer(self)
        self._top_timer.setInterval(2000)
        self._top_timer.timeout.connect(self._keep_on_top)
        self._top_timer.start()

        settings.changed.connect(self._on_setting)

    # ── geometry ──
    def _restore_geometry(self) -> None:
        geo = self.style.get("geometry")
        screen = QGuiApplication.primaryScreen().availableGeometry()
        if geo and QGuiApplication.screenAt(QPoint(geo[0] + 20, geo[1] + 20)) is not None:
            self.setGeometry(QRect(*geo))
            return
        w = int(min(1100, screen.width() * 0.62))
        h = 170
        self.setGeometry(screen.center().x() - w // 2, screen.bottom() - h - 80, w, h)

    def reset_position(self) -> None:
        self.settings.set("overlay", "geometry", None)
        self.style["geometry"] = None
        self._restore_geometry()

    def _save_geometry(self) -> None:
        g = self.geometry()
        self.settings.set("overlay", "geometry", [g.x(), g.y(), g.width(), g.height()])

    def moveEvent(self, e):  # noqa: N802
        self._save_geometry()
        super().moveEvent(e)

    def resizeEvent(self, e):  # noqa: N802
        self._save_geometry()
        super().resizeEvent(e)

    # ── lifecycle ──
    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        hwnd = int(self.winId())
        win32.make_overlay(hwnd)
        win32.set_click_through(hwnd, self.locked)

    def _keep_on_top(self) -> None:
        if self.isVisible():
            win32.reassert_topmost(int(self.winId()))

    # ── state ──
    @property
    def locked(self) -> bool:
        return bool(self.style["locked"])

    def set_locked(self, locked: bool) -> None:
        self.settings.set("overlay", "locked", locked)
        win32.set_click_through(int(self.winId()), locked)
        if not locked and not self.isVisible():
            self.set_shown(True)
        self.update()
        self.lockedChanged.emit(locked)

    def toggle_locked(self) -> None:
        self.set_locked(not self.locked)

    def set_shown(self, shown: bool) -> None:
        self.settings.set("overlay", "visible", shown)
        self.setVisible(shown)
        self.visibilityChanged.emit(shown)

    def toggle_shown(self) -> None:
        self.set_shown(not self.isVisible())

    def _on_setting(self, section: str, key: str, _value) -> None:
        if section == "overlay" and key not in ("geometry", "locked", "visible"):
            self.update()

    # ── content ──
    def _set_words(self, words: list[Word], progress: float | None = None, hold: bool = False) -> None:
        self._words = words
        self._progress = progress
        if self._fade.state() == QVariantAnimation.State.Running:
            self._fade.stop()
        self._opacity = 1.0
        if hold:
            self._clear_timer.stop()
        else:
            self._clear_timer.start(int(float(self.style["clear_after"]) * 1000))
        self.update()

    def set_live(self, history: list[str], partial: str) -> None:
        words: list[Word] = []
        for line in history:
            words += words_of(line)
        words += words_of(partial, "dim")
        self._set_words(words)

    def set_sentence(self, text: str, progress: float | None = 0.0) -> None:
        self._set_words(words_of(text), progress, hold=True)

    def set_progress(self, progress: float) -> None:
        self._progress = progress
        self.update()

    def show_test(self) -> None:
        self._set_words(words_of("The rain had not stopped for three days, and the city"), None)
        self._words += words_of("hummed beneath it like an engine.", "dim")
        self.update()

    def clear(self) -> None:
        self._words = []
        self.update()

    def fade_out(self) -> None:
        if not self._words:
            return
        self._fade.stop()
        self._fade.setStartValue(self._opacity)
        self._fade.setEndValue(0.0)
        self._fade.start()

    def _on_fade(self, v) -> None:
        self._opacity = float(v)
        self.update()

    def _on_fade_done(self) -> None:
        if self._opacity <= 0.01:
            self._words = []
            self._opacity = 1.0
            self.update()

    # ── painting ──
    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        r = QRectF(self.rect())
        if not self.locked:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            box = r.adjusted(1, 1, -1, -1)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.qcolor(theme.ACCENT, 0.07))
            p.drawRoundedRect(box, 6, 6)
            pen = QPen(theme.qcolor(theme.ACCENT, 0.9), 1.5, Qt.PenStyle.DashLine)
            pen.setDashPattern([5, 4])
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box, 6, 6)
            # corner handles
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.qcolor(theme.ACCENT))
            for cx, cy in ((box.left(), box.top()), (box.right(), box.top()),
                           (box.left(), box.bottom()), (box.right(), box.bottom())):
                p.drawRoundedRect(QRectF(cx - 4, cy - 4, 8, 8), 2, 2)
            # hint chip
            f = theme.font("display", 9, QFont.Weight.DemiBold)
            p.setFont(f)
            hint = "Drag to move  ·  Edges resize  ·  Ctrl+Wheel size  ·  Ctrl+Alt+L lock"
            fm = QFontMetricsF(f)
            cw = fm.horizontalAdvance(hint) + 20
            chip = QRectF(r.center().x() - cw / 2, 10, cw, fm.height() + 10)
            p.setBrush(theme.qcolor("#000000", 0.6))
            p.drawRoundedRect(chip, 5, 5)
            p.setPen(theme.qcolor(theme.ACCENT))
            p.drawText(chip, Qt.AlignmentFlag.AlignCenter, hint)

        words = self._words or ([] if self.locked else words_of(self.SAMPLE))
        area = r.adjusted(12, 12, -12, -12)
        if not self.locked:
            area.setTop(area.top() + 30)
        self.renderer.paint(p, area, words, self._progress, self._opacity if self._words else 1.0)
        p.end()

    # ── interaction (unlocked only) ──
    def _edges(self, pos: QPoint) -> Qt.Edge:
        m = self.EDGE
        e = Qt.Edge(0)
        if pos.x() <= m:
            e |= Qt.Edge.LeftEdge
        elif pos.x() >= self.width() - m:
            e |= Qt.Edge.RightEdge
        if pos.y() <= m:
            e |= Qt.Edge.TopEdge
        elif pos.y() >= self.height() - m:
            e |= Qt.Edge.BottomEdge
        return e

    def mouseMoveEvent(self, e):  # noqa: N802
        if self.locked:
            return
        edges = self._edges(e.position().toPoint())
        L, R, T, B = Qt.Edge.LeftEdge, Qt.Edge.RightEdge, Qt.Edge.TopEdge, Qt.Edge.BottomEdge
        if edges in (L | T, R | B):
            shape = Qt.CursorShape.SizeFDiagCursor
        elif edges in (R | T, L | B):
            shape = Qt.CursorShape.SizeBDiagCursor
        elif edges in (L, R):
            shape = Qt.CursorShape.SizeHorCursor
        elif edges in (T, B):
            shape = Qt.CursorShape.SizeVerCursor
        else:
            shape = Qt.CursorShape.SizeAllCursor
        self.setCursor(QCursor(shape))

    def mousePressEvent(self, e):  # noqa: N802
        if self.locked or e.button() != Qt.MouseButton.LeftButton:
            return
        edges = self._edges(e.position().toPoint())
        handle = self.windowHandle()
        if edges != Qt.Edge(0):
            handle.startSystemResize(edges)
        else:
            handle.startSystemMove()

    def wheelEvent(self, e):  # noqa: N802
        if self.locked or not (e.modifiers() & Qt.KeyboardModifier.ControlModifier):
            return
        step = 1 if e.angleDelta().y() > 0 else -1
        size = max(12, min(96, int(self.style["font_size"]) + step * 2))
        self.settings.set("overlay", "font_size", size)

    def contextMenuEvent(self, e):  # noqa: N802
        if self.locked:
            return
        m = QMenu(self)
        m.addAction("Lock in place", lambda: self.set_locked(True))
        m.addAction("Reset position", self.reset_position)
        m.addAction("Style…", self.openSettings.emit)
        m.addSeparator()
        m.addAction("Hide overlay", lambda: self.set_shown(False))
        m.exec(e.globalPos())
