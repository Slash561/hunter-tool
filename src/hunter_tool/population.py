"""Reads and changes the animal populations in the save (animal_population_<reserve>).

Structure (decoded ourselves on 2026-12-11):
  File = "SAVE" header + "COMP" header + zlib( 5 bytes + ADF ), see adf.SaveFile
  ADF instance "0" (AnimalPopulationReserveData):
    Populations[]      one per species
      NameHashId       name of the node in reserve_<id>.bin -> species (data/animal_data.json)
      Groups[]         SpawnAreadId, Animals[]
        Animals[]      Gender (1=m, 2=f), Weight, Score, FeatureModifiers.Flags,
                       IsScripted, VisualVariationSeed (fur), Id, MapPosition
      RepopulateData[] Gender, Weight, Score: hunted animals that will still be replaced

Confirmed in the game (2026-12-11, black bear, Silver Ridge Peaks):
  - The game takes the trophy rating from Score (slightly less when harvesting).
  - The game resets weights outside the species' range when loading.
  - A top animal (weight at the top of the range, points by formula) shows the highest
    difficulty level of the species and becomes a diamond if the species allows it.
  - Flags = 1 on its own removes the animal from the world.

Great One (after the "Animal Population Changer", github.com/RyMaxim/apc, MIT):
  - FeatureModifiers.Flags = 1 is the Great One marker.
  - The fur seed (VisualVariationSeed) must then point to a Great One fur.
    That is probably why the animal disappeared on the first try.
  - Males only; weight and points from Male_GreatOne_Scoring.
Fur from the seed: formula by xpltive/0xsthsth1337 (via apc), here in 32 bits like
in the game. Furs in the order of the game file (like apc). Cross-check: bighorn sheep
3517847031 = black, as in the game. Rarity (2 rare, 3 very rare) from the
game data, matches espis.de (red deer, moose checked).
"""

from __future__ import annotations

import datetime
import json
import random
import shutil
import struct
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .adf import SaveFile, plain

DATA_FILE = Path(__file__).resolve().parent / "data" / "animal_data.json"
MALE, FEMALE = 1, 2

RESERVES = {
    0: "Hirschfelden", 1: "Layton Lake District", 2: "Medved-Taiga", 3: "Vurhonga Savanna",
    4: "Parque Fernando", 5: "Spring Creek Manor", 6: "Yukon Valley", 7: "Saseka Safari Lodge",
    8: "Cuatro Colinas", 9: "Silver Ridge Peaks", 10: "Te Awaroa", 11: "Rancho del Arroyo",
    12: "Mississippi Acres", 13: "Revontuli Coast", 14: "New England Mountains",
    15: "Layton Lakes Trophy Cabin", 16: "Emerald Coast", 17: "Sundarpatan",
    18: "Salzwiesen Park", 19: "Askiy Ridge", 20: "Tórr nan Sìthean", 21: "Intisuyu Peru",
    22: "Goodnight Ranch",
}

# Names as in the game, where the internal name cannot simply be made readable.
NAMES = {
    "eu_bison": "European Bison", "eu_hare": "European Hare", "eu_rabbit": "European Rabbit",
    "prong_horn": "Pronghorn", "rockymountain_elk": "Rocky Mountain Elk", "manitoban_elk": "Manitoba Elk",
    "green_wing_teal": "Green-winged Teal", "sidestriped_jackal": "Side-striped Jackal",
    "pere_davids_deer": "Père David's Deer", "scimitar_horned_oryx": "Scimitar-horned Oryx",
    "tahr": "Himalayan Tahr", "vicuna": "Vicuña", "blue_wildebeest": "Blue Wildebeest",
    "eastern_cottontail_rabbit": "Eastern Cottontail Rabbit", "northern_bobwhite_quail": "Northern Bobwhite Quail",
    "eurasian_pine_marten": "Pine Marten", "magpie_goose": "Magpie Goose", "javan_rusa": "Javan Rusa",
    "goldeneye": "Common Goldeneye", "pheasant": "Ring-necked Pheasant", "reindeer": "Reindeer",
}


