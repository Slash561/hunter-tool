"""Field Guide: what we know about how theHunter: Call of the Wild works.

Every fact names where it comes from (`Fact.source`), so the reader can tell exact values
from player reports:
  game       read from the game's own data files (data/game_data.json, made by
             scripts/make_game_data.py, and data/animal_data.json)
  help       the game's own help texts (string table, English)
  seen       observed by us in the save files or tested in the game (2026-12-10 to 12)
  community  player reports and the fan wiki, not confirmed by the developer or by us

The values refer to the unmodified game. Section "How the Cheats Work" explains what
Hunter Tool changes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import population

DATA_FILE = Path(__file__).resolve().parent / "data" / "game_data.json"

FEED, DRINK, REST = 1, 2, 3
NEEDS = {FEED: "Feed", DRINK: "Drink", REST: "Rest"}
RATINGS = ("Terrible", "Bad", "Good", "Very good", "Excellent")
DIFFICULTY = ("Easy", "Medium", "Hard")
SENSES = (("vision_still", "Sight (still)"), ("vision_moving", "Sight (movement)"),
          ("hearing", "Hearing"), ("scent", "Smell"))
SOURCES = {"game": "Game files", "help": "Game help", "seen": "Observed", "community": "Player reports"}
MAP_SIZE_M = 8192  # every reserve map (reserve_<id>.bin); the pressure grid has 256 x 256 cells
PRESSURE_GRID = 256


@lru_cache(maxsize=1)
def data() -> dict:
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


def base() -> dict:
    """Detection distances and multipliers that apply to all species."""
    return data()["senses"]["base"]


def senses(species: str) -> dict | None:
    return data()["senses"]["species"].get(species)


def hunting_pressure() -> dict:
    return data()["hunting_pressure"]


def reserve_ids() -> list[int]:
    """Reserves with animals (without the trophy lodges), sorted by name."""
    ids = [int(r) for r, sp in data()["reserves"].items() if sp]
    return sorted(ids, key=lambda r: population.RESERVES.get(r, str(r)))


def reserve_species(reserve: int) -> list[str]:
    """Species living on a reserve, sorted by display name."""
    return sorted(data()["reserves"].get(str(reserve), {}), key=population.display_name)


def _entry(reserve: int, species: str) -> dict | None:
    return data()["reserves"].get(str(reserve), {}).get(species)


# ---------------------------------------------------------------- Need zones

@dataclass
class NeedSlot:
    start: float  # hour of day
    end: float    # hour of day (may be smaller than start: the phase runs past midnight)
    kind: int     # FEED, DRINK, REST

    @property
    def hours(self) -> float:
        return (self.end - self.start) % 24 or 24

    @property
    def label(self) -> str:
        return f"{_clock(self.start)}–{_clock(self.end)}"


def _clock(h: float) -> str:
    h %= 24
    return f"{int(h):02d}:{round((h % 1) * 60):02d}"


def need_slots(reserve: int, species: str) -> list[NeedSlot]:
    """The daily schedule, phases of the same need in a row merged. Each phase lasts until the
    next one starts (the game lets it run `overlap_hours` longer)."""
    e = _entry(reserve, species)
    if not e or not e["need_zones"]:
        return []
    raw = sorted(e["need_zones"])
    slots = []
    for i, (start, kind) in enumerate(raw):
        end = raw[(i + 1) % len(raw)][0]
        if slots and slots[-1].kind == kind:
            slots[-1].end = end
        else:
            slots.append(NeedSlot(start, end, kind))
    # the day wraps around: last phase and first phase of the same need belong together
    if len(slots) > 1 and slots[-1].kind == slots[0].kind:
        slots[0].start = slots[-1].start
        slots.pop()
    return slots


def overlap_hours(reserve: int, species: str) -> float:
    e = _entry(reserve, species)
    return e["overlap_h"] if e else 0.0


# ---------------------------------------------------------------- Population target

@dataclass
class Target:
    males: int
    females: int
    solo_males: int
    solo_females: int
    group_sizes: list[tuple[int, int]]  # (smallest, largest) group per group type

    @property
    def total(self) -> int:
        return self.males + self.females


def population_target(reserve: int, species: str) -> Target | None:
    """How many animals the game creates when you first enter the reserve."""
    e = _entry(reserve, species)
    if not e:
        return None
    gm = sum(g["males"] for g in e["groups"])
    gf = sum(g["females"] for g in e["groups"])
    sizes = []
    for g in e["groups"]:
        lo = (g["min_males"] or 0) + (g["min_females"] or 0)
        hi = g["max_size"] or (g["max_males"] or 0) + (g["max_females"] or 0)
        if hi:
            sizes.append((max(lo, 1), hi))
    return Target(e["solo_males"] + gm, e["solo_females"] + gf, e["solo_males"], e["solo_females"], sizes)


# ---------------------------------------------------------------- Fur odds

@dataclass
class FurOdds:
    name: str
    label: str
    rarity: int
    male: float | None    # chance in percent for a new male (None: males can't get it)
    female: float | None


def fur_odds(species: str) -> list[FurOdds]:
    """Chance of every fur for a newly created animal, rarest first. Exact: the game picks
    the fur with these weights (global_animal_types.blo, VisualVariationSettings)."""
    out: dict[str, FurOdds] = {}
    for gender in (population.MALE, population.FEMALE):
        furs = population._furs(species, gender)
        total = sum(f["weight"] for f in furs)
        for f in furs:
            o = out.setdefault(f["name"], FurOdds(f["name"], population.fur_label(f["name"]), f["rarity"], None, None))
            pct = 100 * f["weight"] / total if total else 0.0
            if gender == population.MALE:
                o.male = (o.male or 0) + pct
            else:
                o.female = (o.female or 0) + pct
            o.rarity = max(o.rarity, f["rarity"])
    return sorted(out.values(), key=lambda o: (-o.rarity, max(o.male or 0, o.female or 0)))


# ---------------------------------------------------------------- Articles

@dataclass
class Fact:
    source: str  # key of SOURCES
    text: str


@dataclass
class Article:
    title: str
    question: str
    facts: list[Fact]


def _m(x: float) -> str:
    return f"{x:g} m"


def _pct(x: float) -> str:
    return f"{x * 100:g} %"


def articles() -> list[Article]:
    b = base()
    hp = hunting_pressure()
    cell = MAP_SIZE_M // PRESSURE_GRID
    vis, hear, scent = b["vision"], b["hearing"], b["scent"]
    rm = b["rating_multiplier"]
    dm = b["difficulty_multiplier"]
    st = b["structures"]
    wx = b["weather"]
    shots = b["shot_heard_m"]
    go_species = sorted(population.display_name(s) for s in population._data()["species"]
                        if population.has_great_one(s))
    rd = population.scoring("red_deer", population.MALE)
    rd_go = population.scoring("red_deer", population.MALE, great_one=True)
    rd_pie = next((o for o in fur_odds("red_deer") if "piebald" in o.name), None)

    return [
        Article("Population and Respawns", "How and when do new animals appear?", [
            Fact("game", "Every reserve has a fixed target for each species, set in the game's reserve file. "
                         "Example: red deer in Hirschfelden are 100 solo males plus herds with 100 males and "
                         "400 females. The Species tab shows the target for every species."),
            Fact("seen", "The game creates the whole population the first time you enter a reserve and stores it "
                         "in your save (one file per reserve). It does not change while you are away."),
            Fact("seen", "A harvested animal leaves the population at once. The game puts its sex, weight and "
                         "rating on a waiting list, and a replacement appears later while you play. The Population "
                         "page shows this list as \"Waiting to respawn\"."),
            Fact("seen", "The replacement always has the same species and sex as the harvested animal (in every "
                         "case in our saves); weight, rating and fur are rolled anew."),
            Fact("community", "Timing is not documented. The fan wiki says within 3 in-game days; players report "
                              "anything from right away to several days. Respawns seem to happen only while you are "
                              "on the reserve, and rarely right next to you (the new animal joins another herd)."),
            Fact("community", "Fast travel, sleeping and reloading the reserve: there is no firm evidence that any "
                              "of them triggers respawns. You can test it yourself: watch \"Waiting to respawn\" on "
                              "the Population page before and after."),
            Fact("seen", "The game writes the population file when you shoot, when you harvest and when you go to "
                         "the main menu, not when you sleep. The Population page updates at exactly these moments."),
            Fact("game", "Hunting a species a lot does not make it rarer: every harvested animal is replaced, so "
                         "the total stays at the target. The odds stay the same too: new animals roll their weight "
                         "from the same range (the weight bias is 0 for every species in the unmodified game)."),
        ]),
        Article("Better Replacements?", "Does harvesting a species bring better animals?", [
            Fact("game", "Every new animal rolls its weight from the same range. The game has a setting that could "
                         "shift the weights of a species up or down (the weight bias); it is 0 for all 292 weight "
                         "settings in the unmodified game."),
            Fact("seen", "The save keeps no count of how many animals of a species you have harvested. None of its "
                         "737 statistics is per species; there are only totals, such as harvests per medal. Odds "
                         "that grow with every harvest would need such a count."),
            Fact("seen", "The waiting list does keep the weight and rating of every harvested animal, but the "
                         "replacements in our saves did not follow them: of 11 clear pairs (December 2026) 4 "
                         "replacements were heavier and 7 lighter. A black bear harvested at 99 % of the weight "
                         "range was replaced by one at 49 %."),
            Fact("community", "Players agree that every replacement has the same chance as the one before. Hunting "
                              "one species a lot works because every harvest is a new roll, not because the odds "
                              "rise. Reported Great One odds are around 0.05 % per replacement (unconfirmed)."),
            Fact("seen", "Weights follow a bell curve: in our saves about half of all animals (49 % of 22,098) lie "
                         "between 40 and 60 % of their weight range, only 4 % above 80 %. So a middle animal is "
                         "usually replaced by another middle one, which can look as if the game copied it."),
            Fact("seen", "Check it yourself: while Hunter Tool is running, the Population page logs every "
                         "replacement and shows how often it was heavier than the animal it replaced, and how many "
                         "diamonds, Great Ones and rare furs were among them."),
        ]),
        Article("Hunting Pressure", "What happens when you hunt the same place again and again?", [
            Fact("help", "\"Whenever you kill an animal, pressure will grow around the exact location where the "
                         "animal dies. If too much pressure is generated in an area animals will avoid it and their "
                         "Need Zones will disappear. That is called Dead Zone pressure.\""),
            Fact("game", f"An area becomes a dead zone from a pressure value of {hp['dead_zone']}. A kill from a "
                         f"hunting structure (tower, blind, tree stand) adds only "
                         f"{_pct(hp['structure_multiplier'])} of the pressure, a kill with a bow "
                         f"{_pct(hp['bow_multiplier'])}."),
            Fact("seen", f"The save stores pressure in a grid of {PRESSURE_GRID} × {PRESSURE_GRID} cells over the "
                         f"map, {cell} × {cell} m each. One kill adds a round patch about 9 cells wide, a radius "
                         f"of roughly 128 m. Overlapping patches add up, and the values go down in steps of 5 "
                         f"as time passes."),
            Fact("community", "Light pressure fades after about 2 to 3 in-game days; many kills in one spot take much "
                              "longer. Several players report that hunting elsewhere clears old pressure faster."),
            Fact("game", "Pressure only moves animals away. It does not remove animals from the population."),
        ]),
        Article("Need Zones", "When are which animals where?", [
            Fact("help", "\"Need zones are areas where animals go to eat, sleep, or drink. They will return to "
                         "their need zones during specific times on a daily basis, as long as there is not hunting "
                         "pressure in the area.\""),
            Fact("game", "Every species has a fixed daily schedule on every reserve. The Species tab shows it hour "
                         "by hour. A phase lasts until the next one starts, and the game lets it run up to 30 "
                         "minutes longer (overlap value 0.5 h in the reserve file; some birds have none)."),
            Fact("game", "Species that drink usually do so once a day, for 3 or 4 hours. 54 species never visit a "
                         "drink zone at all, among them ducks, geese, grouse, hares and rabbits."),
            Fact("help", "Spotting an animal inside a need zone, or investigating its tracks there, reveals the "
                         "need zone on your map."),
        ]),
        Article("Trophies and Diamonds", "Why is an animal a diamond?", [
            Fact("game", f"Every species has a weight range per sex, for example red deer males "
                         f"{rd.weight_low:g} to {rd.weight_high:g} kg and {rd.score_low:.1f} to {rd.score_high:.1f} "
                         f"points. A new animal rolls its weight inside this range." if rd else
                         "Every species has a weight range per sex. A new animal rolls its weight inside it."),
            Fact("seen", "The trophy rating follows the weight almost in a straight line from the lowest to the "
                         "highest score of the species, with a small random deviation (for most species 2 %). "
                         "The difficulty level follows the weight too (3, 5 or 9 levels, depending on the "
                         "species)."),
            Fact("game", "There is no separate diamond roll: an animal is a diamond when its weight is high "
                         "enough for its rating to pass the diamond threshold of the species. The Species tab "
                         "shows the medal thresholds."),
            Fact("game", "Some animals can never become diamonds, because the highest possible rating is below "
                         "the threshold. Example: gray wolf females reach about 35 points, diamond starts at 39."),
            Fact("seen", "The game resets weights outside the range of the species when it loads the reserve."),
        ]),
        Article("Great Ones", "How do Great Ones come about?", [
            Fact("game", f"{len(go_species)} species have a Great One, always male: {', '.join(go_species)}."),
            Fact("game", f"Great Ones have their own weight and rating range above the normal one (red deer: "
                         f"{rd_go.weight_low:g} to {rd_go.weight_high:g} kg, {rd_go.score_low:.1f} to "
                         f"{rd_go.score_high:.1f} points) and only roll from their own furs." if rd_go else
                         "Great Ones have their own weight and rating range and their own furs."),
            Fact("game", "Whitetail deer Great Ones get a difficulty factor of 2 in the senses file, all other "
                         "Great Ones 1."),
            Fact("seen", "In the save, a Great One is a normal animal with a Great One marker and a Great One fur."),
            Fact("community", "The developer has not published how a Great One spawns. It appears as a "
                              "replacement for a harvested animal of its species. Players report needing anywhere "
                              "from about 900 to 8,000 harvests of that species. Whether keeping low-level animals "
                              "alive (\"herd management\") helps is not proven."),
        ]),
        Article("Fur Colors", "How is the fur rolled?", [
            Fact("game", "Every species has a list of furs with a weight each, separately for males and females. "
                         "The game picks one at random according to these weights. The Species tab shows the exact "
                         "chance of every fur."
                         + (f" Example: a red deer is piebald with a chance of {rd_pie.male:.2f} %."
                            if rd_pie and rd_pie.male else "")),
            Fact("seen", "Each animal stores a random number (the fur seed). The game turns it into the fur every "
                         "time it loads the animal, using the weights above. The fur never changes during the "
                         "animal's life."),
            Fact("game", "Rarity labels (common, uncommon, rare, very rare) come from the same list. Mission furs "
                         "have weight 0 and never appear on their own."),
        ]),
        Article("Senses", "How well do animals see, hear and smell?", [
            Fact("game", f"Every species has a rating for sight, hearing and smell. The ratings scale the sense: "
                         f"Terrible ×{rm['0']:g}, Bad ×{rm['1']:g}, Good ×{rm['2']:g}, Very good ×{rm['3']:g}, "
                         f"Excellent ×{rm['4']:g}. The dominant sense gets another ×{b['dominant_multiplier']:g}, "
                         f"and the difficulty of the species ×{dm['0']:g} (easy), ×{dm['1']:g} (medium) or "
                         f"×{dm['2']:g} (hard)."),
            Fact("game", f"Sight reaches up to {_m(vis['run']['zero_distance'])} when you run, "
                         f"{_m(vis['stand']['zero_distance'])} standing, {_m(vis['crouch']['zero_distance'])} "
                         f"crouched and {_m(vis['prone']['zero_distance'])} prone. Hearing reaches "
                         f"{_m(hear['run']['zero_distance'])}, {_m(hear['stand']['zero_distance'])}, "
                         f"{_m(hear['crouch']['zero_distance'])} and {_m(hear['prone']['zero_distance'])}. "
                         f"Smell reaches {_m(scent['stand']['min_wind_speed_zero_distance'])} in calm air and "
                         f"{_m(scent['stand']['max_wind_speed_zero_distance'])} in strong wind (standing; "
                         f"{_m(scent['prone']['min_wind_speed_zero_distance'])} to "
                         f"{_m(scent['prone']['max_wind_speed_zero_distance'])} prone). Closer than "
                         f"{_m(b['proximity_m'])}, animals sense you anyway."),
            Fact("game", f"At night ({int(b['night_vision_start_time']):02d}:00 to "
                         f"{int(b['night_vision_end_time']):02d}:00) sight is ×{b['night_vision_scale']:g}. "
                         f"Fog: sight ×{wx['fog']['vision']:g}, smell ×{wx['fog']['scent']:g}. Rain: sight "
                         f"×{wx['rain']['vision']:g}, smell ×{wx['rain']['scent']:g}. Snow: sight "
                         f"×{wx['snow']['vision']:g}."),
            Fact("game", f"Hunting structures hide you: towers, blinds and tree stands cut sight to "
                         f"×{st['Blind']['vision']:g}, a ground blind to ×{st['Ground Blind']['vision']:g}. "
                         f"High towers and tree stands also cut smell to ×{st['High Tower']['scent']:g}."),
            Fact("game", "Animals hear a shot up to: " + ", ".join(f"{k.lower()} {_m(v)}" for k, v in shots.items())
                         + f". When a bullet hits an animal, animals within {_m(b['hit_alarm_m'])} are alarmed."),
            Fact("game", f"An animal goes from calm to attentive, alert, alarmed and defensive as its alarm "
                         f"score rises (thresholds {b['attentive_enter_threshold']:g}, "
                         f"{b['alert_enter_threshold']:g}, {b['alarmed_enter_threshold']:g}, "
                         f"{b['defensive_enter_threshold']:g}). After a scare it stays nervous for "
                         f"{b['nervous_min_duration'] / 60:g} to {b['nervous_max_duration'] / 60:g} minutes "
                         f"(ducks, geese, hares and rabbits 2 to 3 minutes)."),
            Fact("game", "Some species can attack when they feel cornered: bison, buffalo, yak, wild boar and "
                         "other pigs, warthog, collared peccary and tapir with a chance of 25 % (plains bison "
                         "and Ankole-Watusi 15 %), up to 50 % for difficult animals."),
        ]),
    ]


@dataclass
class CheatInfo:
    title: str
    game: str   # how the unmodified game behaves
    tool: str   # what Hunter Tool changes


CHEATS = [
    CheatInfo("Money, Experience, Skill and Perk Points, Weapon Scores",
              "You earn them by hunting and missions.",
              "Hunter Tool finds your player data in the game's memory and writes the new number there. "
              "The game shows it at once and saves it with your next save. Undo puts the old value back."),
    CheatInfo("Unlimited Health",
              "Falls and predators take health; at zero you are knocked out.",
              "Every health change of the player goes through one function in the game. Hunter Tool lets it "
              "ignore every change that would lower your health. Animals are not affected."),
    CheatInfo("Unlimited Ammo",
              "Each shot takes a round from the magazine and from your stock.",
              "The magazine keeps its count when a shot would lower it, so you never reload, and the game "
              "removes 0 instead of 1 round from your stock."),
    CheatInfo("No Sway",
              "The scope moves in a slow figure-eight while you aim.",
              "The timer that drives this movement is kept at 0."),
    CheatInfo("Instant Cooldown",
              "Skills you use (for example calls) have a waiting time.",
              "The remaining waiting time of every skill is set to 0."),
    CheatInfo("More Tents and Stands",
              "Each reserve allows only a few tents, tripods and blinds of each type, and placing one "
              "takes it out of your inventory.",
              "Every limit of 2 or more is raised to 999 (the remote caller keeps its limit of 1). Hunter Tool "
              "repeats this after you change reserves. When you place a structure or decoy, the game removes "
              "0 instead of 1 from your inventory."),
    CheatInfo("More Carry Capacity",
              "You can carry 23 kg plus what your backpack adds; above that you are overweight and slower.",
              "Your own carry capacity is set to 999 kg. The game sets it again when you load a save or "
              "change skills; Hunter Tool raises it again every few seconds."),
    CheatInfo("Super Speed",
              "You walk and run at normal speed.",
              "The velocity the game wants for you is multiplied by the chosen factor before the physics "
              "engine gets it, so collisions and gravity work as usual. When the game measures your speed "
              "it gets the normal value back, otherwise the speed would grow every frame. Jumps get higher "
              "by a quarter of the factor."),
    CheatInfo("Walk on Water",
              "In deep water you swim.",
              "The game checks the water level under you all the time. Hunter Tool never lets you sink "
              "below it and tells the game you are standing on the ground there, so you walk, stop and "
              "jump as on land."),
    CheatInfo("Freeze Animals",
              "Animals walk and run around.",
              "The movement of every animal's body is set to 0. Their behavior keeps running, so scared "
              "animals run on the spot. Your dog is left out. When you switch it off they walk on at once."),
    CheatInfo("Animals Don't Notice You",
              "Animals see, hear and smell you as described in Senses, and shots and hits alarm them.",
              "The sight, hearing, smell, close-range and warning functions report 0, and shots and hits no "
              "longer raise an alarm. Known issue: after switching it off, some animals stay calm until you "
              "reload the save."),
    CheatInfo("Bring Animals",
              "Animals stay where the game puts them.",
              "Hunter Tool writes a spot you marked into the position of the animals within the chosen radius, "
              "again and again until the game accepts it."),
    CheatInfo("Great Ones & Diamonds",
              "Great Ones and diamonds only come from the rolls described above.",
              "Hunter Tool edits the population file in your save while the game is closed: a Great One gets "
              "the Great One marker, a Great One fur and a weight in the Great One range; a diamond gets a "
              "weight at the top of the range and the rating the game itself would give it, never more than "
              "possible. Furs are set through the fur seed. Your save is backed up first, and every change "
              "can be undone."),
    CheatInfo("Population page",
              "",
              "Only reads your save. It changes nothing."),
]
