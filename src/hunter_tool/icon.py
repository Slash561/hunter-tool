"""App icon: white scope crosshair on signal orange, drawn in code."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap

ORANGE = QColor("#C2410C")
SIZES = (16, 24, 32, 48, 64, 128, 256)


def render(size: int) -> QImage:
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    s = float(size)
    # Background: rounded square
    p.setPen(Qt.NoPen)
    p.setBrush(ORANGE)
    p.drawRoundedRect(QRectF(0, 0, s, s), s * 0.22, s * 0.22)
    # Crosshair
    c = QPointF(s / 2, s / 2)
    pen = QPen(QColor("white"), max(1.5, s * 0.075))
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    r = s * 0.29
    p.drawEllipse(c, r, r)
    gap, outer = s * 0.09, s * 0.40
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        p.drawLine(QPointF(c.x() + dx * gap, c.y() + dy * gap), QPointF(c.x() + dx * outer, c.y() + dy * outer))
    p.end()
    return img


def app_icon() -> QIcon:
    icon = QIcon()
    for size in SIZES:
        icon.addPixmap(QPixmap.fromImage(render(size)))
    return icon


def save_ico(path: str) -> None:
    """Writes an .ico file (for the .exe). Qt only stores one size in an ICO, hence 256 px."""
    if not render(256).save(path, "ICO"):
        raise RuntimeError(f"Could not save icon: {path}")