def display_name(species: str) -> str:
    return NAMES.get(species) or species.replace("_", " ").title().replace("'S", "'s")


# ---------------------------------------------------------------- Game data

@lru_cache(maxsize=1)
def _data() -> dict:
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


def species_names(reserve_id: int) -> dict[int, str]:
    """NameHashId -> internal species name for a reserve."""
    table = _data()["reserves"].get(str(reserve_id), {})
    return {int(k): v for k, v in table.items()}


@dataclass
class Scoring:
    """Scoring range of a species (global_animal_types.blo, ScoringSettings).

    The game computes points roughly linearly from the weight (checked on real animals:
    bears ±1 %, antlered animals up to ±10 %).
    """
    weight_low: float
    weight_high: float
    score_low: float
    score_high: float
    variance: float

    def score_for(self, weight: float) -> float:
        span = self.weight_high - self.weight_low
        frac = (weight - self.weight_low) / span if span else 1.0
        return self.score_low + frac * (self.score_high - self.score_low)

    @property
    def has_trophy(self) -> bool:
        return self.score_high > 0


def scoring(species: str, gender: int, great_one: bool = False) -> Scoring | None:
    name = ("Male" if gender == MALE else "Female") + ("_GreatOne" if great_one else "") + "_Scoring"
    values = _data()["species"].get(species, {}).get("scoring", {}).get(name)
    return Scoring(*values) if values else None


def top_trophy(sc: Scoring, rng: random.Random | None = None, floor: float | None = None) -> tuple[float, float]:
    """Weight and points of a top animal, as the game itself could roll it:
    weight in the top 3 % of the range, points by formula with natural
    spread, never above the maximum of the species. `floor`: points at least this high
    (diamond threshold; the spread alone could land just below it, e.g. gray wolf 38.9)."""
    rng = rng or random
    w = sc.weight_high - rng.uniform(0, 0.03) * (sc.weight_high - sc.weight_low)
    s = sc.score_for(w) * (1 + rng.uniform(-sc.variance, sc.variance))
    if floor is not None and floor <= sc.score_high:
        s = max(s, floor + rng.uniform(0, 0.25) * (sc.score_high - floor))
    return w, min(s, sc.score_high)


# ---------------------------------------------------------------- Medals
# From which score the game awards bronze, silver, gold, diamond. Not in the
# extracted files; values from apc (github.com/RyMaxim/apc, MIT), see make_animal_data.py.
# Example gray wolf: diamond from 39, females reach at most 35 points = silver.
MEDALS = ("Bronze", "Silver", "Gold", "Diamond")
BRONZE, SILVER, GOLD, DIAMOND = range(4)


def medals(species: str) -> list[float] | None:
    """Lower score limits for bronze, silver, gold, diamond (or None if unknown)."""
    return _data()["species"].get(species, {}).get("medals")


def medal_for(species: str, score: float) -> int | None:
    """Medal for a score (BRONZE … DIAMOND), -1 = none, None = unknown."""
    m = medals(species)
    if not m:
        return None
    return max((i for i, low in enumerate(m) if score >= low - 1e-6), default=-1)


def best_medal(species: str, gender: int) -> int | None:
    """Best medal a (normal) animal of this sex can reach."""
    sc = scoring(species, gender)
    if not sc or not sc.has_trophy:
        return -1
    return medal_for(species, sc.score_high)


def medal_floor(species: str, gender: int) -> float | None:
    """Lowest score of the best medal this sex can reach (diamond, or gold/silver where
    that is the best), so every top animal really gets the medal the page promises.
    Without it, the spread of the points put e.g. half the Canada goose females one medal lower."""
    m, best = medals(species), best_medal(species, gender)
    return m[best] if m and best is not None and best >= 0 else None


