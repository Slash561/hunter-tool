"""Replacement log: notes which animal the game spawned for which harvested animal. Only reads the save.

How it works:
  The population file keeps a queue of harvested animals (RepopulateData: sex, weight,
  score). When the game spawns the replacement, the entry leaves the queue and a new
  animal (a fur seed we have not seen before) appears in the list. Hunter Tool keeps the
  last state of every reserve in Documents\\Hunter Tool\\Replacement log\\state.json and
  compares each newly saved file with it.

Pairing, per species and sex (replacements always have the sex of the harvested animal);
when several of the same sex are replaced at once the events are marked "ambiguous":
  1. queue entries that left  <->  new animals in the list
  2. if there are fewer new animals: queue entries that were added without a matching
     animal in the old list. That is a replacement that spawned and was shot before the
     game saved again (you shoot it, the game saves). Only weight and score are known then.

Changes Hunter Tool makes itself (Great Ones & Diamonds page) give the animals new seeds.
The page calls rebase() afterwards, so they never count as replacements. As a safety net a
species with many more new animals than replacements is skipped.
"""

from __future__ import annotations

import json
import threading
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import population

MASS_CHANGE = 10   # more new animals than this beyond the replacements: not a respawn
LOG_DIR_NAME = "Replacement log"


def _entry(r: dict) -> tuple:
    return (r["Gender"], round(r["Weight"], 2), round(r["Score"], 2))


def snapshot(path: Path) -> dict:
    """The parts of a population file the log needs, JSON-ready."""
    data = population.load(path)
    species = {}
    for p in data["Populations"]:
        species[p["species"]] = {
            "animals": {str(a.seed): [a.gender, round(a.weight, 2), round(a.score, 2), a.flags]
                        for a in population.animals(p)},
            "queue": [list(_entry(r)) for r in p.get("RepopulateData", [])],
        }
    return {"reserve": data["reserve_id"], "species": species}


def _fur(species: str, gender: int, seed: int, great_one: bool) -> tuple[str | None, int]:
    name = population.fur_for_seed(species, gender, seed, great_one)
    if name is None:
        return None, 0
    rarity = next((f["rarity"] for f in population._furs(species, gender, great_one) if f["name"] == name), 0)
    return name, rarity


def compare(old: dict, new: dict, when: str) -> list[dict]:
    """Replacement events between two snapshots of the same reserve."""
    events = []
    for sp, n in new["species"].items():
        o = old["species"].get(sp)
        if o is None:
            continue
        q_old, q_new = Counter(map(tuple, o["queue"])), Counter(map(tuple, n["queue"]))
        left = list((q_old - q_new).elements())     # replacement has spawned
        added = list((q_new - q_old).elements())    # newly harvested
        if not left:
            continue
        gone = [o["animals"][s] for s in o["animals"].keys() - n["animals"].keys()]
        fresh = [(int(s), n["animals"][s]) for s in n["animals"].keys() - o["animals"].keys()]
        if len(fresh) > len(left) + MASS_CHANGE:
            continue  # e.g. a change by a cheat tool: cannot tell which animal is a replacement
        # harvests without a matching animal in the old list: spawned and shot in between
        unseen = []
        for e in added:
            hit = next((a for a in gone if a[0] == e[0] and (abs(a[2] - e[2]) < 0.011 or abs(a[1] - e[1]) < 0.011)),
                       None)
            if hit is not None:
                gone.remove(hit)
            else:
                unseen.append(e)
        fresh.sort()  # by seed: an order that has nothing to do with the weight
        per_sex = Counter(e[0] for e in left)
        for g, w, s in left:  # queue order
            ev = {"time": when, "reserve": new["reserve"], "species": sp, "gender": g,
                  "harvested": {"weight": w, "score": s}}
            if per_sex[g] > 1:
                # several replacements of the same sex at once: which belongs to which is unknown.
                # Never pair by similar weight, that would fake the very link the log is meant to test.
                ev["ambiguous"] = True
            cand = [x for x in fresh if x[1][0] == g]
            if cand:
                seed, a = cand[0]
                fresh.remove((seed, a))
                great = bool(a[3] & 1)
                fur, rarity = _fur(sp, g, seed, great)
                ev["replacement"] = {"weight": a[1], "score": a[2], "great_one": great, "fur": fur,
                                     "rarity": rarity, "seen": "list"}
            else:
                cand = [e for e in unseen if e[0] == g]
                if not cand:
                    continue
                e = cand[0]
                unseen.remove(e)
                ev["replacement"] = {"weight": e[1], "score": e[2], "great_one": None, "fur": None,
                                     "rarity": None, "seen": "harvested"}
            events.append(ev)
    return events


