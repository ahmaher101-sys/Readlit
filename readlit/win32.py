"""Small ctypes helpers for Windows window styles, hotkeys and processes.

Every function is a no-op on other platforms so the UI still runs.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

IS_WIN = sys.platform == "win32"

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_NOOWNERZORDER = 0x0200

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

if IS_WIN:
    user32 = ctypes.windll.user32
    dwmapi = ctypes.windll.dwmapi
    kernel32 = ctypes.windll.kernel32
    _GetWindowLong = user32.GetWindowLongPtrW
    _GetWindowLong.restype = ctypes.c_ssize_t
    _GetWindowLong.argtypes = [wintypes.HWND, ctypes.c_int]
    _SetWindowLong = user32.SetWindowLongPtrW
    _SetWindowLong.restype = ctypes.c_ssize_t
    _SetWindowLong.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, ctypes.c_uint,
    ]
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_uint, ctypes.c_uint]
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]


def _ex_style(hwnd: int) -> int:
    return _GetWindowLong(hwnd, GWL_EXSTYLE)


def make_overlay(hwnd: int) -> None:
    """Hide from taskbar/alt-tab, never steal focus, stay topmost."""
    if not IS_WIN:
        return
    style = _ex_style(hwnd) | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
    _SetWindowLong(hwnd, GWL_EXSTYLE, style)
    reassert_topmost(hwnd)


def set_click_through(hwnd: int, enabled: bool) -> None:
    if not IS_WIN:
        return
    style = _ex_style(hwnd)
    if enabled:
        style |= WS_EX_TRANSPARENT | WS_EX_LAYERED
    else:
        style &= ~WS_EX_TRANSPARENT
    _SetWindowLong(hwnd, GWL_EXSTYLE, style)
    user32.SetWindowPos(
        hwnd, 0, 0, 0, 0, 0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_NOOWNERZORDER | 0x0004,
    )


def reassert_topmost(hwnd: int) -> None:
    if not IS_WIN:
        return
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)


def style_titlebar(hwnd: int, caption_hex: str, text_hex: str, border_hex: str) -> None:
    """Dark title bar with custom caption colors (Windows 11)."""
    if not IS_WIN:
        return

    def colorref(h: str) -> ctypes.c_uint:
        h = h.lstrip("#")
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return ctypes.c_uint(r | (g << 8) | (b << 16))

    try:
        on = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), 4)  # immersive dark mode
        for attr, val in ((34, colorref(border_hex)), (35, colorref(caption_hex)), (36, colorref(text_hex))):
            dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), 4)
    except OSError:
        pass


def register_hotkey(hwnd: int, hk_id: int, mods: int, vk: int) -> bool:
    if not IS_WIN:
        return False
    return bool(user32.RegisterHotKey(hwnd, hk_id, mods | MOD_NOREPEAT, vk))


def unregister_hotkey(hwnd: int, hk_id: int) -> None:
    if IS_WIN:
        user32.UnregisterHotKey(hwnd, hk_id)


# ── Processes ──────────────────────────────────────────────────────────────
class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def list_processes() -> list[tuple[int, int, str]]:
    """(pid, parent_pid, exe_name) for every running process."""
    if not IS_WIN:
        return []
    snap = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    if snap in (0, -1, ctypes.c_void_p(-1).value):
        return []
    out = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            out.append((entry.th32ProcessID, entry.th32ParentProcessID, entry.szExeFile))
            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snap)
    return out


def find_app_pids(exe: str) -> list[int]:
    """All PIDs for an executable (e.g. firefox.exe), root process first."""
    procs = list_processes()
    pids = {p for p, _, name in procs if name.lower() == exe.lower()}
    roots = [p for p, parent, name in procs if p in pids and parent not in pids]
    others = [p for p in pids if p not in roots]
    return roots + others
