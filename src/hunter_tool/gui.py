"""Main window of Hunter Tool.

Built after Apple's Human Interface Guidelines (skill apple-design), carried over to Windows:
- sidebar with three sections, one level, can be hidden (sidebars.md)
- every command also in the menu bar, with keyboard shortcuts (designing-for-macos.md)
- no text fields: values are changed with buttons of fixed steps, choices are made with
  segmented controls and chips (entering-data.md: "offer choices over typing"; the user's
  explicit wish)
- feedback right in the interface instead of message boxes; changes can be undone
  (undo-and-redo.md), a message box only before "Undo All"
- The whole interface is in English (the user's wish, 2026-12-12).
"""

from __future__ import annotations

import os
import sys
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QFontMetrics, QIcon, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from . import __version__, animals, census, game, guide, live, player, population, respawns, stealth, theme
from .icon import app_icon
from .memory import GameProcess
from .theme import Icons

LIVE_REFRESH_MS = 2000
MAX_VALUE = 2_000_000_000
SPEED_FACTORS = (2.0, 5.0, 10.0, 20.0, 50.0)  # Super Speed
RADII = (50, 100, 250, 500, 1000)  # radius for Bring Animals, in meters

# Values with buttons: (section, key, steps per click). Skill and perk points
# only +1 (the user's wish, 2026-12-12), plus a "Reset" button (to 0) for every value.
VALUES = [
    ("player", "money", (10_000, 100_000, 1_000_000)),
    ("player", "xp", (1_000, 10_000, 100_000)),
    ("player", "skill_points", (1,)),
    ("player", "perk_points", (1,)),
    ("weapons", "score_rifle", (1_000, 10_000)),
    ("weapons", "score_handgun", (1_000, 10_000)),
    ("weapons", "score_shotgun", (1_000, 10_000)),
    ("weapons", "score_bow", (1_000, 10_000)),
]


def _num(n: int) -> str:
    return f"{n:,}"


def _short(n: int) -> str:
    """1000 -> 1K, 1000000 -> 1M (for narrow buttons)."""
    if n >= 1_000_000 and n % 1_000_000 == 0:
        return f"{n // 1_000_000}M"
    if n >= 1_000 and n % 1_000 == 0:
        return f"{n // 1_000}K"
    return str(n)


def _pts(x: float) -> str:
    return f"{x:.2f}"


def _plural(n: int, word: str, plural: str | None = None) -> str:
    return f"{_num(n)} {word if n == 1 else (plural or word + 's')}"


class _Bridge(QObject):
    """Safely brings the result from the background thread into the interface."""
    done = Signal(object)
    teleported = Signal(object)
    prepared = Signal(object)


# ---------------------------------------------------------------- Building blocks


def _fmt_dt(dt: datetime | None) -> str:
    return dt.strftime("%Y-%m-%d, %H:%M") if dt else "unknown"


def _label(text: str = "", name: str | None = None, cls: str | None = None, wrap: bool = False) -> QLabel:
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    if cls:
        lbl.setProperty("class", cls)
    lbl.setWordWrap(wrap)
    lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return lbl


def _button(text: str, primary: bool = False, tooltip: str | None = None, name: str | None = None) -> QPushButton:
    b = QPushButton(text)
    b.setCursor(Qt.PointingHandCursor)
    b.setProperty("primary", primary)
    if name:
        b.setObjectName(name)
    if tooltip:
        b.setToolTip(tooltip)
    return b


def glyph_icon(char: str, color: str, size: int = 18) -> QIcon:
    return QIcon(glyph_pixmap(char, color, size))


def glyph_pixmap(char: str, color: str, size: int = 18) -> QPixmap:
    pm = QPixmap(size * 2, size * 2)  # double resolution for sharp rendering
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    font = QFont(theme.ICON_FONT)
    font.setPixelSize(int(size * 0.85))
    p.setFont(font)
    p.setPen(QColor(color))
    p.drawText(pm.rect().adjusted(0, 0, -size, -size), Qt.AlignCenter, char)
    p.end()
    return pm


def _chevron(color: str) -> str:
    """Small down arrow for pop-up lists (pop-up-buttons.md), as an image file for the stylesheet."""
    import tempfile
    path = Path(tempfile.gettempdir()) / f"hunter-tool-chevron-{color.lstrip('#')}.png"
    if not path.exists():
        pm = QPixmap(24, 24)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(color), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline([QPointF(6, 9), QPointF(12, 15), QPointF(18, 9)])
        p.end()
        pm.save(str(path))
    return path.as_posix()


def _set_cls(row: QWidget, cls: str | None) -> None:
    """Color class (ok/warn/bad) for the secondary text of a row or card."""
    if cls:
        lbl = row.findChild(QLabel, "rowDetail")
        if lbl is not None:
            lbl.setProperty("class", cls)


def _row(title: str, detail: str | None = None, *trailing: QWidget, value: str | None = None,
         value_cls: str | None = None, wrap: bool = True) -> QWidget:
    """A row in a card: title (+ secondary text) on the left, value and buttons on the right."""
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(16, 10, 12, 10)
    h.setSpacing(12)
    text = QVBoxLayout()
    text.setSpacing(2)
    if title:
        text.addWidget(_label(title, "rowTitle"))
    if detail:
        text.addWidget(_label(detail, "rowDetail", wrap=wrap))
    h.addLayout(text, stretch=1)
    if value is not None:
        v = _label(value, "rowValue", cls=value_cls)
        v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        h.addWidget(v)
    for t in trailing:
        h.addWidget(t, alignment=Qt.AlignVCenter)
    # two-line rows need room for a 14 px title + 13 px secondary text + padding
    w.setMinimumHeight(60 if detail else 50)
    return w


class Switch(QAbstractButton):
    """Switch in macOS style (toggles.md › Switches): state shown by fill AND knob position."""

    W, H = 42, 24

    def __init__(self, colors: dict, checked: bool = False, name: str = "") -> None:
        super().__init__()
        self.colors = colors
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedSize(self.W + 4, self.H + 4)  # margin for the focus ring
        self.setAccessibleName(name)

    def paintEvent(self, _event) -> None:
        c = self.colors
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        track = self.rect().adjusted(2, 2, -2, -2)
        if self.hasFocus():
            p.setPen(QPen(QColor(c["accent"]), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), self.H / 2 + 1, self.H / 2 + 1)
        p.setPen(Qt.NoPen)
        on = self.isChecked()
        p.setOpacity(1.0 if self.isEnabled() else 0.45)
        p.setBrush(QColor(c["accent"] if on else c["fill_hover"]))
        p.drawRoundedRect(track, self.H / 2, self.H / 2)
        d = self.H - 4
        x = track.right() - d - 1 if on else track.left() + 2
        p.setBrush(QColor("#FFFFFF"))
        p.setPen(QPen(QColor(0, 0, 0, 40), 0.5))
        p.drawEllipse(x, track.top() + 2, d, d)
        p.end()


class Card(QFrame):
    """Rounded card, rows separated by thin lines (grouped list)."""

    def __init__(self, rows: list[QWidget]) -> None:
        super().__init__()
        self.setObjectName("card")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        for i, r in enumerate(rows):
            if i:
                sep = QFrame()
                sep.setObjectName("separator")
                wrap = QHBoxLayout()
                wrap.setContentsMargins(16, 0, 0, 0)
                wrap.addWidget(sep)
                v.addLayout(wrap)
            v.addWidget(r)


def _grid(widgets: list[QWidget], cols: int = 2) -> QWidget:
    """Tiles of equal width in a grid (collections.md)."""
    box = QWidget()
    g = QGridLayout(box)
    g.setContentsMargins(0, 0, 0, 0)
    g.setSpacing(12)
    for i, w in enumerate(widgets):
        g.addWidget(w, i // cols, i % cols)
    for c in range(cols):
        g.setColumnStretch(c, 1)
    return box


class StatTile(QFrame):
    """Tile for a player value: name, big number, caption, buttons to change it."""

    def __init__(self, title: str, value: str, caption: str | None, buttons: list[QWidget]) -> None:
        super().__init__()
        self.setObjectName("statTile")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 14)
        v.setSpacing(2)
        head = QHBoxLayout()
        head.addWidget(_label(title, "statLabel"))
        head.addStretch()
        if caption:
            head.addWidget(_label(caption, "statCaption"))
        v.addLayout(head)
        self.value = _label(value, "statValue")
        self.value.setAccessibleName(title)
        v.addWidget(self.value)
        if buttons:  # without buttons: a plain figure (Population page)
            v.addSpacing(8)
            row = QHBoxLayout()
            row.setSpacing(6)
            for b in buttons:
                row.addWidget(b)
            row.addStretch()
            v.addLayout(row)


class FigureTile(QFrame):
    """A plain figure (dataviz "stat tile"): label, big number, caption below."""

    def __init__(self, title: str, value: str, caption: str | None = None) -> None:
        super().__init__()
        self.setObjectName("statTile")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 14)
        v.setSpacing(2)
        v.addWidget(_label(title, "statLabel"))
        val = _label(value, "statValue")
        val.setAccessibleName(f"{title}: {value}")
        v.addWidget(val)
        v.addWidget(_label(caption or " ", "statCaption"))


class ToggleCard(QFrame):
    """Card for a switch: title, description, switch at the top right, optionally another
    control below it (e.g. the Super Speed steps)."""

    def __init__(self, title: str, detail: str, switch: QWidget, extra: QWidget | None = None,
                 detail_cls: str | None = None) -> None:
        super().__init__()
        self.setObjectName("toggleCard")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 12, 14)
        v.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(_label(title, "rowTitle"), stretch=1)
        head.addWidget(switch, alignment=Qt.AlignTop)
        v.addLayout(head)
        d = _label(detail, "rowDetail", cls=detail_cls, wrap=True)
        v.addWidget(d)
        if extra is not None:
            v.addSpacing(6)
            v.addWidget(extra, alignment=Qt.AlignLeft)
        v.addStretch()


class FeatureTile(QPushButton):
    """Large tile on the overview that leads to a page."""

    def __init__(self, glyph: QPixmap, title: str, detail: str) -> None:
        super().__init__()
        self.setObjectName("featureTile")
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(f"{title}: {detail}")
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(4)
        icon = QLabel()
        icon.setPixmap(glyph)
        title_lbl = QLabel(title)
        title_lbl.setObjectName("featureTitle")
        detail_lbl = QLabel(detail)
        detail_lbl.setObjectName("rowDetail")
        detail_lbl.setWordWrap(True)
        for w in (icon, title_lbl, detail_lbl):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
            v.addWidget(w)
        v.addStretch()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)


