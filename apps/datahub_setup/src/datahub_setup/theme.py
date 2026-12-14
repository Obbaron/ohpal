"""The look: AMPM Viewer's palettes (Fusion + QPalette, light and dark, from the
OS) and a short stylesheet, plus the status colours the palette doesn't have."""
from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPalette, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QProxyStyle, QStyle

Role = QPalette.ColorRole
Group = QPalette.ColorGroup
ICONS = Path(__file__).parent / "assets" / "icons"

# Same values as AMPM Viewer's shell/theme.py, so the two apps match.
_PALETTES = {
    "light": ({Role.Window: "#f4f5f7", Role.WindowText: "#1f2328", Role.Base: "#ffffff",
               Role.AlternateBase: "#e9eef5", Role.Text: "#1f2328", Role.PlaceholderText: "#6b7280",
               Role.Button: "#ffffff", Role.ButtonText: "#1f2328", Role.BrightText: "#ffffff",
               Role.Highlight: "#3b6ea5", Role.HighlightedText: "#ffffff", Role.Link: "#3b6ea5",
               Role.ToolTipBase: "#ffffff", Role.ToolTipText: "#1f2328", Role.Mid: "#d7dbe0",
               Role.Dark: "#b9bfc7", Role.Shadow: "#c9ced5"}, "#9aa1ab", "#eef0f3"),
    "dark": ({Role.Window: "#2b2d30", Role.WindowText: "#e6e6e6", Role.Base: "#1e1f22",
              Role.AlternateBase: "#34373b", Role.Text: "#e6e6e6", Role.PlaceholderText: "#9aa1ab",
              Role.Button: "#34373b", Role.ButtonText: "#e6e6e6", Role.BrightText: "#ffffff",
              Role.Highlight: "#3b82f6", Role.HighlightedText: "#ffffff", Role.Link: "#5a9bf0",
              Role.ToolTipBase: "#34373b", Role.ToolTipText: "#e6e6e6", Role.Mid: "#45494e",
              Role.Dark: "#17181a", Role.Shadow: "#101113"}, "#6b7280", "#2b2d30"),
}

# Colours outside the palette: (light, dark).
_C = {
    "text": ("#1f2328", "#e6e6e6"), "muted": ("#6b7280", "#9aa1ab"),
    # a build still printing: its whole row, greyed out (nothing to do yet)
    "dim": ("#a3a9b1", "#6b7079"),
    "accent": ("#3b6ea5", "#3b82f6"), "track": ("#e5e7eb", "#3a3d42"),
    "border": ("#d7dbe0", "#45494e"), "drop_bg": ("#fafbfc", "#25272a"),
    "drop_line": ("#b9bfc7", "#5a5f66"), "badge_bg": ("#eceef1", "#3a3d42"),
    "ok": ("#166534", "#86efac"), "ok_bg": ("#dcfce7", "#143d24"), "ok_line": ("#86efac", "#2f6b45"),
    # A button's done state, white text on it (4.6:1 and more: "ok" is a text green,
    # too light under white in dark mode)
    "done": ("#166534", "#238636"),
    "warn": ("#92400e", "#fcd34d"), "warn_bg": ("#fef3c7", "#3d2f10"), "warn_line": ("#f59e0b", "#a16207"),
    "bad": ("#b91c1c", "#fca5a5"), "bad_bg": ("#fee2e2", "#3f1a1a"), "bad_line": ("#ef4444", "#b91c1c"),
}
# Status pills: (text, fill) per scheme; and the progress bar colours.
_PILL = {
    "Printing": (("#9ca3af", "#f3f4f6"), ("#7a8089", "#2a2c30")),   # greyed out: not ready yet
    "Not set up": (("#4b5563", "#eceef1"), ("#c9ced5", "#3a3d42")),
    "Ready for DataHUB": (("#1d4ed8", "#dbeafe"), ("#93c5fd", "#1c3152")),
    "Exporting": (("#1d4ed8", "#dbeafe"), ("#93c5fd", "#1c3152")),
    "Stalled": (("#92400e", "#fef3c7"), ("#fcd34d", "#3d2f10")),
    "Incomplete": (("#b91c1c", "#fee2e2"), ("#fca5a5", "#3f1a1a")),
    "Exported": (("#166534", "#dcfce7"), ("#86efac", "#143d24")),
}
BAR = {"Stalled": "#d97706", "Incomplete": "#dc2626", "Exported": "#16a34a"}

C: dict[str, str] = {}
PILL: dict[str, tuple[str, str]] = {}
SCHEME = "light"

