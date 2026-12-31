"""The signs of the phone app, drawn the same on the PC: lines of 1.8 in a square of 24."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

# "f" is filled at the chosen place of the pane, where the lines "n" on it then take the colour behind it; "s" is always filled.
PATHS = {
    "home": '<path class="f" d="M4 10.8 12 4l8 6.8V20H4Z"/><path class="n" d="M12 20v-5.5"/>',
    "activity": '<path class="f" d="M5.5 3.5h13v17l-2.2-1.5-2.15 1.5L12 19l-2.15 1.5L7.7 19l-2.2 1.5Z"/><path class="n" d="M9 8.5h6M9 12.5h6"/>',
    "flask": '<path class="f" d="M10 3.5v6L5.2 17.8a1.8 1.8 0 0 0 1.6 2.7h10.4a1.8 1.8 0 0 0 1.6-2.7L14 9.5v-6Z"/><path d="M8.5 3.5h7"/><path class="n" d="M8 15h8"/>',
    "limits": '<path d="M4 7.5h7.5M18 7.5h2M4 16.5h2M12.5 16.5H20"/><circle class="f" cx="15" cy="7.5" r="2.8"/><circle class="f" cx="9" cy="16.5" r="2.8"/>',
    "gear": '<path d="M21.2 10.9L21.2 13.1L18.6 13.9L18.0 15.4L19.3 17.8L17.8 19.3L15.4 18.0L13.9 18.6L13.1 21.2L10.9 21.2L10.1 18.6L8.6 18.0L6.2 19.3L4.7 17.8L6.0 15.4L5.4 13.9L2.8 13.1L2.8 10.9L5.4 10.1L6.0 8.6L4.7 6.2L6.2 4.7L8.6 6.0L10.1 5.4L10.9 2.8L13.1 2.8L13.9 5.4L15.4 6.0L17.8 4.7L19.3 6.2L18.0 8.6L18.6 10.1Z"/><circle cx="12" cy="12" r="2.8"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "back": '<path d="M20 12H4.5M11 5.5 4.5 12l6.5 6.5"/>',
    "go": '<path d="m9.5 6 6 6-6 6"/>',
    "triangle": '<path d="M12 4 2.8 19.8h18.4Z"/><path d="M12 10v4.5M12 17.2v.1"/>',
    "square": '<rect class="s" x="6" y="6" width="12" height="12" rx="1.5"/>',
    "question": '<circle cx="12" cy="12" r="9"/><path d="M9.3 9.5a2.75 2.75 0 1 1 4 2.45c-.9.5-1.3 1-1.3 2M12 16.9v.1"/>',
    "half": '<circle cx="12" cy="12" r="8.5"/><path class="s" d="M12 3.5a8.5 8.5 0 0 1 0 17Z"/>',
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5.3l3.5 2"/>',
    "moon": '<path d="M19.8 14.3A8.2 8.2 0 1 1 9.7 4.2a6.4 6.4 0 0 0 10.1 10.1Z"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 3.2v1.6M12 19.2v1.6M3.2 12h1.6M19.2 12h1.6M5.8 5.8l1.1 1.1M17.1 17.1l1.1 1.1M18.2 5.8l-1.1 1.1M6.9 17.1l-1.1 1.1"/>',
    "up": '<path d="m4 17.5 6-6.5 3.5 3.5L20 7M14.5 7H20v5.5"/>',
    "down": '<path d="m4 6.5 6 6.5 3.5-3.5L20 17M14.5 17H20v-5.5"/>',
    "buy": '<path d="M12 4v11M7 10.5l5 5 5-5M5 20h14"/>',
    "sell": '<path d="M12 15.5V4.5M7 9l5-5 5 5M5 20h14"/>',
    "not": '<circle cx="12" cy="12" r="8.5"/><path d="m6 6 12 12"/>',
    "person": '<circle cx="12" cy="8" r="3.8"/><path d="M4.5 20a7.5 7.5 0 0 1 15 0"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.6v.1"/>',
    "power": '<path d="M12 3.5V12M7 6.2a8 8 0 1 0 10 0"/>',
    "ring": '<path d="M12 3.5a8.5 8.5 0 1 1-8.5 8.5"/>',
    "earlier": '<path d="m14.5 6-6 6 6 6"/>',
    "more": '<path d="m6 9.5 6 6 6-6"/>',
    "wave": '<path d="m3 16 4.5-6 4 3.5L16 6l5 5"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "buys": '<path class="s" d="M12 5.5 19 18H5Z"/>',
    "sells": '<path d="M12 18.5 19 6H5Z"/>',
}


@lru_cache(maxsize=256)
def icon(name: str, color: str, size: int, ratio: float, behind: str = "") -> QPixmap:
    """The sign in this colour; filled when `behind`, the colour of its ground, is given."""
    drawing = PATHS[name].replace('class="s"', f'fill="{color}"').replace('class="f"', f'fill="{color}"' if behind else "").replace(
        'class="n"', f'stroke="{behind or color}"')
    picture = QPixmap(round(size * ratio), round(size * ratio))
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    QSvgRenderer(QByteArray(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        f'stroke-linecap="round" stroke-linejoin="round">{drawing}</svg>'.encode())).render(painter, QRectF(picture.rect()))
    painter.end()
    picture.setDevicePixelRatio(ratio)
    return picture