def can_be_diamond(species: str, gender: int) -> bool:
    """Can an animal of this sex become a diamond? Without medal data: yes, as before."""
    best = best_medal(species, gender)
    return best is None or best == DIAMOND


# ---------------------------------------------------------------- Great One and fur

def has_great_one(species: str) -> bool:
    """Is there a Great One of this species? (males only)"""
    return scoring(species, MALE, great_one=True) is not None and bool(_furs(species, MALE, True))


RARE, VERY_RARE = 2, 3  # rarity in the game data (0 common); matches espis.de


def _furs(species: str, gender: int, great_one: bool = False) -> list[dict]:
    """Furs the game rolls from for this animal, in the order of the game file
    (sex 0 = both). The order matters: the game adds up the weights in this
    order until the random value is reached."""
    return [f for f in _data()["species"].get(species, {}).get("furs", [])
            if f["gender"] in (0, gender) and bool(f["great_one"]) == great_one and f["weight"]]


def seed_probability(seed: int) -> float:
    """Random value 0…1 the game makes from the fur seed (NaN or similar for invalid ones)."""
    # Compute in 32 bits like the game (apc computes without overflow, then every second value is invalid).
    x = (0x343FD * seed + 0x269EC3) & 0xFFFFFFFF
    bits = 0x3F800000 | ((x >> 16) << 8) & 0x007FFFFF
    return struct.unpack("<f", struct.pack("<I", bits))[0] - 1.0


def fur_for_seed(species: str, gender: int, seed: int, great_one: bool = False) -> str | None:
    """Internal name of the fur an animal with this seed gets."""
    p = seed_probability(seed)
    furs = _furs(species, gender, great_one)
    if not (0.0 <= p < 1.0) or not furs:
        return None
    total = sum(f["weight"] for f in furs)
    acc = 0.0
    for f in furs:
        acc += f["weight"] / total
        if acc >= p:
            return f["name"]
    return furs[-1]["name"]


_A, _C = 0x343FD, 0x269EC3
_A_INV = pow(_A, -1, 1 << 32)


def _seed_for_step(m: int, rng) -> int:
    """A seed whose random value is exactly m/32768 (the formula computed backwards:
    only bits 16–30 of x count, the rest can be chosen freely)."""
    x = (rng.getrandbits(1) << 31) | (m << 16) | rng.getrandbits(16)
    return ((x - _C) * _A_INV) & 0xFFFFFFFF


def seed_for_fur(species: str, gender: int, name: str, rng: random.Random | None = None,
                 great_one: bool = False) -> int | None:
    """A seed that gives exactly this fur (None if the fur is too rare
    to get any random value at all)."""
    rng = rng or random
    furs = _furs(species, gender, great_one)
    total = sum(f["weight"] for f in furs)
    acc = 0.0
    for f in furs:
        lo, acc = acc, acc + f["weight"] / total
        if f["name"] != name:
            continue
        steps = [m for m in range(int(lo * 32768), min(int(acc * 32768) + 2, 32768))
                 if lo < m / 32768 <= acc or (m == 0 and lo == 0)]
        rng.shuffle(steps)
        for m in steps:
            seed = _seed_for_step(m, rng)
            if fur_for_seed(species, gender, seed, great_one) == name:
                return seed
    return None


def rare_furs(species: str, gender: int) -> list[str]:
    """Rare and very rare furs an animal of this sex can have."""
    names = []
    for f in _furs(species, gender):
        if f["rarity"] in (RARE, VERY_RARE) and f["name"] not in names:
            names.append(f["name"])
    return names


