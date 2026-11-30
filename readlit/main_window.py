"""Control window shell: textured background, sidebar navigation, page stack."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import (
    QAbstractButton, QFrame, QHBoxLayout, QMainWindow, QScrollArea, QStackedWidget, QVBoxLayout,
    QWidget,
)

from . import theme, win32
from .pages import EnginesPage, ListenPage, OverlayPage, ReadPage
from .widgets import Glyph, StatusLine, Toggle, hbox, label, vbox

if TYPE_CHECKING:
    from .app import ReadlitApp


def paint_logo(p: QPainter, r: QRectF) -> None:
    """Readlit mark: a dark tile holding two subtitle bars."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QColor(theme.BORDER_STRONG))
    p.setBrush(QColor(theme.SURFACE_2))
    rad = r.width() * 0.2
    p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)
    p.setPen(Qt.PenStyle.NoPen)
    w, h = r.width(), r.height()
    bar_h = h * 0.13
    p.setBrush(QColor(theme.ACCENT))
    p.drawRoundedRect(QRectF(r.left() + w * 0.2, r.top() + h * 0.5, w * 0.6, bar_h), bar_h / 3, bar_h / 3)
    p.setBrush(QColor(theme.TEXT))
    p.drawRoundedRect(QRectF(r.left() + w * 0.3, r.top() + h * 0.69, w * 0.4, bar_h), bar_h / 3, bar_h / 3)
    p.setBrush(QColor(theme.TEXT_FAINT))
    p.drawRoundedRect(QRectF(r.left() + w * 0.2, r.top() + h * 0.28, w * 0.18, bar_h * 0.8), bar_h / 3, bar_h / 3)
    p.restore()


def app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        paint_logo(p, QRectF(0, 0, size, size))
        p.end()
        icon.addPixmap(pm)
    return icon


class Logo(QWidget):
    def __init__(self, size: int = 30):
        super().__init__()
        self.setFixedSize(size, size)

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        paint_logo(p, QRectF(self.rect()))
        p.end()


class Root(QWidget):
    """Window background: charcoal, a faint warm glow, and film grain."""

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        r = self.rect()
        p.fillRect(r, QColor(theme.BG))
        glow = QRadialGradient(QPointF(r.width() * 0.85, -r.height() * 0.15), r.width() * 0.75)
        glow.setColorAt(0.0, QColor(233, 179, 95, 22))
        glow.setColorAt(1.0, QColor(233, 179, 95, 0))
        p.fillRect(r, glow)
        glow2 = QRadialGradient(QPointF(-r.width() * 0.1, r.height() * 1.1), r.width() * 0.6)
        glow2.setColorAt(0.0, QColor(127, 184, 154, 14))
        glow2.setColorAt(1.0, QColor(127, 184, 154, 0))
        p.fillRect(r, glow2)
        p.drawTiledPixmap(r, theme.grain_pixmap(160, 9))
        p.end()


