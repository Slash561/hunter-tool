"""Colors, fonts and stylesheet of the interface (light and dark mode).

Designed after Apple's Human Interface Guidelines (skill apple-design), carried over to Windows:
- Colors are named by role; the tool follows the Windows light/dark setting and has no
  switch of its own for it (dark-mode.md > "Avoid offering an app-specific appearance setting").
- Every color has exactly one meaning: orange = action/accent, green = running/fine,
  yellow = attention, red = error. States are always shown as text too, never by color alone.
- Font: Segoe UI (Windows system font), text 14 px, never smaller than 12 px
  (typography.md: desktop default 13 pt, minimum 10 pt).
- Controls at least 28 px high (accessibility.md: desktop default 28 x 28 pt).
- Contrast: all text colors reach at least 4.5:1 on their background, see contrast_report().
"""

from __future__ import annotations

FONT = "Segoe UI"
ICON_FONT = "Segoe MDL2 Assets"  # Windows 10 symbol font, one consistent style like SF Symbols


class Icons:
    HOME = ""
    LIVE = ""  # lightning bolt
    TROPHY = "\ue81d"  # target
    FOLDER = ""
    CHECK = ""
    WARNING = ""
    INFO = ""
    CENSUS = "\ue9d2"  # area chart (Population page)
    GUIDE = "\ue736"  # open book (Field Guide)


LIGHT = {
    "window": "#F2F2F7",  # background behind the cards
    "sidebar": "#E8E8ED",
    "card": "#FFFFFF",
    "separator": "#DCDCE0",
    "label": "#1D1D1F",
    "label2": "#636366",  # secondary text
    "selection": "#D9D9DF",  # selected sidebar item
    "fill": "#E5E5EA",  # normal buttons
    "fill_hover": "#D7D7DD",
    "segment_on": "#FFFFFF",  # selected segment of a segmented control
    "accent": "#C2410C",  # signal orange: main button, symbols
    "accent_hover": "#A8380A",
    "accent_text": "#C2410C",
    "on_accent": "#FFFFFF",
    "ok": "#166C2F",
    "warn": "#9A6700",
    "bad": "#CF222E",
    # Need zones (feed/drink/rest): categorical slots of the dataviz palette (aqua, blue, yellow),
    # checked for color blindness: worst pair protan/deutan Delta E 11.1 (target >= 8). Names are always
    # printed in the bar and listed below it (the light aqua and yellow are below 3:1 on white).
    "need_feed": "#00B894",
    "need_drink": "#257DE0",
    "need_rest": "#F2A600",
}

DARK = {
    "window": "#161618",
    "sidebar": "#1F1F22",
    "card": "#242427",
    "separator": "#3A3A3E",
    "label": "#F5F5F7",
    "label2": "#A1A1A6",
    "selection": "#38383C",
    "fill": "#38383C",
    "fill_hover": "#45454A",
    "segment_on": "#636366",
    "accent": "#C2410C",
    "accent_hover": "#A8380A",
    "accent_text": "#FB923C",
    "on_accent": "#FFFFFF",
    "ok": "#3FB950",
    "warn": "#D29922",
    "bad": "#F85149",
    "need_feed": "#00A888",
    "need_drink": "#338CED",
    "need_rest": "#D28E05",
}