# Furs whose internal name cannot simply be made readable (otherwise: "dark_brown" -> "Dark brown")
FURS = {
    "abundantmarkings": "Abundant markings", "blackgold": "Black gold", "blondfaced": "Blond-faced",
    "duskygradient": "Dusky gradient", "eggwhite": "Egg white", "gingersplit": "Ginger split",
    "glassesmarkings": "Glasses markings", "honeytones": "Honey tones", "lightbuff": "Light buff",
    "lightgreyleucistic": "Light grey leucistic", "melanisticcharcoal": "Melanistic charcoal",
    "messymarkings": "Messy markings", "minimalisticmarkings": "Minimal markings", "nomarkings": "No markings",
    "nz_moose_mocha": "Mocha", "purplegrey": "Purple grey", "xmarkings": "X markings",
    "black_white": "Black and white", "pseudo_melanistic": "Pseudo-melanistic",
    "pseudo_melanistic_white": "Pseudo-melanistic white", "brindle_piebald": "Brindle piebald",
    "white_stripeless": "White, no stripes",
}
RARITY = {0: "Common", 1: "Uncommon", 2: "Rare", 3: "Very rare"}


def fur_label(name: str) -> str:
    """Readable name of a fur (otherwise the internal name, made readable)."""
    key = name.replace("animal_visual_variation_", "")
    return FURS.get(key) or key.replace("_", " ").capitalize()


@dataclass
class FurOption:
    name: str           # internal name
    rarity: int         # 0 common … 3 very rare
    genders: set        # {MALE, FEMALE}, for whom the game can roll it

    @property
    def label(self) -> str:
        return fur_label(self.name)


def fur_options(species: str) -> list[FurOption]:
    """All furs the game can roll for this species (without Great One and mission furs),
    rarest first."""
    opts: dict[str, FurOption] = {}
    for g in (MALE, FEMALE):
        for f in _furs(species, g):
            o = opts.setdefault(f["name"], FurOption(f["name"], f["rarity"], set()))
            o.genders.add(g)
            o.rarity = max(o.rarity, f["rarity"])
    return sorted(opts.values(), key=lambda o: (-o.rarity, o.label))


def seed_from(species: str, gender: int, names: list[str], rng: random.Random | None = None) -> int | None:
    """Seed for a randomly chosen fur from `names` (only those this sex
    can have). None if none of them fits."""
    rng = rng or random
    possible = {f["name"] for f in _furs(species, gender)}
    names = [n for n in dict.fromkeys(names) if n in possible]
    rng.shuffle(names)
    for name in names:
        seed = seed_for_fur(species, gender, name, rng)
        if seed is not None:
            return seed
    return None


def rare_seed(species: str, gender: int, rng: random.Random | None = None) -> int | None:
    """Seed for a random rare or very rare fur (equally likely)."""
    return seed_from(species, gender, rare_furs(species, gender), rng)


def great_one_seed(species: str, rng: random.Random | None = None) -> int:
    """A fur seed that is sure to give a Great One fur."""
    rng = rng or random
    single = len(_furs(species, MALE, True)) == 1
    for _ in range(1_000_000):
        seed = rng.getrandbits(32)
        p = seed_probability(seed)
        # With only one Great One fur (whitetail deer) take a very small value:
        # it also fits if the game counts the normal furs there as well (as apc assumes).
        if 0.0 <= p < (0.0005 if single else 1.0) and fur_for_seed(species, MALE, seed, True):
            return seed
    raise PopulationError("No matching fur seed found.")


def great_one_trophy(sc: Scoring, rng: random.Random | None = None) -> tuple[float, float]:
    """Weight and points of a Great One: anywhere in the Great One range of the species,
    points by formula with ±1 % spread of the range (like apc). With the full spread
    `variance` every second animal landed exactly on the minimum score."""
    rng = rng or random
    w = rng.uniform(sc.weight_low, sc.weight_high)
    s = sc.score_for(w) + rng.uniform(-0.01, 0.01) * (sc.score_high - sc.score_low)
    return w, max(sc.score_low, min(s, sc.score_high))


# ---------------------------------------------------------------- Reading

@dataclass
class Animal:
    species: str
    group: int
    index: int
    gender: int
    weight: float
    score: float
    flags: int
    scripted: int
    seed: int
    id: int
    pos: tuple


