"""Saves pictures of all pages in light and dark mode, without a screen (also over SSH).

Usage:  .venv\\Scripts\\python.exe scripts\\screenshot.py <target folder>

The "Cheats" page is shown connected with sample values (no access to the game),
the Field Guide once per tab.
Every page is captured at full height.
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PySide6.QtWidgets import QApplication  # noqa: E402

from hunter_tool import gui, player  # noqa: E402
from hunter_tool.gui import MainWindow  # noqa: E402


class FakeStats:
    def read_all(self):
        return {"level": 42, "xp": 1_234_567, "skill_points": 3, "perk_points": 0, "money": 1_063_616,
                "score_rifle": 25_400, "score_handgun": 3_100, "score_shotgun": 0, "score_bow": 870}


class FakeSwitch:
    def __init__(self, on=False):
        self.enabled, self.ready, self.factor = on, True, 5.0


def demo_live(win: MainWindow) -> None:
    win.status.game_running = True
    win.live_stats = FakeStats()
    win.live_switches = {k: FakeSwitch(k in ("ammo", "speed")) for k, *_ in player.SWITCHES}
    win.live_switch_errors = {}
    win.live_unaware = FakeSwitch()
    win.live_animals = object()
    win.live_note = ("✓ Money: 1,053,616 → 1,063,616", "ok")
    win.live_undo = [("money", 1_053_616)]
    win._fill_live()


out = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
out.mkdir(parents=True, exist_ok=True)
app = QApplication(sys.argv)
app.setStyle("Fusion")
win = MainWindow()
win.show()
for mode, dark in (("light", False), ("dark", True)):
    win.apply_theme(dark=dark)
    shots = []
    for i, (name, _) in enumerate(MainWindow.PAGES):
        if i == gui.GUIDE:  # one picture per tab of the Field Guide
            shots += [(i, f"{name}-{tab}", tab) for _, tab in MainWindow.FG_TABS]
        else:
            shots.append((i, name, None))
    for n, (i, name, tab) in enumerate(shots):
        win.resize(1060, 740)
        win.nav.setCurrentRow(i)
        if i == gui.CHEATS:
            demo_live(win)
        if tab:
            win.fg_tab = tab
            win._fill_guide()
        for _ in range(3):  # Qt needs a few rounds until all sizes are recalculated
            app.processEvents()
        page = win.pages[i]
        full = page.widget().sizeHint().height() + win.menuBar().height() + 4
        win.resize(1060, max(740, full))
        for _ in range(3):
            app.processEvents()
        path = out / f"{n + 1}_{name.replace(' ', '').replace('&', '')}_{mode}.png"
        win.grab().save(str(path))
        print(path)
        if i == gui.CHEATS:
            win._live_disconnect()
            win.refresh()