class NavButton(QAbstractButton):
    def __init__(self, glyph: str, text: str):
        super().__init__()
        self.glyph = theme.ICON[glyph]
        self.setText(text)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(38)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(180, 38)

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0, 1, 0, -1)
        active = self.isChecked()
        hover = self.underMouse()
        if active or hover:
            p.setPen(QColor(theme.BORDER_STRONG) if active else Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.SURFACE_2) if active else QColor(255, 255, 255, 8))
            p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 5, 5)
        if active:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(QRectF(r.left() + 1, r.center().y() - 8, 3, 16), 1.5, 1.5)
        color = QColor(theme.TEXT if active else (theme.TEXT if hover else theme.TEXT_MUTED))
        p.setPen(QColor(theme.ACCENT) if active else color)
        p.setFont(theme.icon_font(11))
        p.drawText(QRectF(r.left() + 14, r.top(), 20, r.height()), Qt.AlignmentFlag.AlignCenter, self.glyph)
        p.setPen(color)
        p.setFont(theme.font("body", 10, QFont.Weight.DemiBold if active else QFont.Weight.Medium))
        p.drawText(QRectF(r.left() + 44, r.top(), r.width() - 48, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        p.end()


class MainWindow(QMainWindow):
    PAGES = [("listen", "Listen"), ("read", "Read"), ("overlay", "Overlay"), ("engines", "Engines"),
             ("storage", "Storage")]

    def __init__(self, app: "ReadlitApp"):
        super().__init__()
        self.app = app
        self.setWindowTitle("Readlit")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(1060, 700)
        self.resize(1240, 820)

        root = Root()
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── sidebar ──
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(232)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(16, 20, 16, 16)
        sl.setSpacing(4)
        word = label("Readlit")
        word.setStyleSheet(f"font-family:'{theme.family('display')}'; font-size:14pt; font-weight:600;")
        sl.addLayout(hbox(Logo(32), vbox(word, label("subtitles for everything", "faint"), spacing=0), None, spacing=10))
        sl.addSpacing(26)
        sl.addWidget(label("MODES", "eyebrow"))
        sl.addSpacing(4)

        self.stack = QStackedWidget()
        self.nav: list[NavButton] = []
        from .storage_page import StoragePage

        self.pages: list[QWidget] = [ListenPage(app), ReadPage(app), OverlayPage(app), EnginesPage(app)]
        self.pages.append(StoragePage(app))
        pages = self.pages
        for i, ((glyph, title), page) in enumerate(zip(self.PAGES, pages)):
            if i == 2:
                sl.addSpacing(14)
                sl.addWidget(label("SETUP", "eyebrow"))
                sl.addSpacing(4)
            btn = NavButton(glyph, title)
            btn.clicked.connect(lambda _=False, k=i: self.show_page(k))
            sl.addWidget(btn)
            self.nav.append(btn)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(page)
            self.stack.addWidget(scroll)
        sl.addStretch(1)

        # status block
        status = QFrame()
        status.setObjectName("Inset")
        st = QVBoxLayout(status)
        st.setContentsMargins(12, 12, 12, 12)
        st.setSpacing(10)
        self.ext_status = StatusLine("Extension waiting", "warn")
        self.overlay_status = StatusLine("", "info")
        self.lock_toggle = Toggle(not app.overlay.locked)
        self.lock_toggle.toggled.connect(lambda v: app.overlay.set_locked(not v))
        st.addWidget(label("STATUS", "eyebrow"))
        st.addWidget(self.ext_status)
        st.addWidget(self.overlay_status)
        st.addLayout(hbox(Glyph("unlock", 10, theme.TEXT_FAINT), label("Move overlay", "muted"), None, self.lock_toggle, spacing=8))
        sl.addWidget(status)

        outer.addWidget(side)
        outer.addWidget(self.stack, 1)

        app.bridge.connectedChanged.connect(self._on_ext)
        app.overlay.lockedChanged.connect(self._on_overlay)
        app.overlay.visibilityChanged.connect(lambda _v: self._on_overlay(app.overlay.locked))
        self._on_overlay(app.overlay.locked)
        self.show_page(int(app.settings.get("ui", "page")))

    def show_page(self, i: int) -> None:
        i = max(0, min(len(self.nav) - 1, i))
        self.nav[i].setChecked(True)
        self.stack.setCurrentIndex(i)
        self.app.settings.set("ui", "page", i)

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        win32.style_titlebar(int(self.winId()), theme.BG, theme.TEXT, theme.BORDER)

    def _on_ext(self, connected: bool) -> None:
        self.ext_status.set("Extension connected" if connected else "Extension waiting", "ok" if connected else "warn")

    def _on_overlay(self, locked: bool) -> None:
        if not self.app.overlay.isVisible():
            self.overlay_status.set("Overlay hidden", "info")
        else:
            self.overlay_status.set("Overlay locked" if locked else "Overlay movable", "ok" if locked else "warn")
        self.lock_toggle.blockSignals(True)
        self.lock_toggle.setChecked(not locked)
        self.lock_toggle.blockSignals(False)

    def closeEvent(self, e):  # noqa: N802
        self.app.quit()
        super().closeEvent(e)