def population_files(save_dir: Path) -> dict[int, Path]:
    return {int(f.name.rsplit("_", 1)[1]): f for f in save_dir.glob("animal_population_*")}


def load(path: Path) -> dict:
    """Reads a population file; the result as plain Python values."""
    data = plain(SaveFile.load(path.read_bytes()).adf.instances["0"])
    reserve_id = int(path.name.rsplit("_", 1)[1])
    names = species_names(reserve_id)
    for p in data["Populations"]:
        p["species"] = names.get(p["NameHashId"], f"{p['NameHashId']:#x}")
    data["reserve_id"] = reserve_id
    return data


def animals(pop: dict) -> list[Animal]:
    out = []
    for gi, g in enumerate(pop["Groups"]):
        for ai, a in enumerate(g["Animals"]):
            out.append(Animal(pop["species"], gi, ai, a["Gender"], a["Weight"], a["Score"],
                              a["FeatureModifiers"]["Flags"], a["IsScripted"],
                              a["VisualVariationSeed"], a["Id"],
                              (a["MapPosition"]["X"], a["MapPosition"]["Y"])))
    return out


@dataclass
class SpeciesInfo:
    species: str
    males: int
    females: int
    best_male: float     # best score of the males
    best_female: float

    @property
    def name(self) -> str:
        return display_name(self.species)


def reserve_overview(path: Path) -> list[SpeciesInfo]:
    """Species of a reserve with count and best rating, sorted by name."""
    out = []
    for p in load(path)["Populations"]:
        an = animals(p)
        if not an:
            continue
        m = [a.score for a in an if a.gender == MALE]
        f = [a.score for a in an if a.gender == FEMALE]
        out.append(SpeciesInfo(p["species"], len(m), len(f), max(m, default=0), max(f, default=0)))
    return sorted(out, key=lambda s: s.name)


# ---------------------------------------------------------------- Changing

def backup_saves(save_dir: Path, backup_root: Path) -> Path:
    """Copies the whole save folder to <backup_root>\\Save-<time>."""
    base = backup_root / f"Save-{datetime.datetime.now():%Y-%m-%d_%H-%M-%S}"
    target, n = base, 1
    while target.exists():  # two backups in the same second (e.g. change and undo right away)
        n += 1
        target = base.with_name(f"{base.name}_{n}")
    shutil.copytree(save_dir, target)
    return target


