"""Colors, fonts, grain texture and the Qt stylesheet for Readlit.

Look: warm charcoal surfaces with a fine film grain, amber accent, sage for
"live", small 5-6px corner radii (no pill-shaped bubbles).
"""
from __future__ import annotations

import numpy as np
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPixmap

# ── Palette ────────────────────────────────────────────────────────────────
BG = "#131418"
SURFACE = "#1A1C21"
SURFACE_2 = "#212329"
SURFACE_3 = "#292C33"
BORDER = "#2E3239"
BORDER_STRONG = "#3A3F48"
TEXT = "#EEE8DE"
TEXT_MUTED = "#A39E95"
TEXT_FAINT = "#6F6B65"
ACCENT = "#E9B35F"
ACCENT_HOVER = "#F2C47E"
ACCENT_PRESS = "#D49E4B"
ACCENT_INK = "#1B1409"
ACCENT_SOFT = "rgba(233, 179, 95, 0.14)"
LIVE = "#7FB89A"
DANGER = "#E26D5F"

RADIUS = 6
RADIUS_SM = 5

# Segoe Fluent Icons (Win11) / Segoe MDL2 Assets (Win10) share these codepoints.
ICON = {
    "listen": "",
    "read": "",
    "overlay": "",
    "engines": "",
    "storage": "",
    "play": "",
    "pause": "",
    "prev": "",
    "next": "",
    "lock": "",
    "unlock": "",
    "eye": "",
    "eye_off": "",
    "refresh": "",
    "globe": "",
    "video": "",
    "volume": "",
    "download": "",
    "check": "",
    "folder": "",
    "stop": "",
    "link": "",
    "keyboard": "",
    "text": "",
}

_fonts: dict[str, str] = {}


def _first_available(*families: str) -> str:
    available = set(QFontDatabase.families())
    for fam in families:
        if fam in available:
            return fam
    return families[-1]


def init_fonts() -> None:
    """Pick the best installed families once a QApplication exists."""
    _fonts["body"] = _first_available("Segoe UI Variable Text", "Segoe UI", "Arial")
    _fonts["display"] = _first_available("Bahnschrift", "Segoe UI Variable Display", "Segoe UI")
    _fonts["icon"] = _first_available("Segoe Fluent Icons", "Segoe MDL2 Assets")
    _fonts["mono"] = _first_available("Cascadia Mono", "Consolas", "Courier New")


def family(role: str) -> str:
    return _fonts.get(role, "Segoe UI")


def font(role: str = "body", size: float = 10, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont(family(role))
    f.setPointSizeF(size)
    f.setWeight(weight)
    if role == "display":
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 101)
    return f


def icon_font(size: float = 12) -> QFont:
    f = QFont(family("icon"))
    f.setPointSizeF(size)
    return f


def qcolor(hex_or_rgba: str, alpha: float | None = None) -> QColor:
    c = QColor(hex_or_rgba)
    if alpha is not None:
        c.setAlphaF(alpha)
    return c


# ── Grain ──────────────────────────────────────────────────────────────────
_grain_cache: dict[tuple[int, int], QPixmap] = {}


def grain_pixmap(size: int = 160, strength: int = 10) -> QPixmap:
    """A tileable monochrome noise tile, mostly transparent.

    Painted over flat surfaces it gives the "printed paper / film" texture
    without looking dirty.
    """
    key = (size, strength)
    if key in _grain_cache:
        return _grain_cache[key]
    rng = np.random.default_rng(7)
    noise = rng.normal(0.0, 1.0, (size, size)).astype(np.float32)
    lum = np.where(noise > 0, 255, 0).astype(np.uint8)
    alpha = np.clip(np.abs(noise) * strength, 0, 255).astype(np.uint8)
    rgba = np.empty((size, size, 4), dtype=np.uint8)
    rgba[..., 0] = lum
    rgba[..., 1] = lum
    rgba[..., 2] = lum
    rgba[..., 3] = alpha
    img = QImage(rgba.data, size, size, size * 4, QImage.Format.Format_RGBA8888).copy()
    pm = QPixmap.fromImage(img)
    _grain_cache[key] = pm
    return pm


