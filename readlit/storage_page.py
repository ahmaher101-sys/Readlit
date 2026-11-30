"""Storage page: every installed file with its size, delete buttons, uninstall."""
from __future__ import annotations

import os
import threading
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QLabel, QMessageBox, QSizePolicy, QVBoxLayout, QWidget

from . import storage, theme
from .pages import open_folder, page_header
from .settings import DATA_DIR
from .widgets import Card, Glyph, StatusLine, Toggle, button, divider, hbox, label, vbox

if TYPE_CHECKING:
    from .app import ReadlitApp

KIND_COLORS = {
    "model": theme.ACCENT,
    "env": theme.LIVE,
    "runtime": "#7EA6C9",
    "cache": "#A78BC4",
    "settings": theme.TEXT_MUTED,
    "app": "#C9A27E",
    "leftover": theme.DANGER,
}
KIND_LABELS = {
    "model": "AI models", "env": "Dev environment", "runtime": "App runtime", "cache": "Download cache",
    "settings": "Settings & log", "app": "Readlit.exe", "leftover": "Leftovers",
}


class _Worker(QObject):
    scanned = Signal(list)
    deleted = Signal(str, object)  # title, error|None

    def scan(self) -> None:
        threading.Thread(target=lambda: self.scanned.emit(storage.scan()), daemon=True).start()

    def delete(self, item: storage.Item) -> None:
        threading.Thread(target=lambda: self.deleted.emit(item.title, storage.delete(item)), daemon=True).start()


class UsageBar(QWidget):
    def __init__(self):
        super().__init__()
        self.parts: list[tuple[str, int]] = []
        self.setFixedHeight(12)

    def set_parts(self, parts: list[tuple[str, int]]) -> None:
        self.parts = [(k, s) for k, s in parts if s > 0]
        self.update()

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.SURFACE_3))
        p.drawRoundedRect(r, 3, 3)
        total = sum(s for _, s in self.parts) or 1
        x = r.left()
        gap = 2
        for i, (kind, size) in enumerate(self.parts):
            w = max(3.0, r.width() * size / total)
            if i == len(self.parts) - 1:
                w = r.right() - x
            p.setBrush(QColor(KIND_COLORS.get(kind, theme.TEXT_FAINT)))
            p.drawRoundedRect(QRectF(x, r.top(), max(1.0, w - gap), r.height()), 2, 2)
            x += w
        p.end()


class Dot(QWidget):
    def __init__(self, color: str, size: int = 9):
        super().__init__()
        self.color = color
        self.setFixedSize(size, size)

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.color))
        p.drawRoundedRect(QRectF(self.rect()), 2, 2)
        p.end()


class ElidedLabel(QLabel):
    def __init__(self, text: str, role: str = "faint"):
        super().__init__()
        self.full = text
        self.setProperty("role", role)
        self.setToolTip(text)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def resizeEvent(self, e):  # noqa: N802
        self.setText(QFontMetrics(self.font()).elidedText(self.full, Qt.TextElideMode.ElideMiddle, max(40, self.width())))
        super().resizeEvent(e)


class ItemRow(QWidget):
    def __init__(self, page: "StoragePage", item: storage.Item):
        super().__init__()
        self.item = item
        color = KIND_COLORS.get(item.kind, theme.TEXT_FAINT)
        title = label(item.title)
        title.setStyleSheet("font-weight:600;")
        detail = label(item.detail, "muted")
        path = ElidedLabel(str(item.path))
        text = vbox(hbox(title, None), detail, path, spacing=2)
        size = label(storage.human(item.size), "value")
        size.setMinimumWidth(70)
        size.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        folder = button("", "ghost", "folder", lambda: open_folder(item.path if item.path.is_dir() else item.path.parent),
                        "Open in Explorer")
        if item.action == "delete":
            act = button("Delete", "danger", None, lambda: page.ask_delete(item))
        elif item.action == "clear":
            act = button("Clear", "danger", None, lambda: page.ask_delete(item))
        else:
            act = Glyph("lock", 10, theme.TEXT_FAINT)
            act.setFixedWidth(64)
        act.setToolTip(item.note)
        lay = hbox(Dot(color), text, size, folder, act, spacing=12, margins=(4, 10, 0, 10))
        lay.setStretch(1, 1)
        lay.setAlignment(lay.itemAt(0).widget(), Qt.AlignmentFlag.AlignTop)
        self.setLayout(lay)
        self.setToolTip(item.note)


