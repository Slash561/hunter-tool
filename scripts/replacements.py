"""Replacement log from the command line (research tool).

  python scripts\\replacements.py backfill   read the save backups in Documents\\Hunter Tool\\Backups
                                             in time order into the log (only if the log is empty)
  python scripts\\replacements.py show       list the logged replacements and the summary
"""

import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from hunter_tool import population as popmod  # noqa: E402
from hunter_tool import respawns  # noqa: E402
from hunter_tool.game import data_dir, find_saves  # noqa: E402

G = {1: "m", 2: "f"}


def backfill() -> None:
    log = respawns.default_log()
    if log.events() or log.state:
        sys.exit(f"The log is not empty ({log.folder}). Nothing done.")
    snaps = []
    for d in (data_dir() / "Backups").iterdir():
        m = re.search(r"(\d{4}-\d\d-\d\d)[ _](\d\d)-(\d\d)-(\d\d)", d.name)
        files = list(d.rglob("animal_population_*")) if m and d.is_dir() else []
        if files:
            when = datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}:{m.group(3)}:{m.group(4)}")
            snaps.append((when, files[0].parent))
    snaps.sort()
    save = find_saves()[0].path
    steps = [(w, popmod.population_files(f)) for w, f in snaps] + [(None, popmod.population_files(save))]
    n = 0
    for when, files in steps:
        for path in files.values():
            try:
                n += len(log.observe(path, when))
            except Exception as e:  # damaged backup
                print(f"skipped {path}: {e}")
    print(f"{len(snaps)} backups read, {n} replacements logged in {log.folder}")


def show() -> None:
    events = respawns.default_log().events()
    for ev in events:
        h, r = ev["harvested"], ev["replacement"]
        sp, g = ev["species"], ev["gender"]
        hp, rp = respawns.weight_position(sp, g, h["weight"]), respawns.weight_position(sp, g, r["weight"])
        pos = lambda p: f"{p:4.0%}" if p is not None else "   ?"  # noqa: E731
        print(f"{ev['time']}  {popmod.RESERVES.get(ev['reserve'], ev['reserve']):18} {sp:20} {G[g]}  "
              f"harvested {h['weight']:8.2f} kg {pos(hp)}  ->  replacement {r['weight']:8.2f} kg {pos(rp)}"
              f"  {r['seen']}{'  ambiguous' if ev.get('ambiguous') else ''}"
              f"{'  GREAT ONE' if r['great_one'] else ''}{'  diamond' if respawns.is_diamond(sp, r['score']) else ''}")
    s = respawns.summarize(events)
    print(f"\n{s.count} replacements; compared {s.compared}: heavier {s.heavier}, lighter {s.lighter}; "
          f"mean position harvested {s.harvested_pos:.0%} -> replacement {s.replacement_pos:.0%}; "
          f"diamonds {s.diamonds}, Great Ones {s.great_ones}, rare furs {s.rare_furs} of {s.fur_known}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
    {"backfill": backfill, "show": show}.get(cmd, lambda: sys.exit(__doc__))()