class FlowLayout(QLayout):
    """Lays out items side by side and wraps to the next line when the space ends."""

    def __init__(self, spacing: int = 8) -> None:
        super().__init__()
        self._items = []
        self._gap = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect) -> None:
        super().setGeometry(rect)
        self._place(rect, move=True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for it in self._items:
            size = size.expandedTo(it.minimumSize())
        return size

    def _place(self, rect, move: bool) -> int:
        x, y, line = rect.x(), rect.y(), 0
        for it in self._items:
            w, h = it.sizeHint().width(), it.sizeHint().height()
            if x + w > rect.right() + 1 and line:
                x, y, line = rect.x(), y + line + self._gap, 0
            if move:
                it.setGeometry(QRect(QPoint(x, y), it.sizeHint()))
            x += w + self._gap
            line = max(line, h)
        return y + line - rect.y()


def _chip(text: str, checked: bool, on_toggle, tooltip: str | None = None, exclusive: bool = False) -> QPushButton:
    """Button that behaves like a switch (toggles.md: outside of lists).
    Selected: filled AND with a check mark, so it does not depend on color alone."""
    b = QPushButton(("✓ " if checked else "") + text)
    b.setObjectName("chip")
    b.setCheckable(True)
    b.setChecked(checked)
    b.setCursor(Qt.PointingHandCursor)
    b.setAccessibleName(text)
    if tooltip:
        b.setToolTip(tooltip)
    if exclusive:  # single choice: a click on the selected one changes nothing
        b.clicked.connect(lambda: on_toggle(True))
    else:
        b.clicked.connect(on_toggle)
    return b


def _segmented(options: list[tuple[str, object]], current, on_change, name: str, disabled=(),
               size_like=()) -> QFrame:
    """Segmented control (segmented-controls.md): few segments of equal width, one selected.
    Values in `disabled` are visible but grayed out (not possible right now).
    `size_like`: more texts that set the width (controls below each other get the same width)."""
    frame = QFrame()
    frame.setObjectName("segmented")
    frame.setAccessibleName(name)
    frame.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    h = QHBoxLayout(frame)
    h.setContentsMargins(2, 2, 2, 2)
    h.setSpacing(2)
    group = QButtonGroup(frame)
    group.setExclusive(True)
    width = max(QFontMetrics(frame.font()).horizontalAdvance(t)
                for t in [t for t, _ in options] + list(size_like)) + 26
    for text, value in options:
        b = QPushButton(text)
        b.setObjectName("segment")
        b.setCheckable(True)
        b.setChecked(value == current)
        b.setEnabled(value not in disabled)
        b.setCursor(Qt.PointingHandCursor)
        b.setAccessibleName(f"{name}: {text}")
        b.setMinimumWidth(width)
        b.clicked.connect(lambda _=False, v=value: on_change(v))
        group.addButton(b)
        h.addWidget(b)
    return frame


class SpeciesTile(QPushButton):
    """Tile for a species: name, count, Great One hint."""

    def __init__(self, title: str, detail: str, badge: str | None, checked: bool) -> None:
        super().__init__()
        self.setObjectName("tile")
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(f"{title}, {detail}" + (f", {badge}" if badge else ""))
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(2)
        for text, name in ((title, "tileTitle"), (detail, "tileDetail"), (badge, "tileBadge")):
            if text:
                lbl = QLabel(text)
                lbl.setObjectName(name)
                lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
                v.addWidget(lbl)
        v.addStretch()
        # height is set in the stylesheet (#tile), otherwise the general button rule wins
        self.setMinimumWidth(150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)


NEED_COLORS = {guide.FEED: "need_feed", guide.DRINK: "need_drink", guide.REST: "need_rest"}


class NeedTimeline(QWidget):
    """The daily schedule of a species as one tall segmented bar (dataviz: "segmented bar,
    tall"): 24 hours, each phase its own block with 4 px corners and a 2 px gap, its name
    printed inside, the hours below. The names also stand in the text line below the bar."""

    BAR = 28

    def __init__(self, slots: list, colors: dict) -> None:
        super().__init__()
        self.slots = slots
        self.colors = colors
        self.setMinimumHeight(self.BAR + 24)
        self.setMinimumWidth(360)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName("Daily schedule: " + ", ".join(
            f"{guide.NEEDS[s.kind]} {s.label}" for s in slots))

    def _blocks(self):
        """(start, end, slot) in hours; a phase past midnight becomes two blocks."""
        for s in self.slots:
            if s.end > s.start:
                yield s.start, s.end, s
            else:
                if s.start < 24:
                    yield s.start, 24.0, s
                if s.end > 0:
                    yield 0.0, s.end, s

    def event(self, e) -> bool:
        if e.type() == QEvent.ToolTip:
            hour = e.pos().x() / max(self.width(), 1) * 24
            for start, end, s in self._blocks():
                if start <= hour < end:
                    QToolTip.showText(e.globalPos(), f"{guide.NEEDS[s.kind]}: {s.label}", self)
                    return True
            QToolTip.hideText()
            return True
        return super().event(e)

    def paintEvent(self, _event) -> None:
        c = self.colors
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        hour = self.width() / 24
        font = QFont(self.font())
        font.setPixelSize(12)
        font.setWeight(QFont.DemiBold)
        p.setFont(font)
        fm = QFontMetrics(font)
        for start, end, s in self._blocks():
            r = QRectF(start * hour + 1, 0, (end - start) * hour - 2, self.BAR)
            fill = c[NEED_COLORS[s.kind]]
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(fill))
            p.drawRoundedRect(r, 4, 4)
            name = guide.NEEDS[s.kind]
            if fm.horizontalAdvance(name) + 14 <= r.width():
                dark_text = "#1D1D1F"
                ink = dark_text if theme.contrast(dark_text, fill) >= theme.contrast("#FFFFFF", fill) else "#FFFFFF"
                p.setPen(QColor(ink))
                p.drawText(r.adjusted(7, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, name)
        font.setWeight(QFont.Normal)
        p.setFont(font)
        p.setPen(QColor(c["label2"]))
        for h in range(0, 25, 3):
            x = h * hour
            align = Qt.AlignLeft if h == 0 else Qt.AlignRight if h == 24 else Qt.AlignHCenter
            box = QRectF(x - (0 if h == 0 else 40 if h == 24 else 20), self.BAR + 4, 40, 18)
            p.drawText(box, align | Qt.AlignTop, f"{h:02d}:00" if h in (0, 24) else f"{h:02d}")
        p.end()


class SenseMeter(QWidget):
    """Rating 0 (terrible) to 4 (excellent) as five pips; the rating stands as text beside it."""

    PIP, GAP = 18, 4

    def __init__(self, rating: int, colors: dict, name: str) -> None:
        super().__init__()
        self.rating = rating
        self.colors = colors
        self.setFixedSize(5 * self.PIP + 4 * self.GAP, 14)
        self.setAccessibleName(f"{name}: {guide.RATINGS[rating]}")

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        for i in range(5):
            p.setBrush(QColor(self.colors["accent"] if i <= self.rating else self.colors["fill_hover"]))
            p.drawRoundedRect(QRectF(i * (self.PIP + self.GAP), 3, self.PIP, 8), 4, 4)
        p.end()


def _table(headers: list[str], rows: list[list], left_cols: int = 1) -> QFrame:
    """A table in a card (lists-and-tables.md): header in secondary text, thin lines between
    the rows, numbers right-aligned. A cell is a text or (text, class) with class
    "secondary" (e.g. a dash for zero) or "strong"."""
    card = QFrame()
    card.setObjectName("card")
    g = QGridLayout(card)
    g.setContentsMargins(16, 8, 16, 8)
    g.setHorizontalSpacing(18)
    g.setVerticalSpacing(0)
    for col, text in enumerate(headers):
        h = _label(text, "tableHead")
        h.setAlignment((Qt.AlignLeft if col < left_cols else Qt.AlignRight) | Qt.AlignVCenter)
        h.setMinimumHeight(28)
        g.addWidget(h, 0, col)
    for i, row in enumerate(rows):
        sep = QFrame()
        sep.setObjectName("separator")
        g.addWidget(sep, 2 * i + 1, 0, 1, len(headers))
        for col, cell in enumerate(row):
            text, cls = cell if isinstance(cell, tuple) else (cell, None)
            lbl = _label(text, "tableCell", cls=cls)
            lbl.setAlignment((Qt.AlignLeft if col < left_cols else Qt.AlignRight) | Qt.AlignVCenter)
            lbl.setMinimumHeight(32)
            g.addWidget(lbl, 2 * i + 2, col)
    g.setColumnStretch(0, 1)
    return card


def _count(n: int, strong: bool = False):
    """Table cell for a count: a dash for zero, so the animals that are there stand out."""
    return ("–", "secondary") if not n else (_num(n), "strong" if strong else None)


def _fact_row(source: str, text: str) -> QWidget:
    """A fact with the label of its source in front (Field Guide)."""
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(16, 10, 16, 10)
    h.setSpacing(12)
    badge = _label(guide.SOURCES[source], "badge")
    badge.setProperty("source", source)
    badge.setAlignment(Qt.AlignCenter)
    badge.setFixedWidth(112)
    h.addWidget(badge, alignment=Qt.AlignTop)
    h.addWidget(_label(text, "factText", wrap=True), stretch=1)
    return w


class Page(QScrollArea):
    """A page: big title, subtitle, below it sections with cards."""

    def __init__(self, title: str, subtitle: str) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("page")
        self.setWidget(inner)
        outer = QVBoxLayout(inner)
        outer.setContentsMargins(32, 28, 32, 32)
        outer.setSpacing(0)
        outer.addWidget(_label(title, "pageTitle"))
        outer.addSpacing(4)
        outer.addWidget(_label(subtitle, "pageSubtitle", wrap=True))
        outer.addSpacing(22)
        self.body = QVBoxLayout()
        self.body.setSpacing(0)
        outer.addLayout(self.body)
        outer.addStretch()

    def clear(self) -> None:
        """Empties the page for a rebuild. The scroll position is kept:
        before, the page jumped all the way down after a click (e.g. "+ 1,000"), because the
        focus moved from the deleted button to an element further down."""
        focus = QApplication.focusWidget()
        if focus is not None and self.isAncestorOf(focus):
            self.setFocus(Qt.OtherFocusReason)  # focus on the page itself, not on the next element
        bar = self.verticalScrollBar()
        if getattr(self, "_keep_pos", None) is None:
            self._keep_pos = bar.value()

            def restore():
                bar.setValue(min(self._keep_pos, bar.maximum()))

            def done():
                restore()
                self._keep_pos = None

            QTimer.singleShot(0, restore)  # after the rebuild, once the height is known
            QTimer.singleShot(80, done)

        def wipe(layout):
            while layout.count():
                item = layout.takeAt(0)
                if item.widget():
                    item.widget().hide()  # otherwise it stays visible until it is deleted
                    item.widget().deleteLater()
                elif item.layout():
                    wipe(item.layout())

        wipe(self.body)

    def section(self, title: str, rows, action: QWidget | list | None = None, note: str | None = None,
                note_cls: str | None = None):
        """Heading (+ buttons on the right), below it a card of rows or a custom element."""
        head = QHBoxLayout()
        head.setContentsMargins(4, 0, 0, 8)
        head.setSpacing(8)
        head.addWidget(_label(title, "sectionTitle"))
        head.addStretch()
        for a in (action if isinstance(action, list) else [action] if action else []):
            head.addWidget(a)
        self.body.addLayout(head)
        self.body.addWidget(rows if isinstance(rows, QWidget) else Card(rows))
        if note:
            self.body.addSpacing(8)
            n = _label(note, "rowDetail", cls=note_cls, wrap=True)
            n.setContentsMargins(4, 0, 0, 0)
            self.body.addWidget(n)
        self.body.addSpacing(28)


# ---------------------------------------------------------------- Main window

OVERVIEW, CHEATS, TROPHIES, CENSUS, GUIDE = range(5)


class MainWindow(QMainWindow):
    PAGES = [
        ("Overview", Icons.HOME),
        ("Cheats", Icons.LIVE),
        ("Great Ones & Diamonds", Icons.TROPHY),
        ("Population", Icons.CENSUS),
        ("Field Guide", Icons.GUIDE),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Hunter Tool")
        self.setWindowIcon(app_icon())
        self.resize(1060, 740)
        self.setMinimumSize(860, 540)
        self.status = game.Status()
        # Live connection
        self.live_proc: GameProcess | None = None
        self.live_stats: live.PlayerStats | None = None
        self.live_unaware: stealth.Unaware | None = None
        self.live_unaware_error: str | None = None
        self.live_animals: animals.AnimalTools | None = None
        self.live_switches: dict = {}  # player switches (player.SWITCHES), key -> switch
        self.live_switch_errors: dict[str, str] = {}
        self.live_undo: list[tuple[str, int]] = []  # (key, old value), newest last
        self.speed_factor = 5.0
        self.tp_point: tuple[float, float, float] | None = None
        self.tp_radius = 250
        self.tp_busy = False
        self.tp_note: tuple[str, str] | None = None
        self.live_connecting = False
        self.live_error: str | None = None
        self.live_note: tuple[str, str] | None = None  # last change (text, color class)
        self.live_tiles: dict[str, StatTile] = {}
        self.live_resets: dict[str, QPushButton] = {}
        # Great Ones & Diamonds (save populations)
        self.tro_reserve: int | None = None
        self.tro_species: str | None = None
        self.tro_go = "0"  # amount of Great Ones (key from AMOUNTS)
        self.tro_dia = "0"  # amount of diamonds for males
        self.tro_dia_f = "0"  # amount of diamonds for females
        self.tro_plan = (0, {}, [])  # (Great Ones, diamonds per sex, furs) as shown on the page
        self.tro_furs: dict[str, set] = {}  # species -> selected furs (internal names)
        self.tro_history_all = False  # history fully expanded
        self.tro_history_note: tuple[str, str] | None = None  # result of the last undo
        self.tro_note: tuple[str, str] | None = None
        self._tro_cache: dict = {}  # path -> (modification time, overview)
        # Population (counted from the save)
        self.cen_reserve: int | None = None
        self.cen_follow = True  # show the reserve the game saved last
        self.cen_sort = "name"
        self._cen_cache: dict = {}  # path -> (modification time, census)
        self._cen_stamp: dict = {}  # reserve -> modification time when the page was built
        self.rsp_log = respawns.default_log()  # replacement log (which animal replaced which)
        self._rsp_busy = False   # a background check is running
        self._rsp_fresh = False  # it has found new replacements
        # Field Guide
        self.fg_tab = "species"
        self.fg_reserve: int | None = None
        self.fg_species: str | None = None
        self.live_bridge = _Bridge()
        self.live_bridge.done.connect(self._live_connected)
        self.live_bridge.teleported.connect(self._tp_done)
        self.live_bridge.prepared.connect(self._unaware_prepared)

        root = QWidget()
        root.setObjectName("content")
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self._build_sidebar())
        self.stack = QStackedWidget()
        self.pages = [
            Page("Overview", "Your game at a glance."),
            Page("Cheats", "Change your stats and switch on cheats while you play. "
                           "Everything takes effect immediately. Single player only."),
            Page("Great Ones & Diamonds", "Turn the animals in your save into Great Ones, diamonds and "
                                          "rare fur colors. Single player only."),
            Page("Population", "Every animal on a reserve, counted from your save. The page updates by itself "
                               "whenever the game saves."),
            Page("Field Guide", "How the game decides where animals are, how they sense you, and how "
                                "Great Ones, diamonds and furs come about. Values are from the game's own files "
                                "wherever possible."),
        ]
        for p in self.pages:
            self.stack.addWidget(p)
        h.addWidget(self.stack, stretch=1)
        self.setCentralWidget(root)
        self._build_menu()

        self.nav.setCurrentRow(0)
        self.refresh()
        # check the game status every 4 seconds (for the display at the top of the sidebar)
        self.poll = QTimer(self, interval=4000, timeout=self._poll_game)
        self.poll.start()
        self.live_timer = QTimer(self, interval=LIVE_REFRESH_MS, timeout=self._live_tick)
        self.live_timer.start()
        # Population page: rebuild when the game has written a population file
        self.cen_timer = QTimer(self, interval=3000, timeout=self._cen_tick)
        self.cen_timer.start()

    # ------------------------------------------------------------------ Building
    def _build_sidebar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(236)
        v = QVBoxLayout(side)
        v.setContentsMargins(12, 18, 12, 12)
        v.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(6, 0, 0, 0)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(28, 28))
        head.addWidget(logo)
        head.addSpacing(8)
        head.addWidget(_label("Hunter Tool", "appName"))
        head.addStretch()
        v.addLayout(head)
        v.addSpacing(12)
        # Signature element: always shows whether the game is running (basis of all live features)
        self.pill = _label("", "statusPill")
        self.pill.setTextInteractionFlags(Qt.NoTextInteraction)
        pill_row = QHBoxLayout()
        pill_row.setContentsMargins(6, 0, 0, 0)
        pill_row.addWidget(self.pill)
        pill_row.addStretch()
        v.addLayout(pill_row)
        v.addSpacing(16)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setIconSize(QSize(18, 18))
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for name, _ in self.PAGES:
            self.nav.addItem(QListWidgetItem(name))
        self.nav.currentRowChanged.connect(self._show_page)
        v.addWidget(self.nav, stretch=1)
        self.sidebar = side
        return side

    def _build_menu(self) -> None:
        mb = self.menuBar()
        m = mb.addMenu("&File")
        self._act(m, "Open Game Folder", self.open_game_dir, "Ctrl+O")
        self._act(m, "Open Save Folder", self.open_saves_dir)
        self._act(m, "Open Backup Folder", self.open_backup_dir)
        self._act(m, "Open Change Log", self.open_live_log)
        m.addSeparator()
        self._act(m, "Exit", self.close, "Ctrl+Q")

        m = mb.addMenu("&View")
        for i, (name, _) in enumerate(self.PAGES):
            self._act(m, name, lambda i=i: self.nav.setCurrentRow(i), f"Ctrl+{i + 1}")
        m.addSeparator()
        self.toggle_sidebar = self._act(m, "Hide Sidebar", self._toggle_sidebar, "Ctrl+Alt+S")
        self._act(m, "Refresh", self.refresh, QKeySequence.Refresh)

        m = mb.addMenu("&Help")
        self._act(m, "About Hunter Tool", self._about)

    def _act(self, menu, text, slot, shortcut=None) -> QAction:
        a = QAction(text, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(shortcut)
        menu.addAction(a)
        return a

    def apply_theme(self, dark: bool | None = None) -> None:
        """Colors after the Windows setting; dark=True/False forces a mode (for screenshots)."""
        if dark is None:
            dark = QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        colors = theme.DARK if dark else theme.LIGHT
        self.colors = colors
        QApplication.instance().setStyleSheet(theme.stylesheet(colors, _chevron(colors["label2"])))
        for i, (_, glyph) in enumerate(self.PAGES):
            self.nav.item(i).setIcon(glyph_icon(glyph, colors["accent_text"]))
        self.refresh()

    # ------------------------------------------------------------------ Navigation
    def _show_page(self, index: int) -> None:
        if index >= 0:
            self.stack.setCurrentIndex(index)
            if index == CENSUS:
                self._cen_tick()

    def _toggle_sidebar(self) -> None:
        visible = not self.sidebar.isVisible()
        self.sidebar.setVisible(visible)
        self.toggle_sidebar.setText("Hide Sidebar" if visible else "Show Sidebar")

    # ------------------------------------------------------------------ Data
    def refresh(self) -> None:
        if not hasattr(self, "colors"):
            return  # apply_theme() calls refresh() as soon as the colors are set
        self.status = game.collect_status()
        self._update_pill()
        self._fill_overview()
        self._fill_live()
        self._fill_trophies()
        self._fill_census()
        self._fill_guide()

    def _poll_game(self) -> None:
        running = game.is_game_running()
        if running != self.status.game_running:
            if not running:
                self._live_disconnect()
            self.refresh()

    def _update_pill(self) -> None:
        if self.status.game_running:
            self.pill.setText("●  Game running")
            self.pill.setProperty("state", "ok")
        else:
            self.pill.setText("○  Game not running")
            self.pill.setProperty("state", "off")
        self.pill.style().unpolish(self.pill)
        self.pill.style().polish(self.pill)

    # ------------------------------------------------------------------ Overview
    def _fill_overview(self) -> None:
        p, s = self.pages[OVERVIEW], self.status
        p.clear()
        accent = self.colors["accent_text"]
        cheats = FeatureTile(glyph_pixmap(Icons.LIVE, accent, 26), "Cheats",
                             "Money, skill points, unlimited ammo, super speed and more. "
                             "Works live while you play.")
        cheats.clicked.connect(lambda: self.nav.setCurrentRow(CHEATS))
        pop = FeatureTile(glyph_pixmap(Icons.TROPHY, accent, 26), "Great Ones & Diamonds",
                          "Turn the animals of a reserve into Great Ones, diamonds and rare furs.")
        pop.clicked.connect(lambda: self.nav.setCurrentRow(TROPHIES))
        cen = FeatureTile(glyph_pixmap(Icons.CENSUS, accent, 26), "Population",
                          "How many animals of each species, Great Ones, diamonds and rare furs are on a reserve.")
        cen.clicked.connect(lambda: self.nav.setCurrentRow(CENSUS))
        fg = FeatureTile(glyph_pixmap(Icons.GUIDE, accent, 26), "Field Guide",
                         "Need zone times, senses, fur odds and how respawns, pressure and Great Ones work.")
        fg.clicked.connect(lambda: self.nav.setCurrentRow(GUIDE))
        p.section("What do you want to do?", _grid([cheats, pop, cen, fg]))

        if not s.game:
            p.section("Game", [_row("Game not found",
                                    "Hunter Tool looks for theHunter: Call of the Wild in Steam and in the "
                                    "Epic Games Launcher.", value="Missing", value_cls="bad")])
        else:
            open_btn = _button("Open")
            open_btn.clicked.connect(self.open_game_dir)
            version = "Steam build" if s.game.launcher == game.STEAM else "Epic Games version"
            p.section("Game", [
                _row("Status", value="Running" if s.game_running else "Not running",
                     value_cls="ok" if s.game_running else "secondary"),
                _row("Store", value=s.game.launcher),
                _row("Version", version, value=s.game.version),
                _row("Last updated", value=_fmt_dt(s.game.last_updated)),
                _row("Game folder", str(s.game.path), open_btn, wrap=False),
            ])

        backups = _button("Open")
        backups.clicked.connect(self.open_backup_dir)
        backup_row = _row("Backups", "Hunter Tool backs up your saves before it changes anything.", backups)
        if not s.saves:
            p.section("Save", [_row("No save found", "A save is created once you have played the game."),
                               backup_row])
            return
        sv = s.saves[0]
        open_save = _button("Open")
        open_save.clicked.connect(self.open_saves_dir)
        rows = [
            _row(f"{sv.launcher} account {sv.account_id}", f"Last saved: {_fmt_dt(sv.last_modified)}", open_save,
                 value=_plural(sv.population_files, "reserve")),
            backup_row,
        ]
        p.section("Save", rows, note="Hunter Tool uses the save you played most recently."
                  if len(s.saves) > 1 else None)

    # ------------------------------------------------------------------ Cheats
    def _fill_live(self) -> None:
        p = self.pages[CHEATS]
        p.clear()
        self.live_tiles, self.live_resets = {}, {}
        values = None
        if self.live_stats:
            try:
                values = self.live_stats.read_all()
            except OSError:
                self._live_disconnect()
                self.live_error = "The connection to the game was lost. Please connect again."

        # --- Connection
        if not self.status.game_running:
            p.section("Connection", [_row(
                "Game not running",
                "Start theHunter: Call of the Wild and load a single-player save. Then connect here.",
                value="Not connected", value_cls="secondary")])
            return
        if values is None:
            btn = _button("Connecting …" if self.live_connecting else "Connect", primary=True,
                          tooltip="Finds your player data in the running game.")
            btn.setEnabled(not self.live_connecting)
            btn.clicked.connect(self.live_connect)
            detail = ("Load a single-player save first and wait until you are standing in the reserve. "
                      "Don't use it in multiplayer.")
            p.section("Connection", [_row("Connect to the game", detail, btn)],
                      note=f"{Icons_text('bad')} {self.live_error}" if self.live_error else None,
                      note_cls="bad")
            return

        undo = _button("Undo", tooltip="Takes back the last change to a value")
        undo.setEnabled(bool(self.live_undo))
        undo.clicked.connect(self.live_undo_last)
        log_btn = _button("Change Log", tooltip="Every change with its old and new value")
        log_btn.clicked.connect(self.open_live_log)
        text, cls = self.live_note or ("Values are read from the game every 2 seconds.", None)
        row = _row("theHunter: Call of the Wild", text, value=f"{Icons_text('ok')} Connected", value_cls="ok")
        _set_cls(row, cls)
        p.section("Connection", [row], [undo, log_btn],
                  note="Cheats stay on while Hunter Tool is open or minimized. Closing Hunter Tool (×) "
                       "turns everything off.")

        # --- Player values as tiles
        for section, title in (("player", "Player"), ("weapons", "Weapon Score")):
            tiles = [self._value_tile(key, steps, values) for sec, key, steps in VALUES if sec == section]
            p.section(title, _grid(tiles))

        # --- Gameplay cheats
        if self.live_switches or self.live_switch_errors:
            p.section("Gameplay", _grid(self._switch_cards()))

        # --- Animals
        cards = []
        if self.live_unaware:
            cards.append(self._unaware_card())
        cards += self._switch_cards(player.ANIMAL_SWITCHES)
        if cards:
            p.section("Animals", _grid(cards))

        # --- Bring animals
        if self.live_animals:
            p.section("Bring Animals to a Spot", self._tp_rows(),
                      note="Tip: Set the spot some distance away, for example in a clearing, then walk back "
                           "to your position. Animals right next to you get scared and flee.")

    def _value_tile(self, key: str, steps: tuple[int, ...], values: dict) -> StatTile:
        """Tile with the current value, "+step" buttons and "Reset" (to 0). No text fields:
        the user repeatedly could not type into them (2026-12-12)."""
        title = live.FIELDS[key][1]
        buttons = []
        for step in steps:
            b = _button(f"+{_short(step)}", tooltip=f"Add {_num(step)}", name="step")
            b.setAccessibleName(f"Add {_num(step)} to {title}")
            b.clicked.connect(lambda _=False, s=step: self.live_add(key, s))
            buttons.append(b)
        reset = _button("Reset", tooltip="Set to 0 (you can undo it)", name="step")
        reset.setAccessibleName(f"Reset {title} to 0")
        reset.setEnabled(values[key] != 0)
        reset.clicked.connect(lambda: self.live_change(key, 0))
        buttons.append(reset)
        caption = f"Level {values['level']}" if key == "xp" else None
        tile = StatTile(title, _num(values[key]), caption, buttons)
        self.live_tiles[key] = tile
        self.live_resets[key] = reset
        return tile

    def _switch_cards(self, keys: tuple[str, ...] | None = None) -> list[QWidget]:
        """Cards of the switches from player.SWITCHES: without `keys` the gameplay cheats, otherwise only `keys`."""
        cards = []
        for key, title, detail, _ in player.SWITCHES:
            if (key in player.ANIMAL_SWITCHES) != (keys is not None) or (keys and key not in keys):
                continue
            sw_obj = self.live_switches.get(key)
            if sw_obj is None:
                err = self.live_switch_errors.get(key, "not found")
                sw = Switch(self.colors, False, title)
                sw.setEnabled(False)
                cards.append(ToggleCard(title, f"{Icons_text('bad')} Not available: {err}", sw, detail_cls="bad"))
                continue
            try:
                on = sw_obj.enabled
            except OSError:
                on = False
            sw = Switch(self.colors, on, title)
            sw.toggled.connect(lambda checked, k=key: self.live_toggle_switch(k, checked))
            extra = None
            if key == "speed":
                extra = _segmented([(f"{f:g}×", f) for f in SPEED_FACTORS], self.speed_factor,
                                   self.live_set_speed, "Speed")
                extra.setToolTip("How much faster than normal. Takes effect immediately.")
            if key == "freeze":
                detail += " Scared animals run in place."
            cards.append(ToggleCard(title, detail, sw, extra))
        return cards

    def _unaware_card(self) -> QWidget:
        title = "Animals Ignore You"
        ready = self.live_unaware.ready
        try:
            on = self.live_unaware.enabled
        except OSError:
            on = False
        sw = Switch(self.colors, on, title)
        sw.setEnabled(ready)
        sw.toggled.connect(self.live_toggle_unaware)
        cls = None
        if self.live_unaware_error:
            detail, cls = f"{Icons_text('bad')} Not available: {self.live_unaware_error}", "bad"
        elif not ready:
            detail = "Getting ready … Hunter Tool searches the game once per game start. This takes up to a minute."
        else:
            detail = ("Animals can't see, hear or smell you and ignore shots and hits. Calls and lures don't "
                      "work while it's on. After turning it off, reload your save (Main Menu → Continue).")
        return ToggleCard(title, detail, sw, detail_cls=cls)

    def _tp_rows(self) -> list[QWidget]:
        set_btn = _button("Set Here", tooltip="Your current position becomes the spot")
        set_btn.clicked.connect(self.tp_set_point)
        if self.tp_point:
            x, _, z = self.tp_point
            detail = f"Set at x {x:,.0f} · z {z:,.0f}"
        else:
            detail = "Stand where the animals should come to in the game."
        point_row = _row("Spot", detail, set_btn)

        seg = _segmented([(f"{r:,} m", r) for r in RADII], self.tp_radius,
                         lambda r: setattr(self, "tp_radius", r), "Radius")
        radius_row = _row("Radius", "Animals within this distance around you are brought over.", seg)

        go = _button("Bringing …" if self.tp_busy else "Bring Animals", primary=True,
                     tooltip="Teleports all animals around you to the spot")
        go.setEnabled(bool(self.tp_point) and not self.tp_busy)
        go.clicked.connect(self.tp_run)
        detail = "Takes a few seconds." if self.tp_point else "Set a spot first."
        cls = None
        if self.tp_note:
            detail, cls = self.tp_note
        last = _row("Bring animals", detail, go)
        _set_cls(last, cls)
        return [point_row, radius_row, last]

    def tp_set_point(self) -> None:
        if not self.live_animals:
            return
        try:
            self.tp_point = self.live_animals.player_pos()
        except (OSError, live.LiveError) as e:
            self.tp_note = (f"{Icons_text('bad')} Spot not set: {e}", "bad")
        else:
            self.tp_note = None  # the "Spot" row shows the new coordinates
        self._fill_live()

    def tp_run(self) -> None:
        if not (self.live_animals and self.tp_point) or self.tp_busy:
            return
        self.tp_busy = True
        self._fill_live()
        tools, point, radius = self.live_animals, self.tp_point, self.tp_radius

        def work() -> None:
            try:
                found = tools.find_animals(tools.player_pos(), radius)
                moved = tools.teleport(found, point)
                self.live_bridge.teleported.emit((len(found), moved, None))
            except Exception as e:  # bring errors from the background into the interface
                self.live_bridge.teleported.emit((0, 0, str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _tp_done(self, result) -> None:
        found, moved, error = result
        self.tp_busy = False
        if error:
            self.tp_note = (f"{Icons_text('bad')} Animals not brought: {error}", "bad")
        elif not found:
            self.tp_note = (f"{Icons_text('warn')} No animals found within {self.tp_radius:,} m", "warn")
        else:
            self.tp_note = (f"{Icons_text('ok')} Brought {moved} of {found} animals to the spot", "ok")
            live.log(f"Bring animals: {moved} of {found} (radius {self.tp_radius} m)")
        self._fill_live()

    # ------------------------------------------------------------------ Great Ones & Diamonds
    def _tro_dirs(self) -> tuple[Path | None, Path, Path]:
        """(save folder, backup folder, folder for change logs)"""
        save = self.status.saves[0].path if self.status.saves else None
        backups = game.data_dir() / "Backups"
        return save, backups, population.migrate_history(backups)

    def _tro_overview(self, path: Path) -> list:
        mtime = path.stat().st_mtime
        cached = self._tro_cache.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        info = population.reserve_overview(path)
        self._tro_cache[path] = (mtime, info)
        return info

    @staticmethod
    def _tro_describe(ch) -> str:
        """What a change did, in one line (for the history)."""
        parts = []
        if ch.go_count:
            parts.append(_plural(ch.go_count, "Great One"))
        parts += MainWindow._tro_dia_parts(ch.species, ch.dia_by_gender())
        if ch.rare:
            k = len(ch.furs)
            parts.append(_plural(k, "fur color") if k else "rare furs")  # older logs
        return f"{population.display_name(ch.species)}: " + " · ".join(parts)

    @staticmethod
    def _tro_dia_parts(species: str, dia: dict) -> list[str]:
        """"3 diamonds (males)", "5 × Silver (females)" (where a diamond is not possible);
        males only without suffix."""
        parts = []
        for g, n in sorted(dia.items()):
            if n:
                who = " (females)" if g == population.FEMALE else (" (males)" if len(dia) > 1 else "")
                medal = population.best_medal(species, g)
                if population.can_be_diamond(species, g):
                    parts.append(_plural(n, "diamond") + who)
                elif medal is not None and medal >= 0:
                    parts.append(f"{_num(n)} × {population.MEDALS[medal]}{who}")
                else:
                    parts.append(_plural(n, "top animal") + who)
        return parts

    def _fill_trophies(self) -> None:
        p = self.pages[TROPHIES]
        p.clear()
        save, _, _ = self._tro_dirs()
        files = population.population_files(save) if save else {}
        if not files:
            p.section("Reserve", [_row("No population files found",
                                       "They are created when you enter a reserve in the game.")])
            return

        # --- Reserve: chips instead of a drop-down, all visited reserves at a glance
        reserves = sorted(files, key=lambda r: population.RESERVES.get(r, str(r)))
        overview = {}
        for r in reserves:
            try:
                info = self._tro_overview(files[r])
            except Exception:  # damaged or unknown file: skip the reserve
                continue
            if info:
                overview[r] = info
        if not overview:
            p.section("Reserve", [_row("No animals found", "Your population files contain no animals.")])
            return
        if self.tro_reserve not in overview:
            self.tro_reserve = next(iter(overview))
        species = overview[self.tro_reserve]
        if self.tro_species not in {s.species for s in species}:
            self.tro_species = species[0].species
        info = next(s for s in species if s.species == self.tro_species)

        def choose(attr):
            def set_value(value):
                if getattr(self, attr) != value:
                    setattr(self, attr, value)
                    self.tro_note = None
                QTimer.singleShot(0, self._fill_trophies)  # don't rebuild in the middle of a signal
            return set_value

        box = QWidget()
        flow = FlowLayout()
        box.setLayout(flow)
        for r in overview:
            name = population.RESERVES.get(r, f"Reserve {r}")
            flow.addWidget(_chip(name, r == self.tro_reserve, lambda _=True, r=r: choose("tro_reserve")(r),
                                 exclusive=True))
        p.section("1  Reserve", box, note="These are the reserves you have visited so far.")

        # --- Species: tiles in a grid
        grid_box = QWidget()
        grid = QGridLayout(grid_box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        cols = 4
        for i, s in enumerate(species):
            tile = SpeciesTile(s.name, f"{_num(s.males)} ♂ · {_num(s.females)} ♀",
                               "Great One possible" if population.has_great_one(s.species) else None,
                               s.species == self.tro_species)
            tile.setToolTip(f"{_plural(s.males, 'male')}, {_plural(s.females, 'female')}")
            tile.clicked.connect(lambda _=False, sp=s.species: choose("tro_species")(sp))
            grid.addWidget(tile, i // cols, i % cols)
        for c in range(cols):
            grid.setColumnStretch(c, 1)
        p.section("2  Species", grid_box)

        # --- The selected species: three clear questions
        sp = info.species
        can_go = population.has_great_one(sp)
        if not can_go:
            self.tro_go = "0"
        sc_m = population.scoring(sp, population.MALE)
        sc_f = population.scoring(sp, population.FEMALE)
        female_trophy = bool(sc_f and sc_f.has_trophy)
        if not female_trophy:
            self.tro_dia_f = "0"
        go_n = self._tro_amount(self.tro_go, info.males) if can_go else 0
        rows = []

        if can_go:
            sc_go = population.scoring(sp, population.MALE, great_one=True)
            go_detail = (f"{_num(go_n)} of {_plural(info.males, 'male')} become Great Ones."
                         if go_n else f"The rare legendary animal of the species, always male, "
                                      f"{_pts(sc_go.score_low)} to {_pts(sc_go.score_high)} points.")
            rows.append(_row("Great Ones", go_detail,
                             _segmented(self.AMOUNTS, self.tro_go, choose("tro_go"), "Great Ones",
                                        size_like=["Rest"])))

        def dia_row(gender: int, attr: str, total: int, taken: int, sc, best: float):
            """"Diamonds" control for one sex. `taken`: already Great Ones (males only)."""
            sex = "males" if gender == population.MALE else "females"
            free = total - taken
            too_many = {key for _, key in self.AMOUNTS
                        if key not in ("0", "100") and self._tro_amount(key, total) > free}
            if not free:
                too_many.add("100")
            if getattr(self, attr) in too_many:
                setattr(self, attr, "0")
            key = getattr(self, attr)
            n = free if key == "100" else self._tro_amount(key, total)
            amounts = [(("Rest" if taken else text) if k == "100" else text, k) for text, k in self.AMOUNTS]
            diamond = population.can_be_diamond(sp, gender)
            medal = population.best_medal(sp, gender)
            medal_s = population.MEDALS[medal] if medal is not None and medal >= 0 else None
            what = "diamonds" if diamond else f"{medal_s.lower()}-rated" if medal_s else "top animals"
            if not total:
                detail = f"There are no {sex} of this species here."
            elif not sc or not sc.has_trophy:
                detail = f"{sex.capitalize()} of this species have no trophy rating, they only get heavier."
            elif not free:
                detail = "All males are already Great Ones."
            elif not diamond and not n:
                limit = population.medals(sp)[population.DIAMOND]
                detail = (f"{info.name} {sex} reach {medal_s or 'no medal'} at best: up to "
                          f"{_pts(sc.score_high)} points, diamond starts at {_pts(limit)}. "
                          "Selected animals get the best possible rating.")
            elif n:
                if taken and key == "100":
                    detail = f"The remaining {_num(n)} males become {what} (up to {_pts(sc.score_high)} points)."
                else:
                    detail = (f"{_num(n)} of {_num(total)} {sex} become {what} "
                              f"(up to {_pts(sc.score_high)} points).")
            elif taken:
                detail = (f"{_plural(free, 'male')} {'is' if free == 1 else 'are'} left besides the Great Ones."
                          + (" Grayed out: not that many are left." if too_many else ""))
            else:
                detail = (f"The highest rating the game can roll. Best animal here: {_pts(best)} of "
                          f"{_pts(sc.score_high)} points.")
            noun = "Diamonds" if diamond else "Best Rating"
            title = f"{noun} for {sex.capitalize()}" if female_trophy else noun
            rows.append(_row(title, detail,
                             _segmented(amounts, key, choose(attr), title, too_many, size_like=["Rest"])))
            return n

        dia = {population.MALE: dia_row(population.MALE, "tro_dia", info.males, go_n, sc_m, info.best_male)}
        if female_trophy:
            dia[population.FEMALE] = dia_row(population.FEMALE, "tro_dia_f", info.females, 0, sc_f,
                                             info.best_female)
        dia = {g: n for g, n in dia.items() if n}

        # Fur colors: chips, grouped by rarity
        furs = population.fur_options(sp)
        chosen = self.tro_furs.setdefault(sp, set())
        rare = {o.name for o in furs if o.rarity >= population.RARE}
        quick = None
        if rare:
            only_rare = chosen == rare
            quick = _button("Clear" if only_rare else "All Rare",
                            tooltip=None if only_rare else "Selects all rare and very rare furs")
            quick.clicked.connect(lambda: self._tro_set_furs(set() if only_rare else set(rare)))
        fur_detail = ("Every animal of this species gets one of the selected furs at random, as long as it "
                      "fits its sex." + (" Great Ones keep their own fur." if can_go else "")
                      if chosen else "Choose the furs the animals of this species should get.")
        rows.append(_row("Fur Colors", fur_detail, *([quick] if quick else [])))
        chips = QWidget()
        cv = QVBoxLayout(chips)
        cv.setContentsMargins(16, 0, 16, 14)
        cv.setSpacing(6)
        for rarity in (3, 2, 1, 0):
            group = [o for o in furs if o.rarity == rarity]
            if not group:
                continue
            cv.addWidget(_label(population.RARITY[rarity], "chipGroup"))
            gbox = QWidget()
            gflow = FlowLayout(6)
            gbox.setLayout(gflow)
            for o in group:
                who = "" if len(o.genders) == 2 else (" ♂" if population.MALE in o.genders else " ♀")
                tip = None if not who else ("Males only" if who == " ♂" else "Females only")
                gflow.addWidget(_chip(o.label + who, o.name in chosen,
                                      lambda on, n=o.name: self._tro_pick_fur(n, on), tooltip=tip))
            cv.addWidget(gbox)
            cv.addSpacing(4)
        if furs:
            rows.append(chips)
        p.section(f"3  {info.name}", rows)

        # --- Apply: summary in words
        running = self.status.game_running
        parts = []
        if go_n:
            parts.append(_plural(go_n, "Great One"))
        parts += self._tro_dia_parts(sp, dia)
        if chosen:
            parts.append(_plural(len(chosen), "fur color"))
        self.tro_plan = (go_n, dia, sorted(chosen))
        go = _button("Apply", primary=True, tooltip="Backs up your save and writes the change into it")
        go.setEnabled(bool(parts) and not running)
        go.clicked.connect(self.tro_apply)
        if running:
            detail, cls = (f"{Icons_text('warn')} Close the game first. It only reads the animals when it loads "
                           "and would overwrite the change the next time it saves."), "warn"
        elif self.tro_note:
            detail, cls = self.tro_note
        elif parts:
            detail, cls = "Then start the game and load the reserve.", None
        else:
            detail, cls = "Choose Great Ones, diamonds or fur colors above.", None
        where = f"{info.name} in {population.RESERVES.get(self.tro_reserve, '')}"
        row = _row(f"{where}: " + " · ".join(parts) if parts else where, detail, go)
        _set_cls(row, cls)
        p.section("4  Apply", [row], note="Hunter Tool backs up your whole save first. "
                                          "You can undo every change in the history below.")

        # --- History: undo each change on its own, newest on top
        _, _, log_dir = self._tro_dirs()
        entries = population.history(log_dir)
        if entries or self.tro_history_note:
            shown = entries if self.tro_history_all else entries[:self.HISTORY_SHORT]
            rows = []
            for path, ch in shown:
                undo = _button("Undo", tooltip="The animals of this change get their old values back")
                undo.setEnabled(not running)
                undo.setAccessibleName(f"Undo {self._tro_describe(ch)}")
                undo.clicked.connect(lambda _=False, f=path: self.tro_undo(f))
                rows.append(_row(
                    self._tro_describe(ch),
                    f"{population.RESERVES.get(ch.reserve, ch.reserve)} · {ch.time[:10]}, {ch.time[11:16]}",
                    undo))
            if len(entries) > self.HISTORY_SHORT:
                more = _button("Show Less" if self.tro_history_all else f"Show All {len(entries)}")
                more.setFlat(True)
                more.clicked.connect(self._tro_toggle_history)
                rows.append(_row("", None, more))
            if not rows:
                rows.append(_row("No changes", "Everything is the way the game left it."))
            undo_all = None
            if len(entries) > 1:
                undo_all = _button("Undo All", tooltip="Undoes all changes, newest first")
                undo_all.setEnabled(not running)
                undo_all.clicked.connect(self.tro_undo_all)
            note, note_cls = self.tro_history_note or (
                "You can undo every change on its own, older ones too and in any order. "
                "What later changes did to the same animals is kept.", None)
            p.section("History", rows, action=undo_all, note=note, note_cls=note_cls)

    HISTORY_SHORT = 5  # this many entries are visible without expanding

    def _tro_toggle_history(self) -> None:
        self.tro_history_all = not self.tro_history_all
        QTimer.singleShot(0, self._fill_trophies)

    def _tro_pick_fur(self, name: str, on: bool) -> None:
        chosen = self.tro_furs.setdefault(self.tro_species, set())
        (chosen.add if on else chosen.discard)(name)
        self.tro_note = None
        QTimer.singleShot(0, self._fill_trophies)

    def _tro_set_furs(self, names: set) -> None:
        self.tro_furs[self.tro_species] = set(names)
        self.tro_note = None
        QTimer.singleShot(0, self._fill_trophies)

    AMOUNTS = [("None", "0"), ("1", "1"), ("10%", "10"), ("25%", "25"), ("50%", "50"), ("All", "100")]

    @staticmethod
    def _tro_amount(key: str, total: int) -> int:
        """Number of animals for a choice from AMOUNTS (percentages refer to all animals of the sex)."""
        if key == "0" or not total:
            return 0
        if key == "1":
            return 1
        return max(1, round(total * int(key) / 100))

    def _tro_check_closed(self) -> bool:
        if game.is_game_running():
            self.tro_note = (f"{Icons_text('warn')} The game is running. Please close it first.", "warn")
            self.refresh()
            return False
        return True

    def tro_apply(self) -> None:
        save, backups, log_dir = self._tro_dirs()
        if not (save and self.tro_reserve is not None and self.tro_species) or not self._tro_check_closed():
            return
        self.tro_history_note = None
        name = population.display_name(self.tro_species)
        go_n, dia, chosen = self.tro_plan
        self._rsp_sync()
        try:
            ch = population.make_top_animals(save, backups, self.tro_reserve, self.tro_species,
                                             population.MALE, 0, furs=chosen, go_count=go_n, dia=dia)
            ch.save(log_dir)
        except (population.PopulationError, OSError, ValueError) as e:
            self.tro_note = (f"{Icons_text('bad')} Not changed: {e}", "bad")
        else:
            self._rsp_rebase(self.tro_reserve)
            where = population.RESERVES.get(self.tro_reserve)
            furs = sum("new_seed" in r and not r.get("great_one") for r in ch.animals)
            parts = []
            if ch.go_count:
                parts.append(_plural(ch.go_count, "Great One"))
            parts += self._tro_dia_parts(ch.species, ch.dia_by_gender())
            if chosen:
                parts.append(f"{_plural(furs, 'animal')} with a new fur")
            labels = ", ".join(population.fur_label(n) for n in chosen)
            live.log(f"Great Ones & Diamonds: {name} in {where}: " + ", ".join(parts)
                     + (f" ({labels})" if chosen else "") + f". Backup: {ch.backup}")
            self.tro_note = (f"{Icons_text('ok')} Done: {name} in {where}: " + ", ".join(parts)
                             + ". Start the game and load the reserve.", "ok")
            # reset the selection, so a second click does not do the same thing again
            self.tro_go = self.tro_dia = self.tro_dia_f = "0"
            self.tro_furs[self.tro_species] = set()
        self.refresh()

    def tro_undo(self, path: Path) -> None:
        save, backups, _ = self._tro_dirs()
        if not save or not self._tro_check_closed():
            return
        self.tro_history_note = self._tro_undo_one(save, backups, path)
        self.tro_note = None
        self.refresh()

    def _tro_undo_one(self, save: Path, backups: Path, path: Path) -> tuple[str, str]:
        """Undoes one change; result as (text, color class) for the history."""
        self._rsp_sync()
        try:
            ch = population.Change.load(path)
            entries = population.history(path.parent)  # newest first
            idx = next((i for i, (p, _) in enumerate(entries) if p == path), len(entries))
            later = list(reversed(entries[:idx]))  # newer changes, oldest first
            res = population.undo(save, backups, ch, later=[c for _, c in later])
            for p, c in later:  # they may have taken over original values
                c.write(p)
            population.mark_undone(path)
        except (population.PopulationError, OSError, ValueError, TypeError) as e:
            return f"{Icons_text('bad')} Not undone: {e}", "bad"
        self._rsp_rebase(ch.reserve)
        what = self._tro_describe(ch)
        live.log(f"Great Ones & Diamonds undone ({what}): {res.restored} restored, {res.skipped} skipped")
        text = f"{Icons_text('ok')} Undone: {what}. {_plural(res.restored, 'animal')} got their old values back"
        if res.skipped:
            text += f", {_num(res.skipped)} {'was' if res.skipped == 1 else 'were'} hunted in the meantime"
        return text + ".", "ok"

    def tro_undo_all(self) -> None:
        save, backups, log_dir = self._tro_dirs()
        entries = population.history(log_dir)
        if not save or not entries or not self._tro_check_closed():
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("Undo All")
        box.setText(f"Undo all {len(entries)} changes?")
        box.setInformativeText("The animals get their original values and furs back, newest change first. "
                               "Hunter Tool backs up your save first.")
        go = box.addButton("Undo All", QMessageBox.AcceptRole)
        box.addButton("Cancel", QMessageBox.RejectRole)
        box.setDefaultButton(go)
        box.exec()
        if box.clickedButton() is not go:
            return
        results = [self._tro_undo_one(save, backups, path) for path, _ in entries]
        bad = [t for t, cls in results if cls == "bad"]
        if bad:
            self.tro_history_note = (f"{Icons_text('bad')} {len(entries) - len(bad)} of {len(entries)} "
                                     f"undone. {bad[0][2:]}", "bad")
        else:
            self.tro_history_note = (f"{Icons_text('ok')} All {len(entries)} changes undone.", "ok")
        self.refresh()

    # ------------------------------------------------------------------ Population
    CEN_SORT = [("Name", "name"), ("Animals", "total"), ("Great Ones", "great_ones"),
                ("Diamonds", "diamonds"), ("Rare Furs", "rare")]

    def _cen_files(self) -> dict:
        save = self.status.saves[0].path if self.status.saves else None
        return population.population_files(save) if save else {}

    def _cen_data(self, path: Path) -> census.ReserveCensus:
        mtime = path.stat().st_mtime
        cached = self._cen_cache.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        data = census.census(path)
        self._cen_cache[path] = (mtime, data)
        return data

    def _cen_tick(self) -> None:
        """Keeps the replacement log up to date, and rebuilds the page when the game has written a
        population file (the page only while it is shown)."""
        self._rsp_track()
        if self.stack.currentIndex() != CENSUS:
            return
        if self._rsp_fresh:
            self._rsp_fresh = False
            self._fill_census()
            return
        try:
            stamp = {r: f.stat().st_mtime for r, f in self._cen_files().items()}
        except OSError:
            return  # the game is writing right now; next time
        if stamp != self._cen_stamp:
            self._fill_census()

    def _rsp_track(self) -> None:
        """Checks changed population files for replacements, in the background (0.3 to 0.5 s per file)."""
        if self._rsp_busy:
            return
        try:
            todo = [f for f in self._cen_files().values() if not self.rsp_log.known(f)]
        except OSError:
            return
        if not todo:
            return
        self._rsp_busy = True

        def work() -> None:
            found = False
            for f in todo:
                try:
                    found |= bool(self.rsp_log.observe(f))
                except Exception:
                    pass  # the game is writing the file right now; next time
            self._rsp_fresh = self._rsp_fresh or found
            self._rsp_busy = False

        threading.Thread(target=work, daemon=True).start()

    def _rsp_sync(self) -> None:
        """Brings the log up to date now (before Hunter Tool changes the save itself)."""
        for f in self._cen_files().values():
            try:
                self.rsp_log.observe(f)
            except Exception:
                pass

    def _rsp_rebase(self, reserve: int) -> None:
        """After a change by Hunter Tool: its new animals are no replacements."""
        f = self._cen_files().get(reserve)
        if f:
            try:
                self.rsp_log.rebase(f)
            except Exception:
                pass

    def _cen_choose(self, reserve: int, current: int | None) -> None:
        self.cen_reserve = reserve
        self.cen_follow = reserve == current  # choosing the current reserve follows the game again
        QTimer.singleShot(0, self._fill_census)

    def _cen_set_sort(self, key: str) -> None:
        self.cen_sort = key
        QTimer.singleShot(0, self._fill_census)

    def _fill_census(self) -> None:
        p = self.pages[CENSUS]
        p.clear()
        files = self._cen_files()
        try:
            self._cen_stamp = {r: f.stat().st_mtime for r, f in files.items()}
        except OSError:
            self._cen_stamp = {}
        if not files:
            p.section("Reserve", [_row("No population files found",
                                       "The game creates one when you enter a reserve for the first time.")])
            return
        current = census.current_reserve(files)
        if self.cen_follow or self.cen_reserve not in files:
            self.cen_reserve = current
        try:
            c = self._cen_data(files[self.cen_reserve])
        except Exception as e:  # damaged file or the game is writing it right now
            p.section("Reserve", [_row("Could not read the population file", str(e))])
            return

        # --- Reserve chips, the one the game saved last first
        box = QWidget()
        flow = FlowLayout()
        box.setLayout(flow)
        order = sorted(files, key=lambda r: (r != current, population.RESERVES.get(r, str(r))))
        for r in order:
            name = population.RESERVES.get(r, f"Reserve {r}")
            flow.addWidget(_chip(name, r == self.cen_reserve,
                                 lambda _=True, r=r: self._cen_choose(r, current), exclusive=True,
                                 tooltip="The reserve the game saved last" if r == current else None))
        saved = files[current].stat().st_mtime
        when = datetime.fromtimestamp(saved).strftime("%H:%M") if saved else "?"
        follow = (" This page follows it when you change reserves." if self.cen_follow
                  else " Click it to follow the game again.")
        p.section("Reserve", box, note=f"The game last saved {population.RESERVES.get(current, current)} at "
                                       f"{when}.{follow} It saves when you shoot, harvest or go to the main menu, "
                                       "not when you sleep.")

        # --- Totals as figures
        rare = c.sum("rare") + c.sum("very_rare")
        tiles = [
            FigureTile("Animals", _num(c.sum("total")), f"{_num(c.sum('males'))} ♂ · {_num(c.sum('females'))} ♀"),
            FigureTile("Great Ones", _num(c.sum("great_ones"))),
            FigureTile("Diamonds", _num(c.sum("diamonds")), "without Great Ones"),
            FigureTile("Rare Furs", _num(rare), f"{_num(c.sum('very_rare'))} very rare"),
            FigureTile("Waiting", _num(c.sum("waiting")), "to respawn"),
        ]
        tiles[4].setToolTip("Harvested animals whose replacement has not appeared yet")
        p.section(c.name, _grid(tiles, cols=5), note=f"Saved {c.saved:%Y-%m-%d, %H:%M}.")

        # --- Table of the species
        keys = {"name": lambda s: s.name, "total": lambda s: -s.total, "great_ones": lambda s: -s.great_ones,
                "diamonds": lambda s: -s.diamonds, "rare": lambda s: -(s.rare + s.very_rare)}
        species = sorted(c.species, key=lambda s: (keys[self.cen_sort](s), s.name))
        rows = [[(s.name, "strong"), _num(s.males), _num(s.females), _count(s.great_ones, True),
                 _count(s.diamonds, True), _count(s.rare), _count(s.very_rare), _count(s.waiting)]
                for s in species]
        sort = _segmented(self.CEN_SORT, self.cen_sort, self._cen_set_sort, "Sort by")
        p.section("Species", _table(["Species", "Males", "Females", "Great Ones", "Diamonds", "Rare fur",
                                     "Very rare", "Waiting"], rows), action=sort,
                  note="Diamonds: rating at or above the diamond threshold of the species. Waiting: harvested, "
                       "the replacement has not appeared yet.")

        # --- Hunting pressure
        dead = guide.hunting_pressure()["dead_zone"]
        pressured, dead_km2 = c.km2(c.pressure_cells), c.km2(c.dead_cells)
        p.section("Hunting Pressure", [
            _row("Area with hunting pressure", "Every kill adds pressure within about 128 m. It fades over time.",
                 value=f"{pressured:.2f} km²"),
            _row("Dead zones", f"Pressure of {dead} or more: animals avoid these areas and their need zones "
                               "disappear.", value=f"{dead_km2:.2f} km²",
                 value_cls="warn" if c.dead_cells else None),
        ], note="See Field Guide › Game Mechanics for how hunting pressure works.")
        self._census_replacements(p)

    def _census_replacements(self, p: Page) -> None:
        """The replacement log: does the game spawn better animals for the ones you harvest?"""
        events = self.rsp_log.events()
        how = ("Hunter Tool notes every replacement while it is running: which animal the game spawned for "
               "which harvested animal. Weight is shown as its place in the range of the species and sex: "
               "0 % is the lightest possible animal, 100 % the heaviest.")
        if not events:
            p.section("Replacements", [_row("No replacements seen yet",
                                            "Keep Hunter Tool open while you hunt. A replacement shows up when "
                                            "the game has spawned it and saved.")], note=how)
            return
        s = respawns.summarize(events)
        pct = lambda x: f"{round(x * 100)} %"  # noqa: E731
        share = lambda n: f"{_num(n)} of {_num(s.count)}"  # noqa: E731
        since = datetime.fromisoformat(events[0]["time"])
        rows = [_row("Replacements seen", f"On all reserves since {since:%b %d}.", value=_num(s.count))]
        if s.compared:
            same = s.compared - s.heavier - s.lighter
            rows.append(_row("Heavier than the animal they replaced",
                             f"{_num(s.lighter)} lighter" + (f", {_num(same)} the same" if same else "")
                             + ". Counts only pairs where it is clear which animal replaced which.",
                             value=f"{_num(s.heavier)} of {_num(s.compared)}"))
            rows.append(_row("Average weight", "Harvested animals → their replacements.",
                             value=f"{pct(s.harvested_pos)} → {pct(s.replacement_pos)}"))
        rows.append(_row("Diamonds among them", "Great Ones not included.", value=share(s.diamonds)))
        rows.append(_row("Great Ones among them", None, value=share(s.great_ones)))
        if s.fur_known:
            rows.append(_row("Rare furs among them", f"Of {_num(s.fur_known)} replacements whose fur is known.",
                             value=f"{_num(s.rare_furs)} of {_num(s.fur_known)}"))
        p.section("Replacements", rows, note=how)

        table = []
        for ev in reversed(events[-12:]):
            sp, g, h, r = ev["species"], ev["gender"], ev["harvested"], ev["replacement"]
            a, b = respawns.weight_position(sp, g, h["weight"]), respawns.weight_position(sp, g, r["weight"])
            if r["great_one"]:
                b = None  # Great Ones have their own weight range
            tags = []
            if r["great_one"]:
                tags.append("Great One")
            elif respawns.is_diamond(sp, r["score"]):
                tags.append("Diamond")
            if (r["rarity"] or 0) >= population.RARE and not r["great_one"]:
                tags.append("very rare fur" if r["rarity"] >= population.VERY_RARE else "rare fur")
            new = " · ".join(([pct(b)] if b is not None else []) + tags) or "–"
            if a is None or b is None:
                change = ("–", "secondary")
            else:
                d = round((b - a) * 100)
                change = (f"{d:+d} %".replace("-", "−") if d else "±0 %", "secondary" if ev.get("ambiguous") else None)
            when = datetime.fromisoformat(ev["time"])
            table.append([f"{when:%b %d, %H:%M}", (population.display_name(sp), "strong"),
                          population.RESERVES.get(ev["reserve"], str(ev["reserve"])), "♂" if g == 1 else "♀",
                          pct(a) if a is not None else "–", (new, "strong" if tags else None),
                          (change[0] + (" ?" if ev.get("ambiguous") else ""), change[1])])
        p.section("Latest Replacements", _table(["Time", "Species", "Reserve", "Sex", "Harvested", "Replacement",
                                                 "Change"], table, left_cols=4),
                  note="Change: how far the replacement's weight lies above or below the harvested animal's. "
                       "? = several animals of the same sex were replaced at once, so which replaced which is a "
                       "guess; these do not count for the figures above. If you shot a replacement before the "
                       "game saved it, its fur is unknown.")

    # ------------------------------------------------------------------ Field Guide
    FG_TABS = [("Species", "species"), ("Game Mechanics", "mechanics"), ("How the Cheats Work", "cheats")]

    def _fg_set(self, attr: str, value) -> None:
        if getattr(self, attr) != value:
            setattr(self, attr, value)
            QTimer.singleShot(0, self._fill_guide)

    def _fill_guide(self) -> None:
        p = self.pages[GUIDE]
        p.clear()
        tabs = _segmented(self.FG_TABS, self.fg_tab, lambda v: self._fg_set("fg_tab", v), "Field Guide section")
        p.body.addWidget(tabs, alignment=Qt.AlignLeft)
        p.body.addSpacing(24)
        if self.fg_tab == "mechanics":
            self._guide_mechanics(p)
        elif self.fg_tab == "cheats":
            self._guide_cheats(p)
        else:
            self._guide_species(p)

    def _combo(self, items: list[tuple[str, object]], current, on_change, name: str) -> QComboBox:
        """Pop-up button (pop-up-buttons.md): a flat list of choices, the current one shown."""
        box = QComboBox()
        box.setAccessibleName(name)
        box.setMinimumWidth(260)
        box.setMaxVisibleItems(20)
        box.setCursor(Qt.PointingHandCursor)
        for text, value in items:
            box.addItem(text, value)
        box.setCurrentIndex(max(0, next((i for i, (_, v) in enumerate(items) if v == current), 0)))
        box.currentIndexChanged.connect(lambda i: on_change(box.itemData(i)))
        return box

    def _guide_species(self, p: Page) -> None:
        reserves = guide.reserve_ids()
        if self.fg_reserve not in reserves:
            files = self._cen_files()
            cur = census.current_reserve(files) if files else None
            self.fg_reserve = cur if cur in reserves else reserves[0]
        species = guide.reserve_species(self.fg_reserve)
        if self.fg_species not in species:
            self.fg_species = species[0]
        sp, r = self.fg_species, self.fg_reserve
        name = population.display_name(sp)
        res_box = self._combo([(population.RESERVES.get(x, str(x)), x) for x in reserves], r,
                              lambda v: self._fg_set("fg_reserve", v), "Reserve")
        sp_box = self._combo([(population.display_name(x), x) for x in species], sp,
                             lambda v: self._fg_set("fg_species", v), "Species")
        p.section("Choose", [_row("Reserve", None, res_box), _row("Species", f"{len(species)} species live here.",
                                                                  sp_box)])

        # --- At a glance
        rows = []
        t = guide.population_target(r, sp)
        if t:
            parts = [f"{_num(t.males)} males, {_num(t.females)} females"]
            if t.solo_males or t.solo_females:
                parts.append(f"{_num(t.solo_males + t.solo_females)} of them alone")
            sizes = sorted({x for g in t.group_sizes for x in g})
            if sizes:
                parts.append(f"groups of {sizes[0]} to {sizes[-1]}" if sizes[0] != sizes[-1] else f"groups of {sizes[0]}")
            rows.append(_row("Population", " · ".join(parts) + ". The game creates them when you first enter "
                             "the reserve and replaces every harvested animal.", value=_plural(t.total, "animal")))
        for g, word in ((population.MALE, "Males"), (population.FEMALE, "Females")):
            sc = population.scoring(sp, g)
            if not sc:
                continue
            medal = population.best_medal(sp, g)
            best = population.MEDALS[medal] if medal is not None and medal >= 0 else "No trophy"
            rating = (f"{sc.score_low:.1f} to {sc.score_high:.1f} points" if sc.has_trophy
                      else "no trophy rating")
            rows.append(_row(word, f"{sc.weight_low:g} to {sc.weight_high:g} kg · {rating}",
                             value=f"Best: {best}" if sc.has_trophy else best))
        if population.has_great_one(sp):
            go = population.scoring(sp, population.MALE, great_one=True)
            rows.append(_row("Great One", f"Males only. {go.weight_low:g} to {go.weight_high:g} kg, "
                             f"{go.score_low:.1f} to {go.score_high:.1f} points, own furs.", value="Yes",
                             value_cls="ok"))
        else:
            rows.append(_row("Great One", None, value="None"))
        m = population.medals(sp)
        if m:
            rows.append(_row("Medal thresholds", " · ".join(f"{population.MEDALS[i]} {round(m[i], 1):g}"
                                                            for i in range(4)),
                             value="points"))
        levels = population._data()["species"].get(sp, {}).get("levels") or []
        if levels:
            rows.append(_row("Difficulty levels", "Heavier animals have higher levels.", value=str(len(levels))))
        p.section(f"{name} in {population.RESERVES.get(r, r)}", rows)

        # --- Daily schedule
        slots = guide.need_slots(r, sp)
        if slots:
            wrap = QWidget()
            v = QVBoxLayout(wrap)
            v.setContentsMargins(16, 16, 16, 12)
            v.setSpacing(10)
            v.addWidget(NeedTimeline(slots, self.colors))
            v.addWidget(_label(" · ".join(f"{guide.NEEDS[s.kind]} {s.label}" for s in slots), "rowDetail",
                               wrap=True))
            over = guide.overlap_hours(r, sp)
            note = "In-game time." + (f" Each phase can run up to {over * 60:g} minutes longer." if over else "")
            if not any(s.kind == guide.DRINK for s in slots):
                note += f" {name} never visit a drink zone."
            p.section("Need Zones", Card([wrap]), note=note + " Hunting pressure keeps animals away from their zones.")

        # --- Senses
        se = guide.senses(sp)
        if se:
            dom = {"Vision": ("vision_still", "vision_moving"), "Hearing": ("hearing",), "Scent": ("scent",)}.get(
                se.get("dominant") or "", ())
            rows = []
            for key, label in guide.SENSES:
                rating = se.get(key)
                if rating is None:
                    continue
                title = label + ("  ·  dominant" if key in dom else "")
                rows.append(_row(title, None, SenseMeter(rating, self.colors, label), value=guide.RATINGS[rating]))
            if se.get("difficulty") is not None:
                rows.append(_row("Difficulty", "How hard the species is to approach overall.",
                                 value=guide.DIFFICULTY[se["difficulty"]]))
            if se.get("nervous_max_s"):
                lo, hi = se["nervous_min_s"] / 60, se["nervous_max_s"] / 60
                rows.append(_row("Calms down after", "How long it stays nervous after a scare.",
                                 value=f"{lo:g} to {hi:g} min"))
            if se.get("aggression_hard"):
                rows.append(_row("May attack", "Chance to charge when it feels cornered.",
                                 value=f"{se['aggression_easy'] * 100:g} to {se['aggression_hard'] * 100:g} %",
                                 value_cls="warn"))
            p.section("Senses", rows, note="The ratings scale how far the senses reach. Game Mechanics › Senses "
                                           "has the distances.")

        # --- Fur colors
        odds = guide.fur_odds(sp)
        if odds:
            def pct(x):
                if x is None:
                    return ("–", "secondary")
                return f"{x:.2f} %" if x >= 0.01 else "< 0.01 %"
            rows = [[(o.label, "strong"), population.RARITY.get(o.rarity, ""), pct(o.male), pct(o.female)]
                    for o in odds]
            p.section("Fur Colors", _table(["Fur", "Rarity", "Males", "Females"], rows, left_cols=2),
                      note="Chance for every new animal. A dash: this sex never gets the fur."
                           + (" Great Ones roll from their own furs." if population.has_great_one(sp) else ""))

    def _guide_mechanics(self, p: Page) -> None:
        legend = [
            _fact_row("game", "Read from the game's own data files. Exact values."),
            _fact_row("help", "Quoted from the game's help texts."),
            _fact_row("seen", "Seen in save files or tested in the game while building Hunter Tool."),
            _fact_row("community", "Player reports and the fan wiki. Not confirmed by the developer or by us."),
        ]
        p.section("Where the Information Comes From", legend,
                  note="All values are for the unmodified game. How the Cheats Work explains what Hunter Tool "
                       "changes.")
        for a in guide.articles():
            rows = [_row(a.question, None)] + [_fact_row(f.source, f.text) for f in a.facts]
            p.section(a.title, rows)

    def _guide_cheats(self, p: Page) -> None:
        rows = []
        for c in guide.CHEATS:
            detail = (f"In the game: {c.game}\nWith Hunter Tool: {c.tool}" if c.game else c.tool)
            rows.append(_row(c.title, detail))
        p.section("How the Cheats Work", rows,
                  note="Switching a cheat off puts the game's original code and values back. Closing Hunter Tool "
                       "switches everything off.")

    # ------------------------------------------------------------------ Live actions
    def live_connect(self) -> None:
        if self.live_connecting or self.live_stats or not self.status.game_running:
            return
        self.live_connecting, self.live_error = True, None
        self._fill_live()

        def work() -> None:
            proc = None
            try:
                proc = GameProcess.attach()
                stats = live.PlayerStats(proc)
                try:
                    unaware = stealth.Unaware(proc)
                except live.LiveError:
                    unaware = None  # player values still work
                try:
                    tools = animals.AnimalTools(proc)
                except live.LiveError:
                    tools = None
                switches = player.load_switches(proc)
                self.live_bridge.done.emit((proc, stats, unaware, tools, switches, None))
            except Exception as e:  # bring errors from the background into the interface
                if proc:
                    proc.close()
                self.live_bridge.done.emit((None, None, None, None, ({}, {}), str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _live_connected(self, result) -> None:
        (self.live_proc, self.live_stats, self.live_unaware, self.live_animals,
         (self.live_switches, self.live_switch_errors), self.live_error) = result
        speed = self.live_switches.get("speed")
        if speed is not None:
            if speed.enabled:  # still switched on from before
                self.speed_factor = speed.factor
            speed.factor = self.speed_factor
        self.live_connecting = False
        self.live_note = None
        self.live_unaware_error = None
        self._fill_live()
        if self.live_unaware:
            unaware = self.live_unaware

            def prepare() -> None:
                try:
                    unaware.prepare()
                    self.live_bridge.prepared.emit((unaware, None))
                except Exception as e:  # bring errors from the background into the interface
                    self.live_bridge.prepared.emit((unaware, str(e)))

            threading.Thread(target=prepare, daemon=True).start()

    def _unaware_prepared(self, result) -> None:
        unaware, error = result
        if unaware is not self.live_unaware:
            return  # disconnected in the meantime
        self.live_unaware_error = error
        self._fill_live()

    def _live_disconnect(self) -> None:
        if self.live_proc:
            self.live_proc.close()
        self.live_proc = self.live_stats = self.live_unaware = self.live_animals = None
        self.live_switches, self.live_switch_errors = {}, {}
        self.live_unaware_error = None
        self.live_note = None
        self.live_undo = []
        self.tp_point = None

    def live_toggle_unaware(self, on: bool) -> None:
        if not (self.live_unaware and self.live_unaware.ready):
            return
        state = "on" if on else "off"
        try:
            self.live_unaware.set(on)
        except OSError as e:
            self.live_note = (f"{Icons_text('bad')} Animals Ignore You: not switched: {e}", "bad")
        else:
            live.log(f"Animals Ignore You: {state}")
            extra = "" if on else ". Reload your save now so that all animals react normally again."
            self.live_note = (f"{Icons_text('ok')} Animals Ignore You: {state}{extra}", "ok")
        self._fill_live()

    def live_toggle_switch(self, key: str, on: bool) -> None:
        sw = self.live_switches.get(key)
        if sw is None:
            return
        title = next(t for k, t, _, _ in player.SWITCHES if k == key)
        state = "on" if on else "off"
        try:
            sw.set(on)
        except (OSError, live.LiveError, MemoryError) as e:
            self.live_note = (f"{Icons_text('bad')} {title}: not switched: {e}", "bad")
        else:
            extra = f" ({self.speed_factor:g}×)" if key == "speed" and on else ""
            live.log(f"{title}: {state}{extra}")
            self.live_note = (f"{Icons_text('ok')} {title}: {state}{extra}", "ok")
        self._fill_live()

    def live_set_speed(self, factor: float) -> None:
        self.speed_factor = factor
        sw = self.live_switches.get("speed")
        if sw is not None:
            try:
                sw.set_factor(factor)
            except OSError as e:
                self.live_note = (f"{Icons_text('bad')} Speed not set: {e}", "bad")
            else:
                if sw.enabled:
                    live.log(f"Super Speed: {factor:g}×")
                    self.live_note = (f"{Icons_text('ok')} Super Speed: {factor:g}×", "ok")
        self._fill_live()

    def closeEvent(self, event) -> None:
        """When closing (red X, Ctrl+Q) take back all changes to the game.
        Minimizing ("–") does not trigger a closeEvent, then everything stays on."""
        for key, sw in self.live_switches.items():
            try:
                if sw.enabled:
                    sw.set(False)
                    title = next(t for k, t, _, _ in player.SWITCHES if k == key)
                    live.log(f"{title}: off (Hunter Tool closed)")
            except OSError:
                pass  # game already closed
        if self.live_unaware:  # even if the tables are still being searched: then only the code locations
            try:
                if self.live_unaware.enabled:
                    self.live_unaware.set(False)
                    live.log("Animals Ignore You: off (Hunter Tool closed)")
            except OSError:
                pass  # game already closed
        self._live_disconnect()
        super().closeEvent(event)

    def live_add(self, key: str, step: int) -> None:
        if not self.live_stats:
            return
        try:
            current = self.live_stats.read_all()[key]
        except OSError as e:
            self.live_note = (f"{Icons_text('bad')} {live.FIELDS[key][1]} not changed: {e}", "bad")
            self._fill_live()
            return
        self.live_change(key, min(current + step, MAX_VALUE))

    def live_change(self, key: str, value: int, undoing: bool = False) -> None:
        """Sets a value in the game. Every change goes onto the undo stack."""
        if not self.live_stats:
            return
        title = live.FIELDS[key][1]
        try:
            old = self.live_stats.set(key, value)
        except (OSError, ValueError) as e:
            self.live_note = (f"{Icons_text('bad')} {title} not changed: {e}", "bad")
        else:
            if not undoing:
                self.live_undo.append((key, old))
            text = (f"Undone: {title} is back at {_num(value)}" if undoing
                    else f"{title}: {_num(old)} → {_num(value)}")
            self.live_note = (f"{Icons_text('ok')} {text}", "ok")
        self._fill_live()

    def live_undo_last(self) -> None:
        if self.live_undo:
            key, old = self.live_undo.pop()
            self.live_change(key, old, undoing=True)

    def _live_tick(self) -> None:
        """Reads the values again regularly."""
        if not self.live_stats:
            return
        for sw in self.live_switches.values():
            if hasattr(sw, "maintain"):  # e.g. structure limits after a reserve change
                try:
                    sw.maintain()
                except (OSError, live.LiveError):
                    pass
        if self.stack.currentIndex() != CHEATS:
            return
        try:
            values = self.live_stats.read_all()
        except OSError:
            self._live_disconnect()
            self.live_error = "The connection to the game was lost. Please connect again."
            self._fill_live()
            return
        for key, tile in self.live_tiles.items():
            tile.value.setText(_num(values[key]))
            self.live_resets[key].setEnabled(values[key] != 0)

    # ------------------------------------------------------------------ Actions
    def open_live_log(self) -> None:
        log = live.log_path()
        if log.exists():
            os.startfile(log)
        else:
            self.open_backup_dir()

    def open_game_dir(self) -> None:
        if self.status.game:
            os.startfile(self.status.game.path)

    def open_saves_dir(self) -> None:
        if self.status.saves:
            os.startfile(self.status.saves[0].path)

    def open_backup_dir(self) -> None:
        folder = game.data_dir() / "Backups"
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)

    def _about(self) -> None:
        QMessageBox.about(
            self,
            "About Hunter Tool",
            f"<b>Hunter Tool {__version__}</b><br>A toolbox for theHunter: Call of the Wild.<br>"
            "Single player only.",
        )


def Icons_text(kind: str) -> str:
    """Small text symbol before state values, so the state is not shown by color alone."""
    return {"ok": "✓", "warn": "!", "bad": "✕"}[kind]


def main() -> int:
    if sys.platform == "win32":
        # own taskbar icon instead of Python's
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HunterTool.App")
    app = QApplication(sys.argv)
    app.setApplicationName("Hunter Tool")
    app.setWindowIcon(app_icon())
    app.setStyle("Fusion")
    win = MainWindow()
    win.apply_theme()
    app.styleHints().colorSchemeChanged.connect(lambda _: win.apply_theme())
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