class StoragePage(QWidget):
    def __init__(self, app: "ReadlitApp"):
        super().__init__()
        self.app = app
        self.items: list[storage.Item] = []
        self.worker = _Worker()
        self.worker.scanned.connect(self._on_scanned)
        self.worker.deleted.connect(self._on_deleted)

        # Summary card
        self.total = label("…")
        self.total.setStyleSheet(f"font-family:'{theme.family('display')}'; font-size:24pt; font-weight:600;")
        self.bar = UsageBar()
        self.legend = hbox(spacing=18)
        legend_w = QWidget()
        legend_w.setLayout(self.legend)
        self.status = StatusLine("Scanning…")
        refresh = button("Refresh", "ghost", "refresh", self.refresh)
        data = button("Open data folder", None, "folder", lambda: open_folder(DATA_DIR))
        summary = Card(None, "On this PC")
        summary.header.addWidget(refresh)
        summary.add(hbox(self.total, label("used by Readlit", "muted"), None, data, spacing=10),
                    self.bar, legend_w, self.status)

        # Item list card
        self.list_card = Card("Installed files", "Everything Readlit added")
        self.rows = QVBoxLayout()
        self.rows.setSpacing(0)
        self.list_card.add(self.rows)

        # Uninstall card
        self.opt_exe = Toggle(False)
        exe = storage.portable_exe()
        uninstall = button("Uninstall Readlit…", "danger", None, self.ask_uninstall)
        danger = Card(None, "Remove everything")
        danger.add(label("Uninstall", "h2"),
                   label(f"Closes Readlit and deletes its whole data folder ({DATA_DIR}): models, settings and the "
                         "unpacked app. Readlit leaves nothing anywhere else. Remove the Firefox add-on in about:addons.",
                         "muted", wrap=True))
        if exe is not None:
            danger.add(hbox(label(f"Also delete Readlit.exe ({exe})", "muted"), None, self.opt_exe))
        danger.add(hbox(uninstall, None))

        lay = vbox(page_header("Storage", "Everything Readlit has put on your PC, with sizes, and one click to remove it."),
                   10, summary, self.list_card, danger, None, spacing=16, margins=(32, 28, 32, 28))
        self.setLayout(lay)
        app.downloader.finished.connect(lambda *_: self.refresh())

    # ── data ──
    def showEvent(self, e):  # noqa: N802
        self.refresh()
        super().showEvent(e)

    def refresh(self) -> None:
        self.status.set("Scanning…", "info")
        self.worker.scan()

    def _on_scanned(self, items: list) -> None:
        self.items = items
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, it in enumerate(items):
            if i:
                self.rows.addWidget(divider())
            self.rows.addWidget(ItemRow(self, it))
        if not items:
            self.rows.addWidget(label("Nothing installed yet.", "faint"))

        # Count shared runtime/cache in the bar but say so; app files are tiny.
        by_kind: dict[str, int] = {}
        for it in items:
            by_kind[it.kind] = by_kind.get(it.kind, 0) + it.size
        total = sum(by_kind.values())
        self.total.setText(storage.human(total))
        order = ["model", "env", "runtime", "cache", "settings", "app", "leftover"]
        self.bar.set_parts([(k, by_kind.get(k, 0)) for k in order])
        while self.legend.count():
            it = self.legend.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for k in order:
            if by_kind.get(k):
                cell = QWidget()
                cell.setLayout(hbox(Dot(KIND_COLORS[k], 8), label(KIND_LABELS[k], "muted"),
                                    label(storage.human(by_kind[k]), "faint"), spacing=6))
                self.legend.addWidget(cell)
        self.legend.addStretch(1)
        leftovers = by_kind.get("leftover", 0)
        if leftovers:
            self.status.set(f"{storage.human(leftovers)} of leftovers can be deleted safely.", "warn")
        else:
            self.status.set("No leftovers. Everything here is in use.", "ok")

    # ── actions ──
    def _confirm(self, title: str, text: str, ok: str) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(f"<b>{title}</b>")
        box.setInformativeText(text)
        yes = box.addButton(ok, QMessageBox.ButtonRole.DestructiveRole)
        yes.setProperty("kind", "danger")
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(QMessageBox.StandardButton.NoButton)
        box.exec()
        return box.clickedButton() is yes

    def ask_delete(self, item: storage.Item) -> None:
        verb = "Clear" if item.action == "clear" else "Delete"
        text = f"{item.detail}\n{item.path}\n\nFrees about {storage.human(item.size)}. {item.note}"
        if not self._confirm(f"{verb} {item.title.lower()}?", text, verb):
            return
        if item.kind == "model":
            self.app.listen.unload()
            self.app.reader.unload()
        self.status.set(f"{'Clearing' if verb == 'Clear' else 'Deleting'} {item.title.lower()}…", "info")
        self.worker.delete(item)

    def _on_deleted(self, title: str, error) -> None:
        if error:
            self.status.set(f"Couldn't remove {title.lower()}: {error}", "error")
        else:
            if title == "Settings":
                self.app.settings.reset()
            self.app.window.pages[3].stt.refresh()
            self.app.window.pages[3].tts.refresh()
        self.refresh()

    def ask_uninstall(self) -> None:
        targets = storage.uninstall_targets(self.opt_exe.isChecked())
        listing = "\n".join(f"•  {t}" for t in targets)
        if not self._confirm("Uninstall Readlit?",
                             f"Readlit will close, then these are permanently deleted:\n\n{listing}\n\n"
                             "This can't be undone. Models would need to be downloaded again.", "Uninstall"):
            return
        storage.launch_uninstaller(os.getpid(), targets)
        self.app.quit()
