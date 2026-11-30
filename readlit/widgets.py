"""Reusable styled widgets: cards, toggles, segmented controls, icons, meters."""
from __future__ import annotations

from typing import Callable, Sequence

from PySide6.QtCore import (
    Property, QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, Signal,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from . import theme


def label(text: str = "", role: str | None = None, wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if role:
        lb.setProperty("role", role)
    lb.setWordWrap(wrap)
    return lb


def button(text: str, kind: str | None = None, icon: str | None = None,
           on_click: Callable | None = None, tip: str | None = None) -> QPushButton:
    b = IconButton(text, icon) if icon else QPushButton(text)
    if kind:
        b.setProperty("kind", kind)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if on_click:
        b.clicked.connect(on_click)
    if tip:
        b.setToolTip(tip)
    return b


def restyle(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def hbox(*items, spacing: int = 8, margins=(0, 0, 0, 0)) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for it in items:
        _add(lay, it)
    return lay


def vbox(*items, spacing: int = 8, margins=(0, 0, 0, 0)) -> QVBoxLayout:
    lay = QVBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for it in items:
        _add(lay, it)
    return lay


def _add(lay, it) -> None:
    if it is None:
        lay.addStretch(1)
    elif isinstance(it, int):
        lay.addSpacing(it)
    elif isinstance(it, QWidget):
        lay.addWidget(it)
    else:
        lay.addLayout(it)


def divider() -> QFrame:
    f = QFrame()
    f.setObjectName("Divider")
    return f


class Card(QFrame):
    """Surface panel with an optional eyebrow + title header."""

    def __init__(self, title: str | None = None, eyebrow: str | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        # Width comes from the parent layout's stretch factors, never from content,
        # so long labels wrap instead of pushing the page wider than the window.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(18, 16, 18, 18)
        self.body.setSpacing(12)
        self.header = QHBoxLayout()
        self.header.setSpacing(8)
        if title or eyebrow:
            col = QVBoxLayout()
            col.setSpacing(2)
            if eyebrow:
                col.addWidget(label(eyebrow.upper(), "eyebrow"))
            if title:
                col.addWidget(label(title, "h2"))
            self.header.addLayout(col)
            self.header.addStretch(1)
            self.body.addLayout(self.header)

    def add(self, *items) -> None:
        for it in items:
            _add(self.body, it)


class IconButton(QPushButton):
    """Push button that draws a Segoe Fluent glyph left of its text."""

    def __init__(self, text: str, glyph: str, parent=None):
        super().__init__(text, parent)
        self.glyph = theme.ICON.get(glyph, glyph)
        self._pad = 22 if text else 0
        if not text:
            self.setFixedSize(34, 34)

    def set_glyph(self, glyph: str) -> None:
        self.glyph = theme.ICON.get(glyph, glyph)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        s = super().sizeHint()
        return QSize(s.width() + self._pad, max(s.height(), 34))

    def paintEvent(self, e):  # noqa: N802
        text = self.text()
        if text:
            self.setText("")
        super().paintEvent(e)
        if text:
            self.setText(text)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        color = self.palette().buttonText().color()
        kind = self.property("kind")
        if kind == "primary":
            color = QColor(theme.ACCENT_INK)
        elif kind == "danger":
            color = QColor(theme.DANGER)
        elif kind == "ghost" and not self.underMouse():
            color = QColor(theme.TEXT_MUTED)
        if not self.isEnabled():
            color = QColor(theme.TEXT_FAINT)
        p.setPen(color)
        if not text:
            p.setFont(theme.icon_font(11))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.glyph)
            return
        fm_icon = theme.icon_font(10)
        f = self.font()
        if kind == "primary":
            f.setWeight(QFont.Weight.DemiBold)
        else:
            f.setWeight(QFont.Weight.Medium)
        tw = self.fontMetrics().horizontalAdvance(text)
        total = 16 + 8 + tw
        x = (self.width() - total) / 2
        p.setFont(fm_icon)
        p.drawText(QRectF(x, 0, 16, self.height()), Qt.AlignmentFlag.AlignCenter, self.glyph)
        p.setFont(f)
        p.drawText(QRectF(x + 24, 0, tw + 4, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)


class Glyph(QLabel):
    def __init__(self, glyph: str, size: float = 12, color: str = theme.TEXT_MUTED):
        super().__init__(theme.ICON.get(glyph, glyph))
        self.setFont(theme.icon_font(size))
        self.setStyleSheet(f"color: {color}; background: transparent;")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def set(self, glyph: str, color: str | None = None) -> None:
        self.setText(theme.ICON.get(glyph, glyph))
        if color:
            self.setStyleSheet(f"color: {color}; background: transparent;")


class Toggle(QAbstractButton):
    """Small switch, 34×18, animated knob."""

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(36, 20)
        self._pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def get_knob(self) -> float:
        return self._pos

    def set_knob(self, v: float) -> None:
        self._pos = v
        self.update()

    knob = Property(float, get_knob, set_knob)

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        off = QColor(theme.SURFACE_3)
        on = QColor(theme.ACCENT)
        t = self._pos
        track = QColor(
            int(off.red() + (on.red() - off.red()) * t),
            int(off.green() + (on.green() - off.green()) * t),
            int(off.blue() + (on.blue() - off.blue()) * t),
        )
        p.setPen(QPen(QColor(theme.BORDER_STRONG) if t < 0.5 else QColor(theme.ACCENT_PRESS), 1))
        p.setBrush(track)
        p.drawRoundedRect(r, 5, 5)
        k = self.height() - 6
        x = 3 + (self.width() - 6 - k) * t
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.ACCENT_INK) if t > 0.5 else QColor(theme.TEXT))
        p.drawRoundedRect(QRectF(x, 3, k, k), 3, 3)


class Segmented(QFrame):
    changed = Signal(object)

    def __init__(self, options: Sequence[tuple[object, str]], value=None, parent=None):
        super().__init__(parent)
        self.setObjectName("Segmented")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[object, QPushButton] = {}
        for val, text in options:
            b = QPushButton(text)
            b.setProperty("kind", "seg")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, v=val: self.changed.emit(v))
            self.group.addButton(b)
            lay.addWidget(b)
            self.buttons[val] = b
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        if value is not None:
            self.set_value(value)

    def set_value(self, value) -> None:
        b = self.buttons.get(value)
        if b:
            b.setChecked(True)

    def value(self):
        for v, b in self.buttons.items():
            if b.isChecked():
                return v
        return None


class StatusDot(QWidget):
    COLORS = {"ok": theme.LIVE, "warn": theme.ACCENT, "error": theme.DANGER, "info": theme.TEXT_FAINT}

    def __init__(self, level: str = "info"):
        super().__init__()
        self.level = level
        self.setFixedSize(10, 10)

    def set_level(self, level: str) -> None:
        self.level = level
        self.update()

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QColor(self.COLORS.get(self.level, theme.TEXT_FAINT))
        halo = QColor(c)
        halo.setAlphaF(0.25)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QRectF(0, 0, 10, 10))
        p.setBrush(c)
        p.drawEllipse(QRectF(2.5, 2.5, 5, 5))