class Log:
    """The log on disk: state.json (last snapshot per reserve) and replacements.jsonl."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.state_file = folder / "state.json"
        self.events_file = folder / "replacements.jsonl"
        self.lock = threading.Lock()  # the window checks in a background thread
        try:
            self.state: dict = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.state = {}

    def _save_state(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, separators=(",", ":")), encoding="utf-8")
        tmp.replace(self.state_file)

    def known(self, path: Path) -> bool:
        """Has the log already seen this file as it is now?"""
        st = self.state.get(path.name.rsplit("_", 1)[1])
        return bool(st) and st.get("mtime") == path.stat().st_mtime

    def observe(self, path: Path, when: datetime | None = None) -> list[dict]:
        """Compares a population file with the last state; writes new events. Unchanged files are skipped."""
        with self.lock:
            return self._observe(path, when)

    def _observe(self, path: Path, when: datetime | None) -> list[dict]:
        if self.known(path):
            return []
        mtime = path.stat().st_mtime
        new = snapshot(path)
        key = str(new["reserve"])
        old = self.state.get(key)
        stamp = (when or datetime.fromtimestamp(mtime)).isoformat(timespec="seconds")
        events = compare(old, new, stamp) if old else []
        if events:
            self.folder.mkdir(parents=True, exist_ok=True)
            with open(self.events_file, "a", encoding="utf-8") as f:
                for ev in events:
                    f.write(json.dumps(ev) + "\n")
        new["mtime"] = mtime
        self.state[key] = new
        self._save_state()
        return events

    def rebase(self, path: Path) -> None:
        """Takes the file as it is now as the new state, without events (after a change by Hunter Tool)."""
        if not path.exists():
            return
        with self.lock:
            new = snapshot(path)
            new["mtime"] = path.stat().st_mtime
            self.state[str(new["reserve"])] = new
            self._save_state()

    def events(self) -> list[dict]:
        """All events, oldest first."""
        try:
            lines = self.events_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
        return out


def default_log() -> Log:
    from .game import data_dir
    return Log(data_dir() / LOG_DIR_NAME)


# ---------------------------------------------------------------- evaluation

def weight_position(species: str, gender: int, weight: float) -> float | None:
    """Where a weight lies in the range of the species and sex: 0 = lightest, 1 = heaviest."""
    sc = population.scoring(species, gender)
    if not sc or sc.weight_high <= sc.weight_low:
        return None
    return min(1.0, max(0.0, (weight - sc.weight_low) / (sc.weight_high - sc.weight_low)))


def is_diamond(species: str, score: float) -> bool:
    return population.medal_for(species, score) == population.DIAMOND


@dataclass
class Summary:
    count: int = 0
    heavier: int = 0          # replacement heavier than the harvested animal
    lighter: int = 0
    compared: int = 0         # unambiguous pairs with both weight positions known (no Great Ones)
    harvested_pos: float = 0  # mean weight position
    replacement_pos: float = 0
    diamonds: int = 0
    great_ones: int = 0
    rare_furs: int = 0        # rare or very rare
    fur_known: int = 0        # replacements whose fur is known (seen in the list)


def summarize(events: list[dict]) -> Summary:
    s = Summary(count=len(events))
    hp, rp = [], []
    for ev in events:
        sp, g, h, r = ev["species"], ev["gender"], ev["harvested"], ev["replacement"]
        if r["great_one"]:
            s.great_ones += 1
        elif is_diamond(sp, r["score"]):
            s.diamonds += 1
        if r["rarity"] is not None:
            s.fur_known += 1
            s.rare_furs += (r["rarity"] or 0) >= population.RARE and not r["great_one"]
        if r["great_one"] or ev.get("ambiguous"):
            continue
        a, b = weight_position(sp, g, h["weight"]), weight_position(sp, g, r["weight"])
        if a is None or b is None:
            continue
        s.compared += 1
        hp.append(a)
        rp.append(b)
        if r["weight"] > h["weight"]:
            s.heavier += 1
        elif r["weight"] < h["weight"]:
            s.lighter += 1
    if hp:
        s.harvested_pos = sum(hp) / len(hp)
        s.replacement_pos = sum(rp) / len(rp)
    return s
