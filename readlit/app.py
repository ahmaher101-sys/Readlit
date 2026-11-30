"""Application wiring: settings, bridge, overlay, pipelines, window, tray, hotkeys."""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

from . import log as logmod
from . import theme
from .bridge import Bridge
from .engines.models import Downloader
from .hotkeys import HotkeyManager
from .log import log
from .overlay import OverlayWindow
from .pipelines import ListenPipeline, ReaderPipeline
from .settings import Settings


class ReadlitApp:
    def __init__(self, argv: list[str], start_bridge: bool = True):
        logmod.setup()
        log.info("Readlit starting")
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        self.qt = QApplication(argv)
        self.qt.setApplicationName("Readlit")
        self.qt.setStyle("Fusion")
        self.qt.setQuitOnLastWindowClosed(False)
        theme.init_fonts()
        self.qt.setStyleSheet(theme.stylesheet())

        self.settings = Settings()
        self.bridge = Bridge()
        self.downloader = Downloader()
        self.overlay = OverlayWindow(self.settings)
        self.listen = ListenPipeline(self.settings, self.bridge)
        self.reader = ReaderPipeline(self.settings)
        self._history: list[str] = []

        # Hotkeys need a native window handle; use a hidden helper owned by Qt.
        self._hk_host = QWidget()
        self._hk_host.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.hotkeys = HotkeyManager(int(self._hk_host.winId()))
        self.hotkeys.triggered.connect(self._on_hotkey)
        if self.hotkeys.failed:
            log.warning("hotkeys already taken: %s", self.hotkeys.failed)

        from .main_window import MainWindow, app_icon

        self.qt.setWindowIcon(app_icon())
        self.window = MainWindow(self)
        self._make_tray(app_icon())

        self._wire()
        if start_bridge:
            self.bridge.start()
        if self.settings.get("overlay", "visible"):
            self.overlay.show()

    # ── wiring ──
    def _wire(self) -> None:
        self.listen.partial.connect(lambda t: self.overlay.set_live(self._history[-1:], t))
        self.listen.final.connect(self._on_final)
        self.listen.runningChanged.connect(lambda r: r or self._history.clear())
        self.overlay.openSettings.connect(lambda: (self.show_window(), self.window.show_page(2)))

        self.reader.sentenceChanged.connect(self._on_sentence)
        self.reader.progress.connect(self.overlay.set_progress)
        self.reader.stateChanged.connect(lambda s: s == "stopped" and self.overlay.fade_out())
        self.reader.finished.connect(self._on_chapter_end)
        self.bridge.pageText.connect(self._on_page_text)
        self.bridge.connectedChanged.connect(lambda c: log.info("extension %s", "connected" if c else "disconnected"))
        self.bridge.error.connect(lambda e: log.error("bridge: %s", e))

    def _on_final(self, text: str) -> None:
        self._history.append(text)
        self._history = self._history[-4:]
        self.overlay.set_live(self._history[-2:], "")

    def _on_sentence(self, index: int, text: str, paragraph: int) -> None:
        self.overlay.set_sentence(text, 0.0)
        page = self.reader.page
        if self.settings.get("read", "highlight_in_page") and page.get("tabId") is not None:
            self.bridge.send({"type": "highlight", "tabId": page["tabId"], "index": paragraph})

    def request_page(self) -> None:
        """Grab the chapter in Firefox's current tab and start reading it."""
        self.bridge.send({"type": "get_page_text", "autoplay": True})

    def _on_page_text(self, page: dict) -> None:
        if page.get("error"):
            log.warning("page_text: %s", page["error"])
            self.window.pages[1].status.set(page["error"], "error")
            return
        self.reader.load(page, autoplay=bool(page.get("autoplay")))
        if self.window.isVisible():
            self.window.show_page(1)

    def _on_chapter_end(self) -> None:
        page = self.reader.page
        if self.settings.get("read", "auto_next") and page.get("nextUrl") and page.get("tabId") is not None:
            self.bridge.send({"type": "open_url", "tabId": page["tabId"], "url": page["nextUrl"]})

    def _on_hotkey(self, action: str) -> None:
        if action == "toggle_lock":
            self.overlay.toggle_locked()
        elif action == "toggle_overlay":
            self.overlay.toggle_shown()
        elif action == "play_pause":
            self.reader.toggle()
        elif action == "next":
            self.reader.next()
        elif action == "prev":
            self.reader.prev()
        elif action == "listen":
            self.window.pages[0].toggle()

    # ── tray ──
    def _make_tray(self, icon) -> None:
        self.tray = QSystemTrayIcon(icon)
        self.tray.setToolTip("Readlit")
        menu = QMenu()
        menu.addAction("Open Readlit", self.show_window)
        self._lock_action = QAction("Move overlay", menu, checkable=True)
        self._lock_action.setChecked(not self.overlay.locked)
        self._lock_action.toggled.connect(lambda v: self.overlay.set_locked(not v))
        self.overlay.lockedChanged.connect(lambda locked: (self._lock_action.blockSignals(True),
                                                           self._lock_action.setChecked(not locked),
                                                           self._lock_action.blockSignals(False)))
        menu.addAction(self._lock_action)
        menu.addAction("Show / hide overlay", self.overlay.toggle_shown)
        menu.addSeparator()
        menu.addAction("Quit Readlit", self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: reason == QSystemTrayIcon.ActivationReason.Trigger and self.show_window())
        self.tray.show()
        self._tray_menu = menu

    def show_window(self) -> None:
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def quit(self) -> None:
        log.info("Readlit quitting")
        self.listen.stop()
        self.reader.shutdown()
        self.hotkeys.unregister()
        self.settings.save()
        self.tray.hide()
        self.qt.quit()

    def run(self) -> int:
        self.window.show()
        return self.qt.exec()


def _already_running() -> bool:
    """One Readlit at a time (the overlay, hotkeys and bridge port are global)."""
    if sys.platform != "win32":
        return False
    import ctypes

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    ReadlitApp._mutex = kernel32.CreateMutexW(None, False, "Local\\ReadlitSingleInstance")
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        ctypes.windll.user32.MessageBoxW(
            None, "Readlit is already running.\n\nLook for its icon in the system tray (bottom-right).",
            "Readlit", 0x40)
        return True
    return False


def main() -> int:
    if "--selftest" in sys.argv:
        from .selftest import run

        i = sys.argv.index("--selftest")
        return run(sys.argv[i + 1] if len(sys.argv) > i + 1 else "readlit-selftest.json")
    if _already_running():
        return 0
    return ReadlitApp(sys.argv).run()
