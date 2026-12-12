"""Live: "Animals Ignore You" (own research, 2026-12-11/12, confirmed in the game).

Two parts, both can be switched on and off at any time:

1. Code: five small game functions calculate how strongly an animal perceives a danger
   (sight, hearing, smell, close range, alarm spreading between animals).
   Each returns a float. We replace the first 4 bytes with
   ``xorps xmm0,xmm0 ; ret``, so the function always returns 0. Found with
   hardware breakpoints on the sense values of the species (see CLAUDE.md).

2. Data (from ``animal_senses`` and the AI system, in memory, takes effect live):
   - ranges of the alarm events (e.g. gunshot) → 0
   - danger values of the weapons (shot, impact, hit on the animal) → 0
   - state thresholds of every species → unreachable, "nervous" duration → 0.
     This also calms down animals that were already scared.

The data is searched once per game start (up to a minute) and remembered with its
original values in ``stealth-cache.json``. That way the tool can restore everything
even after a crash while it was switched on.

Single player only.
"""

from __future__ import annotations

import json
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import game
from .live import CodeSwitch, LiveError
from .memory import GameProcess

RETURN_ZERO = bytes.fromhex("0F57C0C3")  # xorps xmm0,xmm0 ; ret

# (Name, search pattern, original bytes). Patterns start with the CC filler byte before
# the function, the first 4 bytes are wildcards (so it is also found while switched
# on). Addresses in the build from 2026-12-10 are listed in CLAUDE.md.
SENSES: list[tuple[str, str, bytes]] = [
    ("Sight", "CC ?? ?? ?? ?? 89 5B 20 89 54 24 10 57 41 56 41 57", bytes.fromhex("4C8BDC49")),
    ("Hearing", "CC ?? ?? ?? ?? 89 58 08 48 89 68 10 48 89 70 18 57 41 56 41 57 48 81 EC D0 00 00 00 "
              "0F 29 70 D8 4C 8B F1 44 0F", bytes.fromhex("488BC448")),
    ("Smell", "CC ?? ?? ?? ?? 89 58 20 41 56 48 81 EC B0 00 00 00", bytes.fromhex("488BC448")),
    ("Close range", "CC ?? ?? ?? ?? 08 48 89 6C 24 10 48 89 74 24 18 57 48 83 EC 40 48 8B E9 44",
     bytes.fromhex("48895C24")),
    ("Alarm spreading",
     "CC ?? ?? ?? ?? 0F B6 CA 49 BB B3 01 00 00 00 01 00 00 48 B8 25 23 22 84 E4 9C F2 CB 4C 33 C8 "
     "8B C2 4D 0F AF CB C1 E8 08 44 0F B6 C0 8B C2 4D 33 C8 C1 E8 10 4D 8B 42 20 4D 0F AF CB 0F B6 C8 "
     "4C 33 C9 8B C2 49 8B 4A 48 4D 0F AF CB 48 C1 E8 18 4C 33 C8 4D 0F AF CB 49 23 C9 4D 8B 4A 30 "
     "48 03 C9 49 8B 44 C9 08 49 3B C0 74 ?? 49 8B 0C C9 3B 50 10 74 ?? 48 3B C1 74 ?? 48 8B 40 08 "
     "3B 50 10 75 ?? 48 85 C0 49 0F 44 C0 49 3B C0 74 ?? F3 0F 10 88 68 02 00",
     bytes.fromhex("4C8BD144")),
]

# --- Data -----------------------------------------------------------------
# Alarm events (aisystem EventRanges): 14 ranges in meters
EVENT_RANGES = [30, 20, 60, 300, 20, 10, 3, 5, 200, 999, 999, 64, 64, 500]
# Weapons (animal_senses weapon_data): 7 values from the entry; 50, 25 at +0xC, 250 at +0x18.
# Fields 2, 5, 6 are switched off (fire score, impact score, projectile_hit_animal).
WEAPON_KEY = struct.pack("<2f", 50.0, 25.0)
WEAPON_FIELDS = (2, 5, 6)
# Species (animal_senses species_data): 14 values from the enter thresholds:
# 4 enter, 4 leave thresholds, nervous min/max, defense (4 durations).
SPECIES_KEY = struct.pack("<4f", 0.2, 0.5, 1.3, 1.7)
SPECIES_STRIDE = 0x280
SPECIES_ON = [1000.0] * 4 + [999.0] * 4 + [0.0] * 6

STEP = 16 * 1024 * 1024


def _species_ok(v: tuple[float, ...]) -> bool:
    """Do 14 values look like a species entry (thresholds + durations)?"""
    enter, leave, durations = v[0:4], v[4:8], v[8:14]
    return (all(0 < x < 50 for x in enter + leave) and list(enter) == sorted(enter)
            and all(leave[i] < enter[i] for i in range(4)) and all(0 <= d < 10000 for d in durations))