STYLESHEET = """
QMainWindow, QWidget { font-size: 13px; }
QToolButton { padding: 4px 8px; border-radius: 4px; }
QToolButton:hover { background: palette(window); }
QPushButton { background: palette(base); border: 1px solid palette(mid); border-radius: 4px; padding: 5px 12px; }
QPushButton:hover { border-color: palette(highlight); }
QPushButton:disabled { color: palette(placeholder-text); }
QPushButton[primary="true"] { background: palette(highlight); color: palette(highlighted-text);
    border-color: palette(highlight); font-weight: 600; }
QTableView { background: palette(base); selection-background-color: palette(alternate-base);
    selection-color: palette(window-text); }
QHeaderView::section { background: palette(window); padding: 5px 8px; border: none;
    border-right: 1px solid palette(mid); border-bottom: 1px solid palette(mid);
    color: palette(placeholder-text); font-weight: 600; }
QStatusBar { background: palette(base); border-top: 1px solid palette(mid); }
QStatusBar::item { border: none; }
#TopBar { background: palette(base); border-bottom: 1px solid palette(mid); }
#AppName { font-size: 15px; font-weight: 600; }
#Search { background: palette(window); border: 1px solid palette(mid); border-radius: 5px;
    padding: 3px 4px; }
#Search:focus { border-color: palette(highlight); }
#Facts { background: palette(alternate-base); border-radius: 8px; }
#BuildTitle { font-size: 20px; font-weight: 600; }
#PathBox { background: palette(base); border: 1px solid palette(mid); border-radius: 8px; }
#CheckBox { background: palette(alternate-base); border-radius: 8px; }
QMenu { background: palette(base); border: 1px solid palette(mid); padding: 4px 0; }
QMenu::item { padding: 5px 28px 5px 14px; }
QMenu::item:selected { background: palette(highlight); color: palette(highlighted-text); }
QMenu::separator { height: 1px; background: palette(mid); margin: 4px 8px; }
"""


def initial_scheme(app) -> str:
    try:
        if app.styleHints().colorScheme() == Qt.ColorScheme.Dark:
            return "dark"
    except Exception:  # noqa: BLE001, S110 - older Qt: light
        pass
    return "light"


def apply(app, scheme: str = "light") -> None:
    """Fusion, the scheme's palette, the stylesheet; and the colour tables."""
    global SCHEME
    SCHEME = scheme if scheme in _PALETTES else "light"
    i = 1 if SCHEME == "dark" else 0
    C.clear()
    C.update({k: v[i] for k, v in _C.items()})
    PILL.clear()
    PILL.update({k: v[i] for k, v in _PILL.items()})
    colors, disabled_text, disabled_button = _PALETTES[SCHEME]
    p = QPalette()
    for role, value in colors.items():
        p.setColor(role, QColor(value))
    for role in (Role.Text, Role.WindowText, Role.ButtonText):
        p.setColor(Group.Disabled, role, QColor(disabled_text))
    p.setColor(Group.Disabled, Role.Button, QColor(disabled_button))
    app.setStyle(SlowTips("Fusion"))
    app.setPalette(p)
    app.setStyleSheet(STYLESHEET)


TOOLTIP_DELAY_MS = 1500      # Qt's own is 700: tips crowded a mouse just passing


class SlowTips(QProxyStyle):
    """Fusion with tooltips that wait for the mouse to rest."""

    def styleHint(self, hint, option=None, widget=None, data=None) -> int:
        if hint == QStyle.StyleHint.SH_ToolTip_WakeUpDelay:
            return TOOLTIP_DELAY_MS
        return super().styleHint(hint, option, widget, data)


def bar_colour(status: str) -> str:
    if status == "Printing":
        return C.get("dim", "#a3a9b1")
    return BAR.get(status, C.get("accent", "#3b6ea5"))


_ICON_CACHE: dict = {}


def icon(name: str, color: str | None = None, px: int = 16) -> QIcon:
    """A Carbon icon, tinted (AMPM Viewer's icons.icon)."""
    color = color or C.get("text", "#1f2328")
    key = (name, color, px)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    try:
        text = (ICONS / f"{name}.svg").read_text(encoding="utf-8")
    except OSError:
        return QIcon()
    text = text.replace("<svg ", f'<svg fill="{color}" ', 1)
    renderer = QSvgRenderer(bytearray(text, "utf-8"))
    img = QImage(px * 2, px * 2, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    renderer.render(painter)
    painter.end()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(2)
    _ICON_CACHE[key] = QIcon(pm)
    return _ICON_CACHE[key]


def animations_on() -> bool:
    """Windows' "Animation effects" (Settings > Accessibility > Visual
    effects; "Show animations in Windows"): when it's off, the app doesn't
    animate either. Elsewhere, on."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        on = ctypes.c_int(1)
        # SPI_GETCLIENTAREAANIMATION
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0):
            return bool(on.value)
    except (OSError, AttributeError):
        pass
    return True