class StatusLine(QWidget):
    def __init__(self, text: str = "", level: str = "info"):
        super().__init__()
        self.dot = StatusDot(level)
        self.text = label(text, "muted")
        lay = hbox(self.dot, self.text, None, spacing=8)
        self.setLayout(lay)

    def set(self, text: str, level: str = "info") -> None:
        self.text.setText(text)
        self.dot.set_level(level)


class LevelMeter(QWidget):
    """Segmented VU-style meter."""

    def __init__(self, segments: int = 24):
        super().__init__()
        self.segments = segments
        self.value = 0.0
        self.setFixedHeight(8)
        self.setMinimumWidth(120)

    def set_value(self, v: float) -> None:
        self.value = self.value * 0.5 + v * 0.5 if v < self.value else v
        self.update()

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        gap = 3
        w = (self.width() - gap * (self.segments - 1)) / self.segments
        lit = round(self.value * self.segments)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(self.segments):
            if i < lit:
                c = QColor(theme.LIVE if i < self.segments * 0.75 else theme.ACCENT)
            else:
                c = QColor(theme.SURFACE_3)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(i * (w + gap), 0, w, self.height()), 1.5, 1.5)


class SettingRow(QWidget):
    """Label (+ optional hint) on the left, control on the right."""

    def __init__(self, title: str, control: QWidget | None = None, hint: str | None = None,
                 value_label: QLabel | None = None):
        super().__init__()
        top = hbox(label(title), None, spacing=6)
        if value_label is not None:
            top.addWidget(value_label)
        row = QHBoxLayout()
        row.setSpacing(16)
        row.addLayout(top, 1)
        if control is not None:
            row.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        lay.addLayout(row)
        if hint:  # full width under the row, so wide controls never squeeze it
            lay.addWidget(label(hint, "faint", wrap=True))


class Swatch(QAbstractButton):
    def __init__(self, color: str, size: int = 22):
        super().__init__()
        self.color = color
        self.setCheckable(True)
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(color)

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.isChecked():
            p.setPen(QPen(QColor(theme.ACCENT), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, 5, 5)
            r = r.adjusted(3, 3, -3, -3)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(QColor(self.color))
        p.drawRoundedRect(r, 3, 3)


class Badge(QLabel):
    STYLES = {
        "ok": (theme.LIVE, "rgba(127,184,154,0.12)", "rgba(127,184,154,0.35)"),
        "warn": (theme.ACCENT, "rgba(233,179,95,0.12)", "rgba(233,179,95,0.35)"),
        "error": (theme.DANGER, "rgba(226,109,95,0.12)", "rgba(226,109,95,0.35)"),
        "info": (theme.TEXT_MUTED, "rgba(255,255,255,0.04)", theme.BORDER_STRONG),
    }

    def __init__(self, text: str = "", level: str = "info"):
        super().__init__()
        self.set(text, level)

    def set(self, text: str, level: str = "info") -> None:
        fg, bg, border = self.STYLES.get(level, self.STYLES["info"])
        self.setText(text.upper())
        self.setStyleSheet(
            f"color:{fg}; background:{bg}; border:1px solid {border}; border-radius:4px;"
            f"padding:2px 7px; font-family:'{theme.family('display')}'; font-size:8pt; font-weight:600;"
            "letter-spacing:1px;"
        )