def stylesheet(c: dict, chevron: str = "") -> str:
    return f"""
    * {{ font-family: "{FONT}"; font-size: 14px; color: {c['label']}; }}
    QMainWindow, #content {{ background: {c['window']}; }}
    QMenuBar {{ background: {c['window']}; padding: 2px 4px; }}
    QMenuBar::item {{ padding: 4px 10px; border-radius: 6px; }}
    QMenuBar::item:selected {{ background: {c['fill']}; }}
    QMenu {{ background: {c['card']}; border: 1px solid {c['separator']}; padding: 4px; }}
    QMenu::item {{ padding: 6px 28px 6px 12px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {c['accent']}; color: {c['on_accent']}; }}
    QMenu::item:disabled {{ color: {c['label2']}; }}
    QMenu::separator {{ height: 1px; background: {c['separator']}; margin: 4px 8px; }}

    #sidebar {{ background: {c['sidebar']}; border-right: 1px solid {c['separator']}; }}
    #appName {{ font-size: 17px; font-weight: 600; }}
    #nav {{ background: transparent; border: none; outline: none; }}
    #nav::item {{ height: 34px; padding-left: 8px; border-radius: 8px; margin: 1px 0; }}
    #nav::item:hover {{ background: {c['fill']}; }}
    #nav::item:selected {{ background: {c['selection']}; color: {c['label']}; }}

    QScrollArea, #page {{ background: transparent; border: none; }}
    #pageTitle {{ font-size: 26px; font-weight: 600; }}
    #pageSubtitle, .secondary {{ color: {c['label2']}; }}
    #sectionTitle {{ font-size: 13px; font-weight: 600; color: {c['label2']}; }}
    #card {{ background: {c['card']}; border: 1px solid {c['separator']}; border-radius: 12px; }}
    #separator {{ background: {c['separator']}; max-height: 1px; min-height: 1px; border: none; }}
    #rowTitle {{ font-weight: 600; }}
    #rowDetail {{ color: {c['label2']}; font-size: 13px; }}
    #rowValue {{ color: {c['label2']}; }}

    #statusPill {{ border-radius: 11px; padding: 3px 10px; font-size: 13px; font-weight: 600; }}
    #statusPill[state="ok"] {{ color: {c['ok']}; border: 1px solid {c['ok']}; }}
    #statusPill[state="off"] {{ color: {c['label2']}; border: 1px solid {c['separator']}; }}
    .ok, #rowValue[class="ok"], #rowDetail[class="ok"] {{ color: {c['ok']}; font-weight: 600; }}
    .warn, #rowValue[class="warn"], #rowDetail[class="warn"] {{ color: {c['warn']}; font-weight: 600; }}
    .bad, #rowValue[class="bad"], #rowDetail[class="bad"] {{ color: {c['bad']}; font-weight: 600; }}
    .accent {{ color: {c['accent_text']}; }}
    #badge {{ color: {c['label2']}; border: 1px solid {c['separator']}; border-radius: 9px;
              padding: 1px 8px; font-size: 12px; }}
    #badge[source="game"] {{ color: {c['accent_text']}; border-color: {c['accent_text']}; }}

    /* Tables (lists-and-tables.md): header in secondary text, numbers right-aligned */
    #tableHead {{ font-size: 12px; font-weight: 600; color: {c['label2']}; }}
    #tableCell[class="secondary"] {{ color: {c['label2']}; }}
    #tableCell[class="strong"] {{ font-weight: 600; }}
    #factText {{ font-size: 13px; }}

    QPushButton {{ background: {c['fill']}; border: none; border-radius: 8px;
                   padding: 0 14px; min-height: 30px; }}
    QPushButton:hover {{ background: {c['fill_hover']}; }}
    QPushButton:focus {{ outline: none; border: 2px solid {c['accent']}; }}
    QPushButton:disabled {{ color: {c['label2']}; }}
    QPushButton[primary="true"] {{ background: {c['accent']}; color: {c['on_accent']}; font-weight: 600; }}
    QPushButton[primary="true"]:hover {{ background: {c['accent_hover']}; }}
    QPushButton[primary="true"]:focus {{ border: 2px solid {c['label']}; }}
    QPushButton[primary="true"]:disabled {{ background: {c['fill']}; color: {c['label2']}; }}

    /* Chips: on/off buttons outside of lists (toggles.md), selected = filled + check mark */
    #chip {{ background: {c['card']}; border: 1px solid {c['separator']}; border-radius: 15px;
             padding: 0 12px; min-height: 28px; }}
    #chip:hover {{ background: {c['fill']}; }}
    #chip:checked {{ background: {c['accent']}; border-color: {c['accent']}; color: {c['on_accent']}; }}
    #chip:checked:hover {{ background: {c['accent_hover']}; }}
    #chip:focus {{ border: 2px solid {c['label']}; }}
    #chipGroup {{ font-size: 12px; font-weight: 600; color: {c['label2']}; }}

    /* Segmented control (segmented-controls.md): segments of equal width in one track */
    #segmented {{ background: {c['fill']}; border-radius: 9px; }}
    #segment {{ background: transparent; border: none; border-radius: 7px; padding: 0 8px;
                min-height: 26px; min-width: 44px; }}
    #segment:hover {{ background: {c['fill_hover']}; }}
    #segment:checked {{ background: {c['segment_on']}; font-weight: 600; }}
    #segment:focus {{ border: 2px solid {c['accent']}; }}
    #segment:disabled {{ color: {c['label2']}; }}

    /* Tiles for player values: big number, buttons below */
    #statTile, #toggleCard {{ background: {c['card']}; border: 1px solid {c['separator']}; border-radius: 12px; }}
    #statLabel {{ font-size: 13px; font-weight: 600; color: {c['label2']}; }}
    #statCaption {{ font-size: 13px; color: {c['label2']}; }}
    #statValue {{ font-size: 26px; font-weight: 600; }}
    QPushButton#step {{ padding: 0 10px; min-height: 28px; min-width: 44px; font-weight: 600; }}

    /* Large tiles on the overview */
    #featureTile {{ background: {c['card']}; border: 1px solid {c['separator']}; border-radius: 14px;
                    padding: 0; text-align: left; min-height: 136px; max-height: 136px; }}
    #featureTile:hover {{ border: 1px solid {c['accent']}; background: {c['card']}; }}
    #featureTile:focus {{ border: 2px solid {c['accent']}; }}
    #featureTitle {{ font-size: 17px; font-weight: 600; }}

    /* Tiles for the species (collections.md: grid) */
    #tile {{ background: {c['card']}; border: 1px solid {c['separator']}; border-radius: 12px;
             padding: 0; text-align: left; min-height: 74px; max-height: 74px; }}
    #tile:hover {{ background: {c['fill']}; }}
    #tile:checked {{ border: 2px solid {c['accent']}; }}
    #tile:focus {{ border: 2px solid {c['label']}; }}
    #tile:checked:focus {{ border: 2px solid {c['accent']}; }}
    #tileTitle {{ font-weight: 600; }}
    #tileDetail {{ color: {c['label2']}; font-size: 13px; }}
    #tileBadge {{ color: {c['accent_text']}; font-size: 12px; font-weight: 600; }}

    QComboBox {{ background: {c['fill']}; border: none; border-radius: 8px; padding: 0 10px;
                 min-height: 30px; }}
    QComboBox:hover {{ background: {c['fill_hover']}; }}
    QComboBox:focus {{ border: 2px solid {c['accent']}; }}
    QComboBox:disabled {{ color: {c['label2']}; }}
    QComboBox::drop-down {{ border: none; width: 26px; }}
    QComboBox::down-arrow {{ image: url("{chevron}"); width: 12px; height: 12px; }}
    QComboBox QAbstractItemView {{ background: {c['card']}; border: 1px solid {c['separator']};
                                   padding: 4px; outline: none;
                                   selection-background-color: {c['accent']};
                                   selection-color: {c['on_accent']}; }}

    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {c['fill_hover']}; border-radius: 3px; min-height: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
    QMessageBox {{ background: {c['card']}; }}
    QToolTip {{ background: {c['card']}; color: {c['label']}; border: 1px solid {c['separator']}; padding: 4px; }}
    """


# ---------------------------------------------------------------- Contrast (WCAG)


def _luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    chans = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [ch / 12.92 if ch <= 0.04045 else ((ch + 0.055) / 1.055) ** 2.4 for ch in chans]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(fg: str, bg: str) -> float:
    a, b = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


# Which text color sits on which background?
TEXT_PAIRS = [
    ("label", "card"), ("label", "window"), ("label", "sidebar"), ("label", "selection"), ("label", "fill"),
    ("label2", "card"), ("label2", "window"), ("label2", "sidebar"), ("label2", "fill"),
    ("label", "segment_on"), ("label", "fill_hover"),
    ("accent_text", "card"), ("on_accent", "accent"), ("on_accent", "accent_hover"),
    ("ok", "card"), ("ok", "sidebar"), ("warn", "card"), ("bad", "card"),
]


def contrast_report() -> list[tuple[str, str, str, float]]:
    rows = []
    for mode, c in (("light", LIGHT), ("dark", DARK)):
        for fg, bg in TEXT_PAIRS:
            rows.append((mode, fg, bg, contrast(c[fg], c[bg])))
    return rows