# ── Stylesheet ─────────────────────────────────────────────────────────────
def stylesheet() -> str:
    body = family("body")
    display = family("display")
    mono = family("mono")
    return f"""
* {{
    font-family: "{body}";
    font-size: 10pt;
    color: {TEXT};
    outline: none;
}}
QMainWindow, QDialog {{ background: {BG}; }}
QToolTip {{
    background: {SURFACE_3}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS_SM}px; padding: 5px 8px;
}}

/* ── Typography roles ── */
QLabel[role="h1"] {{ font-family: "{display}"; font-size: 20pt; font-weight: 600; }}
QLabel[role="h2"] {{ font-family: "{display}"; font-size: 12pt; font-weight: 600; }}
QLabel[role="eyebrow"] {{
    font-family: "{display}"; font-size: 8pt; font-weight: 600;
    color: {TEXT_FAINT}; letter-spacing: 1.5px;
}}
QLabel[role="muted"] {{ color: {TEXT_MUTED}; }}
QLabel[role="faint"] {{ color: {TEXT_FAINT}; font-size: 9pt; }}
QLabel[role="mono"] {{ font-family: "{mono}"; font-size: 9pt; color: {TEXT_MUTED}; }}
QLabel[role="value"] {{ font-family: "{display}"; font-size: 10pt; color: {TEXT_MUTED}; }}

/* ── Cards ── */
QFrame#Card {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: {RADIUS}px;
}}
QFrame#Inset {{
    background: {BG};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_SM}px;
}}
QFrame#Divider {{ background: {BORDER}; max-height: 1px; min-height: 1px; border: none; }}

/* ── Sidebar ── */
QFrame#Sidebar {{
    background: rgba(10, 11, 13, 0.55);
    border-right: 1px solid {BORDER};
}}

/* ── Buttons ── */
QPushButton {{
    background: {SURFACE_2};
    border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS_SM}px;
    padding: 7px 14px;
    font-weight: 500;
}}
QPushButton:hover {{ background: {SURFACE_3}; border-color: #4A505A; }}
QPushButton:pressed {{ background: {SURFACE}; }}
QPushButton:disabled {{ color: {TEXT_FAINT}; border-color: {BORDER}; background: {SURFACE}; }}
QPushButton[kind="primary"] {{
    background: {ACCENT}; color: {ACCENT_INK}; border: 1px solid {ACCENT_PRESS};
    font-weight: 600;
}}
QPushButton[kind="primary"]:hover {{ background: {ACCENT_HOVER}; }}
QPushButton[kind="primary"]:pressed {{ background: {ACCENT_PRESS}; }}
QPushButton[kind="primary"]:disabled {{ background: #5A4A33; color: #2B241A; border-color: #5A4A33; }}
QPushButton[kind="danger"] {{
    background: rgba(226, 109, 95, 0.12); color: {DANGER}; border: 1px solid rgba(226, 109, 95, 0.45);
}}
QPushButton[kind="danger"]:hover {{ background: rgba(226, 109, 95, 0.2); }}
QPushButton[kind="ghost"] {{ background: transparent; border: 1px solid transparent; color: {TEXT_MUTED}; }}
QPushButton[kind="ghost"]:hover {{ background: {SURFACE_2}; color: {TEXT}; }}

QPushButton[kind="seg"] {{
    background: transparent; border: 1px solid transparent; border-radius: 4px;
    padding: 5px 12px; color: {TEXT_MUTED};
}}
QPushButton[kind="seg"]:hover {{ color: {TEXT}; }}
QPushButton[kind="seg"]:checked {{
    background: {SURFACE_3}; border: 1px solid {BORDER_STRONG}; color: {TEXT};
}}
QFrame#Segmented {{
    background: {BG}; border: 1px solid {BORDER}; border-radius: {RADIUS_SM}px;
}}

/* ── Inputs ── */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {BG}; border: 1px solid {BORDER_STRONG}; border-radius: {RADIUS_SM}px;
    padding: 6px 9px; selection-background-color: {ACCENT}; selection-color: {ACCENT_INK};
}}
QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT_PRESS}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{
    image: none; width: 0; height: 0;
    border-left: 4px solid transparent; border-right: 4px solid transparent;
    border-top: 5px solid {TEXT_MUTED}; margin-right: 8px;
}}
QComboBox QAbstractItemView {{
    background: {SURFACE_2}; border: 1px solid {BORDER_STRONG}; border-radius: {RADIUS_SM}px;
    selection-background-color: {SURFACE_3}; selection-color: {TEXT}; padding: 4px;
}}

QSlider::groove:horizontal {{ height: 4px; background: {SURFACE_3}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {TEXT}; width: 14px; height: 14px; margin: -6px 0; border-radius: 7px;
    border: 2px solid {BG};
}}
QSlider::handle:horizontal:hover {{ background: #FFFFFF; }}

QProgressBar {{
    background: {SURFACE_3}; border: none; border-radius: 2px; max-height: 4px; min-height: 4px;
    text-align: center; color: transparent;
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 2px; }}

/* ── Lists & text ── */
QListWidget {{
    background: transparent; border: none; padding: 0;
}}
QListWidget::item {{
    background: {BG}; border: 1px solid {BORDER}; border-radius: {RADIUS_SM}px;
    padding: 0; margin: 0 0 6px 0;
}}
QListWidget::item:hover {{ border-color: {BORDER_STRONG}; }}
QListWidget::item:selected {{ background: {ACCENT_SOFT}; border: 1px solid {ACCENT_PRESS}; }}

QTextBrowser, QPlainTextEdit, QTextEdit {{
    background: {BG}; border: 1px solid {BORDER}; border-radius: {RADIUS_SM}px;
    padding: 10px 12px; selection-background-color: {ACCENT}; selection-color: {ACCENT_INK};
}}

QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {SURFACE_3}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {BORDER_STRONG}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:horizontal {{ height: 0; }}

QMenu {{
    background: {SURFACE_2}; border: 1px solid {BORDER_STRONG}; border-radius: {RADIUS_SM}px; padding: 4px;
}}
QMenu::item {{ padding: 6px 18px 6px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {SURFACE_3}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}
"""
