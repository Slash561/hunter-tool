"""Counts the animals on a reserve from the save (Population page). Only reads.

The game writes the population file when you shoot, when you harvest and when you go to
the main menu (not when you sleep), so the counts are as fresh as the last of these moments.
Besides the animals the file holds:
  RepopulateData       harvested animals that still wait for their replacement
  HuntingPressureMap   256 x 256 cells (32 m each on the 8192 m map), pressure 0…255
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import guide, population


@dataclass
class SpeciesCount:
    species: str
    males: int = 0
    females: int = 0
    great_ones: int = 0
    diamonds: int = 0    # without Great Ones
    rare: int = 0        # rare fur (without Great Ones)
    very_rare: int = 0   # very rare fur (without Great Ones)
    waiting: int = 0     # harvested, replacement not there yet
    best: float = 0.0    # best trophy rating

    @property
    def name(self) -> str:
        return population.display_name(self.species)

    @property
    def total(self) -> int:
        return self.males + self.females


@dataclass
class ReserveCensus:
    reserve: int
    saved: datetime
    species: list[SpeciesCount] = field(default_factory=list)
    pressure_cells: int = 0   # cells with any hunting pressure
    dead_cells: int = 0       # cells at or above the dead zone value

    @property
    def name(self) -> str:
        return population.RESERVES.get(self.reserve, f"Reserve {self.reserve}")

    def sum(self, attr: str) -> int:
        return sum(getattr(s, attr) for s in self.species)

    @staticmethod
    def km2(cells: int) -> float:
        side = guide.MAP_SIZE_M / guide.PRESSURE_GRID
        return cells * side * side / 1_000_000


def _fur_rarity(species: str, gender: int, seed: int, great_one: bool) -> int:
    name = population.fur_for_seed(species, gender, seed, great_one)
    if name is None:
        return 0
    for f in population._furs(species, gender, great_one):
        if f["name"] == name:
            return f["rarity"]
    return 0


def census(path: Path) -> ReserveCensus:
    """Counts per species, plus waiting animals and hunting pressure."""
    data = population.load(path)
    medals = {}
    out = ReserveCensus(data["reserve_id"], datetime.fromtimestamp(path.stat().st_mtime))
    for p in data["Populations"]:
        sp = p["species"]
        c = SpeciesCount(sp, waiting=len(p.get("RepopulateData", [])))
        if sp not in medals:
            m = population.medals(sp)
            medals[sp] = m[population.DIAMOND] if m else None
        diamond = medals[sp]
        for a in population.animals(p):
            if a.gender == population.MALE:
                c.males += 1
            else:
                c.females += 1
            c.best = max(c.best, a.score)
            if a.flags & 1:  # Great Ones count only as Great Ones (their rating and fur are their own)
                c.great_ones += 1
                continue
            if diamond is not None and a.score >= diamond - 1e-6:
                c.diamonds += 1
            rarity = _fur_rarity(sp, a.gender, a.seed, False)
            c.rare += rarity == population.RARE
            c.very_rare += rarity == population.VERY_RARE
        if c.total or c.waiting:
            out.species.append(c)
    out.species.sort(key=lambda s: s.name)
    pressure = data.get("HuntingPressureMap") or []
    dead = guide.hunting_pressure()["dead_zone"]
    out.pressure_cells = sum(1 for v in pressure if v)
    out.dead_cells = sum(1 for v in pressure if v >= dead)
    return out


def current_reserve(files: dict[int, Path]) -> int | None:
    """The reserve whose population file the game wrote last (most likely the one you are on)."""
    if not files:
        return None
    return max(files, key=lambda r: files[r].stat().st_mtime)