def find_tables(p: GameProcess) -> dict[str, dict[int, list[float]]]:
    """Searches all tables in memory; returns address → original values."""
    ev_key = struct.pack("<14f", *EVENT_RANGES)
    tasks = [(r.base + o, min(STEP + 64, r.size - o)) for r in p.regions(True) for o in range(0, r.size, STEP)]

    def scan(task):
        base, size = task
        try:
            data = p.read(base, size)
        except OSError:
            return [], [], []
        found = []
        for key in (ev_key, WEAPON_KEY, SPECIES_KEY):
            hits, i = [], data.find(key)
            while i != -1:
                if i % 4 == 0:
                    hits.append(base + i)
                i = data.find(key, i + 1)
            found.append(hits)
        return found

    ev, wp, sp = set(), set(), set()
    with ThreadPoolExecutor(8) as ex:
        for e, w, s in ex.map(scan, tasks):
            ev.update(e); wp.update(w); sp.update(s)

    tables: dict[str, dict[int, list[float]]] = {"events": {}, "weapons": {}, "species": {}}
    for a in ev:
        tables["events"][a] = list(EVENT_RANGES)
    for a in wp:
        try:
            v = struct.unpack("<7f", p.read(a - 0xC, 28))
        except OSError:
            continue
        if v[6] == 250.0:
            tables["weapons"][a - 0xC] = list(v)
    # Species entries lie in blocks one after another; walk on from the hit in both
    # directions, so species with their own thresholds are found too.
    for hit in sp:
        for step in (SPECIES_STRIDE, -SPECIES_STRIDE):
            a = hit
            while a not in tables["species"] or a == hit:
                try:
                    v = struct.unpack("<14f", p.read(a, 56))
                except OSError:
                    break
                if not _species_ok(v):
                    break
                tables["species"][a] = list(v)
                a += step
    return tables


def _close(a: list[float], b: list[float]) -> bool:
    return len(a) == len(b) and all(abs(x - y) <= 1e-4 * max(1.0, abs(y)) for x, y in zip(a, b))


def on_values(kind: str, original: list[float]) -> list[float]:
    """Values while switched on."""
    if kind == "events":
        return [0.0] * len(original)
    if kind == "weapons":
        return [0.0 if i in WEAPON_FIELDS else x for i, x in enumerate(original)]
    return list(SPECIES_ON)


class Unaware:
    """Switch "Animals Ignore You". Code locations right away, data after prepare()."""

    def __init__(self, p: GameProcess, cache: Path | None = None):
        self.p = p
        self.cache = cache or (game.data_dir() / "stealth-cache.json")
        self.code: list[CodeSwitch] = []
        for name, pattern, original in SENSES:
            try:
                self.code.append(CodeSwitch(p, pattern, 1, original, RETURN_ZERO))
            except LiveError as e:
                raise LiveError(f"{name}: {e}") from None
        self.tables: dict[str, dict[int, list[float]]] | None = None

    @property
    def ready(self) -> bool:
        return self.tables is not None

    def prepare(self) -> None:
        """Searches the data tables (takes up to a minute) or loads them from the cache."""
        tables = self._load_cache()
        if tables is None:
            tables = find_tables(self.p)
            if not tables["species"] or not tables["weapons"] or not tables["events"]:
                n = {k: len(v) for k, v in tables.items()}
                raise LiveError(f"Tables not fully found ({n}). Are you already in a reserve?")
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            self.cache.write_text(json.dumps({
                "pid": self.p.pid,
                "tables": {k: {hex(a): v for a, v in t.items()} for k, t in tables.items()},
            }))
        self.tables = tables

    def _load_cache(self):
        try:
            c = json.loads(self.cache.read_text())
        except (OSError, ValueError):
            return None
        if c.get("pid") != self.p.pid:
            return None
        tables = {k: {int(a, 16): v for a, v in t.items()} for k, t in c["tables"].items()}
        # Check before use: every address must hold the original or the ON value,
        # otherwise search again rather than overwrite someone else's memory.
        for kind, table in tables.items():
            for addr, original in table.items():
                try:
                    cur = list(struct.unpack(f"<{len(original)}f", self.p.read(addr, 4 * len(original))))
                except OSError:
                    return None
                if not (_close(cur, original) or _close(cur, on_values(kind, original))):
                    return None
        return tables

    @property
    def enabled(self) -> bool:
        return all(sw.enabled for sw in self.code)

    def set(self, on: bool) -> None:
        if self.tables is not None:
            for kind, table in self.tables.items():
                for addr, original in table.items():
                    values = on_values(kind, original) if on else original
                    self.p.write(addr, struct.pack(f"<{len(values)}f", *values))
        for sw in self.code:
            sw.set(on)