@dataclass
class Change:
    """A change with everything needed to undo it."""
    reserve: int
    species: str
    gender: int          # sex of the diamonds (0 = both, see dia_by_gender)
    backup: str
    animals: list        # [{seed, weight, score, flags, new_weight?, new_score?, new_seed?}]
    time: str = ""
    great_one: bool = False
    rare: bool = False   # furs changed for all animals of the species
    furs: list = field(default_factory=list)  # the selected furs (internal names)

    @property
    def top_count(self) -> int:
        """Number of top animals or Great Ones (without pure fur changes)."""
        return sum("new_score" in r for r in self.animals)

    @property
    def go_count(self) -> int:
        """Number of Great Ones (older logs: all with a new score if great_one)."""
        marked = sum(bool(r.get("great_one")) for r in self.animals)
        if marked or not self.great_one:
            return marked
        return self.top_count  # older logs: a change was either Great Ones or top animals

    @property
    def dia_count(self) -> int:
        """Number of top animals (diamond class)."""
        return self.top_count - self.go_count

    def dia_by_gender(self) -> dict[int, int]:
        """Top animals per sex. Older logs only know one sex (`gender`)."""
        out: dict[int, int] = {}
        go_old = self.great_one and not any(r.get("great_one") for r in self.animals)
        for r in self.animals:
            if "new_score" in r and not r.get("great_one") and not go_old:
                g = r.get("gender", self.gender)
                out[g] = out.get(g, 0) + 1
        return out

    def save(self, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        stem = f"{CHANGE_PREFIX}{self.time.replace(':', '-').replace(' ', '_')}"
        path, n = folder / f"{stem}.json", 1
        while path.exists() or path.with_name(path.stem + UNDONE).exists():  # same second
            n += 1
            path = folder / f"{stem}_{n}.json"
        path.write_text(json.dumps(self.__dict__, ensure_ascii=False, indent=1), encoding="utf-8")
        return path

    def write(self, path: Path) -> None:
        """Overwrites an existing log (after undoing an older change)."""
        path.write_text(json.dumps(self.__dict__, ensure_ascii=False, indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "Change":
        return cls(**json.loads(path.read_text(encoding="utf-8")))


UNDONE = ".undone.json"  # suffix for undone changes (the file is kept)
CHANGE_PREFIX = "Change-"
HISTORY_DIR = "Population changes"  # folder of the logs in the backup folder
# names until v0.13 (German interface); migrate_history() renames them once
OLD_HISTORY_DIR, OLD_PREFIX, OLD_UNDONE = "Trophäen", "Trophäen-", ".rueckgaengig.json"


def migrate_history(backup_root: Path) -> Path:
    """Returns the log folder. Logs with the old German names are
    renamed once (content stays the same, nothing is deleted)."""
    new, old = backup_root / HISTORY_DIR, backup_root / OLD_HISTORY_DIR
    if old.is_dir() and not new.exists():
        try:
            old.rename(new)
        except OSError:
            return old
    if new.is_dir():
        for f in new.glob(f"{OLD_PREFIX}*.json"):
            name = CHANGE_PREFIX + f.name[len(OLD_PREFIX):]
            if name.endswith(OLD_UNDONE):
                name = name[: -len(OLD_UNDONE)] + UNDONE
            target = new / name
            if not target.exists():
                try:
                    f.rename(target)
                except OSError:
                    pass
    return new


def history(folder: Path) -> list[tuple[Path, Change]]:
    """All changes that have not been undone yet, newest first."""
    out = []
    for f in folder.glob(f"{CHANGE_PREFIX}*.json") if folder.exists() else []:
        if f.name.endswith(UNDONE):
            continue
        try:
            out.append((f, Change.load(f)))
        except (OSError, ValueError, TypeError):
            continue  # damaged log: don't show it
    return sorted(out, key=lambda x: (x[1].time, x[0].name), reverse=True)


def mark_undone(path: Path) -> Path:
    """Renames the log instead of deleting it."""
    target = path.with_name(path.stem + UNDONE)
    path.rename(target)
    return target


class PopulationError(Exception):
    pass


def _open_species(save_dir: Path, reserve: int, species: str):
    path = population_files(save_dir).get(reserve)
    if path is None:
        raise PopulationError("There is no population file for this reserve yet. "
                              "Visit the reserve once in the game, then the game creates it.")
    sf = SaveFile.load(path.read_bytes())
    names = species_names(reserve)
    for p in sf.adf.instances["0"]["Populations"]:
        if names.get(p["NameHashId"].value) == species:
            return path, sf, p
    raise PopulationError(f"There are no {display_name(species)} in this reserve.")


def make_top_animals(save_dir: Path, backup_root: Path, reserve: int, species: str, gender: int,
                     count: int, rng: random.Random | None = None, great_one: bool = False,
                     rare: bool = False, furs: list[str] | None = None, go_count: int = 0,
                     dia: dict[int, int] | None = None) -> Change:
    """One change to a species, in one pass:
    - `go_count` males become Great Ones (only species with a Great One),
    - `count` animals of sex `gender` become top animals (diamond class), from the
      remaining animals; with `dia` ({MALE: n, FEMALE: m}) both sexes at once
      (then `gender` and `count` don't count),
    - with `furs` all animals of the species (both sexes, except Great Ones) get one
      of these furs at random, as long as it fits their sex (`rare=True`: all rare ones).
    `great_one=True` (older calls) means: `count` Great Ones instead of top animals.
    The game must be closed."""
    rng = rng or random.Random()
    if great_one:
        go_count, count, gender = count, 0, MALE
    if dia is None:
        dia = {gender: count} if count else {}
    dia = {g: n for g, n in dia.items() if n}
    count = sum(dia.values())
    if dia:
        gender = next(iter(dia)) if len(dia) == 1 else 0
    furs = list(furs or [])
    if rare:
        furs += [n for g in (MALE, FEMALE) for n in rare_furs(species, g) if n not in furs]
    if not count and not go_count and not furs:
        raise PopulationError("Nothing selected: choose diamonds, Great Ones or at least one fur.")
    if furs and not any(f["name"] in furs for g in (MALE, FEMALE) for f in _furs(species, g)):
        raise PopulationError(f"{display_name(species)} can't have these furs.")
    if go_count and not has_great_one(species):
        raise PopulationError(f"There is no Great One for {display_name(species)}.")
    if great_one and gender != MALE:
        raise PopulationError("Great Ones are always male.")
    sc_by = {g: scoring(species, g) for g in dia}
    sc_go = scoring(species, MALE, great_one=True) if go_count else None
    if any(sc is None for sc in sc_by.values()):
        raise PopulationError("Hunter Tool has no trophy scoring for this species.")
    path, sf, pop = _open_species(save_dir, reserve, species)
    free = lambda g: [a for grp in pop["Groups"] for a in grp["Animals"]
                      if a["Gender"].value == g and a["FeatureModifiers"]["Flags"].value == 0]
    if any(not free(g) for g in dia) or (go_count and not free(MALE)):
        raise PopulationError("There are no animals of this sex here.")
    go_chosen = rng.sample(free(MALE), min(go_count, len(free(MALE)))) if go_count else []
    go_ids = {id(a) for a in go_chosen}
    chosen = []
    for g, n in dia.items():
        sc = sc_by[g]
        pool = [a for a in free(g) if id(a) not in go_ids]
        # prefers animals that are not top animals yet
        threshold = sc.weight_high - 0.03 * (sc.weight_high - sc.weight_low)
        fresh = [a for a in pool if a["Weight"].value < threshold]
        picked = rng.sample(fresh, min(n, len(fresh))) if fresh else []
        if len(picked) < n:
            rest = [a for a in pool if a not in picked]
            picked += rng.sample(rest, min(n - len(picked), len(rest)))
        chosen += picked
    backup = backup_saves(save_dir, backup_root)
    records = []
    top_ids = {id(a) for a in chosen}
    for g in pop["Groups"]:
        for a in g["Animals"]:
            go, top = id(a) in go_ids, id(a) in top_ids
            if not (go or top or (furs and a["FeatureModifiers"]["Flags"].value == 0)):
                continue
            rec = {"seed": a["VisualVariationSeed"].value, "weight": a["Weight"].value,
                   "score": a["Score"].value, "flags": a["FeatureModifiers"]["Flags"].value,
                   "gender": a["Gender"].value}
            seed = None
            if go:
                w, s = great_one_trophy(sc_go, rng)
                seed = great_one_seed(species, rng)
                sf.set(a["FeatureModifiers"]["Flags"], 1)
                rec["great_one"] = True
            else:
                if top:
                    w, s = top_trophy(sc_by[a["Gender"].value], rng, medal_floor(species, a["Gender"].value))
                if furs:
                    seed = seed_from(species, a["Gender"].value, furs, rng)
            if go or top:
                rec.update(new_weight=w, new_score=s)
                sf.set(a["Weight"], w)
                sf.set(a["Score"], s)
            if seed is not None:
                rec["new_seed"] = seed
                sf.set(a["VisualVariationSeed"], seed)
            rec["new_flags"] = a["FeatureModifiers"]["Flags"].value
            if go or top or seed is not None:
                records.append(rec)
    path.write_bytes(sf.to_bytes())
    return Change(reserve, species, gender, str(backup), records,
                  f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}", bool(go_chosen), bool(furs), furs)


def undo(save_dir: Path, backup_root: Path, change: Change, later: list[Change] = ()) -> "UndoResult":
    """Resets the animals of a change to their old values (found through the
    fur seed the change left behind).

    Works for older changes too, in any order: `later` are the still
    active, newer changes. Through them an animal is found even if a later
    change switched its fur. Each change only resets the values it changed
    itself, and only if they are still the same (otherwise they belong to a later
    change). Hunted animals no longer exist; they count as skipped."""
    path, sf, pop = _open_species(save_dir, change.reserve, change.species)
    # fur seed -> later fur seed, from the newer changes of the same species
    moved = {}
    for ch in later:
        if (ch.reserve, ch.species) == (change.reserve, change.species):
            for r in ch.animals:
                if "new_seed" in r:
                    moved[r["seed"]] = r["new_seed"]
    wanted = {}
    for r in change.animals:
        seed, seen = r.get("new_seed", r["seed"]), set()
        while seed in moved and seed not in seen:
            seen.add(seed)
            seed = moved[seed]
        wanted[seed] = r
    backup_saves(save_dir, backup_root)
    restored = 0
    for g in pop["Groups"]:
        for a in g["Animals"]:
            r = wanted.get(a["VisualVariationSeed"].value)
            if r:
                for field in _restore(sf, a, r, change):
                    _hand_over(r, field, change, later)
                restored += 1
    path.write_bytes(sf.to_bytes())
    return UndoResult(restored, len(change.animals) - restored)


# Field in the log: (old value, new value)
_FIELDS = {"weight": ("weight", "new_weight"), "score": ("score", "new_score"),
           "flags": ("flags", "new_flags"), "seed": ("seed", "new_seed")}


def _new_flags(r: dict, change: Change) -> int:
    return r.get("new_flags", 1 if change.great_one and "new_score" in r else r["flags"])


def _restore(sf: SaveFile, a, r: dict, change: Change) -> list[str]:
    """Resets every value the change set that is still the same.
    Returns the fields a later change has overwritten in the meantime."""
    held = []
    if "new_weight" in r:
        if _f32(a["Weight"].value) == _f32(r["new_weight"]):
            sf.set(a["Weight"], r["weight"])
        else:
            held.append("weight")
    if "new_score" in r:
        if _f32(a["Score"].value) == _f32(r["new_score"]):
            sf.set(a["Score"], r["score"])
        else:
            held.append("score")
    new_flags = _new_flags(r, change)
    if new_flags != r["flags"]:
        if a["FeatureModifiers"]["Flags"].value == new_flags:
            sf.set(a["FeatureModifiers"]["Flags"], r["flags"])
        else:
            held.append("flags")
    if "new_seed" in r:
        if a["VisualVariationSeed"].value == r["new_seed"]:
            sf.set(a["VisualVariationSeed"], r["seed"])
        else:
            held.append("seed")
    return held


def _hand_over(r: dict, field: str, change: Change, later: list[Change]) -> None:
    """A value now belongs to a later change: that change gets our old value
    as its old value. That way the animal ends up at its original value, no matter in
    which order things are undone. `later` is chronological (oldest first)."""
    old_key, new_key = _FIELDS[field]
    seed = r.get("new_seed", r["seed"])
    for ch in later:
        if (ch.reserve, ch.species) != (change.reserve, change.species):
            continue
        rec = next((x for x in ch.animals if x["seed"] == seed), None)
        if rec is None:
            continue
        changed = (_new_flags(rec, ch) != rec["flags"]) if field == "flags" else new_key in rec
        if changed:
            if field == "flags" and "new_flags" not in rec:
                rec["new_flags"] = _new_flags(rec, ch)  # record it before "flags" changes
            rec[old_key] = r[old_key]
            return
        seed = rec.get("new_seed", seed)


@dataclass
class UndoResult:
    restored: int   # reset
    skipped: int    # hunted or changed again in the meantime


def _f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", x))[0]
