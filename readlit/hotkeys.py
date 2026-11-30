"""System-wide hotkeys (work while a game has focus) via RegisterHotKey."""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Signal

from . import win32

CA = win32.MOD_CONTROL | win32.MOD_ALT

# action -> (modifiers, virtual key, label)
HOTKEYS: dict[str, tuple[int, int, str]] = {
    "toggle_lock": (CA, 0x4C, "Ctrl + Alt + L"),
    "toggle_overlay": (CA, 0x48, "Ctrl + Alt + H"),
    "play_pause": (CA, 0x50, "Ctrl + Alt + P"),  # Ctrl+Alt+Space is often taken by other apps
    "next": (CA, 0x27, "Ctrl + Alt + →"),
    "prev": (CA, 0x25, "Ctrl + Alt + ←"),
    "listen": (CA, 0x43, "Ctrl + Alt + C"),
}

DESCRIPTIONS = {
    "toggle_lock": "Lock / unlock the overlay to move it",
    "toggle_overlay": "Show / hide the overlay",
    "play_pause": "Play / pause the reader",
    "next": "Next sentence",
    "prev": "Previous sentence",
    "listen": "Start / stop live captions",
}


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, manager: "HotkeyManager"):
        super().__init__()
        self.manager = manager

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        try:
            msg = wintypes.MSG.from_address(int(message))
        except (TypeError, ValueError):
            return False, 0
        if msg.message == win32.WM_HOTKEY:
            action = self.manager.ids.get(int(msg.wParam))
            if action:
                self.manager.triggered.emit(action)
                return True, 0
        return False, 0


class HotkeyManager(QObject):
    triggered = Signal(str)

    def __init__(self, hwnd: int):
        super().__init__()
        self.hwnd = hwnd
        self.ids: dict[int, str] = {}
        self.failed: list[str] = []
        if not win32.IS_WIN:
            return
        self._filter = _Filter(self)
        QCoreApplication.instance().installNativeEventFilter(self._filter)
        for i, (action, (mods, vk, _label)) in enumerate(HOTKEYS.items(), start=0xB100):
            if win32.register_hotkey(hwnd, i, mods, vk):
                self.ids[i] = action
            else:
                self.failed.append(action)

    def unregister(self) -> None:
        for i in list(self.ids):
            win32.unregister_hotkey(self.hwnd, i)
        self.ids.clear()


__all__ = ["HotkeyManager", "HOTKEYS", "DESCRIPTIONS", "ctypes"]
