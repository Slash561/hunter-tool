"""Creates src/hunter_tool/data/game_data.json for the Field Guide page.

Reads the game's own data, so the values in the guide are exact (not guessed):
  - settings/hp_settings/animal_senses.bin (extracted by the Mod Builder): senses of every
    species (ratings, dominant sense, difficulty), detection distances per stance, weapons,
    hunting structures, weather, alarm durations, aggression
  - settings/hp_settings/reserve_<id>.bin (Mod Builder): need zone schedule and population
    targets per species and reserve
  - settings/hunting_pressure.huntingpresstunec: read straight from the game archives
    (archives_win64\\*.tab/.arc; the entry is stored uncompressed: hash, offset, size)

Run it again after a game update:

  .venv\\Scripts\\python.exe scripts\\make_game_data.py [folder with the extracted files]

Decoded on 2026-12-12. need_type in the schedules: 1 = feed, 2 = drink, 3 = rest
(cross-checked with published need zone times for red deer in Hirschfelden).
"""

import glob
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from hunter_tool import adf, game, rtpc  # noqa: E402

HASH_NAME = 0xD31AB684
HASH_SPECIES_ID = 0x19B8918C
HASH_POPULATION_TABLE = 0x1DB9A1B5
# population targets (names as in the Mod Builder plugin modify_animal_population)
SOLO_MALES, SOLO_FEMALES = 0x63F5F198, 0x0C99856C
GROUP_MALES, GROUP_FEMALES = 0x2A439C8A, 0x9A76518B
MAX_GROUP, MIN_MALES, MAX_MALES, MIN_FEMALES, MAX_FEMALES = (
    0x37989072, 0x58B443A8, 0xFEE196FE, 0xD58B7732, 0x34CCA914)
# need zone schedule: entries with a start hour and a need type
NEED_START, NEED_OVERLAP = 0xF40793E7, 0x6A2FC063  # the type sits in the property "need_type"


def jenkins(data: bytes, initval: int = 0) -> int:
    """Bob Jenkins' lookup3 hashlittle (public domain), as the game hashes names and paths."""
    m = 0xFFFFFFFF

    def rot(x, k):
        return ((x << k) | (x >> (32 - k))) & m

    a = b = c = (0xDEADBEEF + len(data) + initval) & m
    p, n = 0, len(data)
    while n > 12:
        a = (a + int.from_bytes(data[p:p + 4], "little")) & m
        b = (b + int.from_bytes(data[p + 4:p + 8], "little")) & m
        c = (c + int.from_bytes(data[p + 8:p + 12], "little")) & m
        a = (a - c) & m; a ^= rot(c, 4); c = (c + b) & m  # noqa: E702
        b = (b - a) & m; b ^= rot(a, 6); a = (a + c) & m  # noqa: E702
        c = (c - b) & m; c ^= rot(b, 8); b = (b + a) & m  # noqa: E702
        a = (a - c) & m; a ^= rot(c, 16); c = (c + b) & m  # noqa: E702
        b = (b - a) & m; b ^= rot(a, 19); a = (a + c) & m  # noqa: E702
        c = (c - b) & m; c ^= rot(b, 4); b = (b + a) & m  # noqa: E702
        p += 12
        n -= 12
    if n == 0:
        return c
    tail = data[p:] + b"\0" * (12 - n)
    a = (a + int.from_bytes(tail[0:4], "little")) & m
    b = (b + int.from_bytes(tail[4:8], "little")) & m
    c = (c + int.from_bytes(tail[8:12], "little")) & m
    c ^= b; c = (c - rot(b, 14)) & m  # noqa: E702
    a ^= c; a = (a - rot(c, 11)) & m  # noqa: E702
    b ^= a; b = (b - rot(a, 25)) & m  # noqa: E702
    c ^= b; c = (c - rot(b, 16)) & m  # noqa: E702
    a ^= c; a = (a - rot(c, 4)) & m  # noqa: E702
    b ^= a; b = (b - rot(a, 14)) & m  # noqa: E702
    c ^= b; c = (c - rot(b, 24)) & m  # noqa: E702
    return c


# ---------------------------------------------------------------- XLS books (ADF)

def xls_sheets(path: Path) -> dict[str, list[list]]:
    """An Excel book stored as ADF ("XLSBook"): sheet name -> rows of cells (None = empty)."""
    book = adf.plain(adf.Adf(bytearray(path.read_bytes())).instances["XLSBook"])
    out = {}
    for sh in book["Sheet"]:
        rows = []
        for r in range(sh["Rows"]):
            row = []
            for c in range(sh["Cols"]):
                cell = book["Cell"][sh["CellIndex"][r * sh["Cols"] + c]]
                kind, i = cell["Type"], cell["DataIndex"]
                row.append(book["StringData"][i] if kind == 1 else book["ValueData"][i] if kind == 2 else None)
            rows.append(row)
        out[sh["Name"]] = rows
    return out


def _r(x, digits=4):
    return round(x, digits) if isinstance(x, float) else x


def _rating(text) -> int | None:
    """'3 - Very Good' -> 3"""
    try:
        return int(str(text).split(" ")[0])
    except ValueError:
        return None


def senses(org: Path) -> dict:
    sheets = xls_sheets(org / "settings" / "hp_settings" / "animal_senses.bin")
    sd = sheets["species_data"]
    header = sd[0]
    cols = {name: i for i, name in enumerate(header) if name and i >= 2}  # 1 = "base"
    # rows: the same name appears once per section (vision prone/crouch/...), so keep the order
    rows = [(r[0], r) for r in sd[1:] if r[0]]

    def value(row, col):
        v = row[col]
        return row[1] if v is None else v

    def find(name, start=0):
        for i in range(start, len(rows)):
            if rows[i][0] == name:
                return i
        raise KeyError(name)

    species = {}
    for name, col in cols.items():
        def get(key):
            return value(rows[find(key)][1], col)
        species[name] = {
            "difficulty": _rating(get("Difficulty")),
            "dominant": get("Dominant Sense"),
            "vision_still": _rating(get("Realism Tweak - Vision Still")),
            "vision_moving": _rating(get("Realism Tweak - Vision Movement")),
            "hearing": _rating(get("Realism Tweak - Hearing")),
            "scent": _rating(get("Realism Tweak - Scent")),
            "nervous_min_s": _r(get("nervous_min_duration")),
            "nervous_max_s": _r(get("nervous_max_duration")),
            "aggression_easy": _r(get("aggression_probability_easy")),
            "aggression_hard": _r(get("aggression_probability_difficult")),
            "great_one_difficulty": _r(get("great_one_difficulty")),
        }

    # Base values (column "base") of the detection distances per sense and stance:
    # zero_distance = farthest distance at which the sense still picks you up,
    # one_distance = within it the sense has full strength.
    def stance_block(sense, stance, keys):
        start = find(sense)
        i = find(stance, start)
        out = {}
        for k in keys:
            j = find(k, i)
            out[k] = _r(rows[j][1][1])
        return out

    base = {"vision": {}, "hearing": {}, "scent": {}}
    for stance in ("stand", "crouch", "prone", "run", "swim"):
        base["vision"][stance] = stance_block("vision", stance, ("zero_distance", "one_distance"))
        base["hearing"][stance] = stance_block("hearing", stance, ("zero_distance", "one_distance"))
        base["scent"][stance] = stance_block("scent", stance, (
            "min_wind_speed_zero_distance", "max_wind_speed_zero_distance"))
    for k in ("night_vision_start_time", "night_vision_end_time", "night_vision_scale"):
        base[k] = _r(rows[find(k)][1][1])
    base["proximity_m"] = _r(rows[find("zero_distance", find("proximity"))][1][1])
    for k in ("attentive_enter_threshold", "alert_enter_threshold", "alarmed_enter_threshold",
              "defensive_enter_threshold", "nervous_min_duration", "nervous_max_duration"):
        base[k] = _r(rows[find(k)][1][1])

    # multipliers for the ratings 0 (terrible) … 4 (excellent), the dominant sense, difficulty
    mult = {}
    for r in sheets["internal_multipliers"]:
        if r[0] and isinstance(r[1], float) and r[0][:1].isdigit():
            mult.setdefault(r[0], _r(r[1]))
        elif r[0] == "Dominant Sense MP":
            mult["dominant"] = _r(r[1])
    base["rating_multiplier"] = {str(i): mult[k] for i, k in enumerate(
        ("0 - Terrible", "1 - Bad", "2 - Good", "3 - Very Good", "4 - Excellent"))}
    base["dominant_multiplier"] = mult["dominant"]
    base["difficulty_multiplier"] = {"0": mult["0 - Easy"], "1": mult["1 - Medium"], "2": mult["2 - Hard"]}

    # weapons: how far the shot is heard (base = rifles, shotguns, handguns)
    weap = sheets["weapon_data"]
    wrow = {r[0]: r for r in weap[1:] if r[0]}
    heard = {"Rifles, shotguns and handguns": wrow["weapon_fire_zero_distance"][1]}
    kinds = ((".22 rifles and pistols", ("22lr", "_22_")), ("Crossbows", ("crossbow",)),
             ("Compound bows", ("compound_bow",)), ("Longbows and recurve bows", ("longbow", "recurve")),
             ("Air rifles", ("airrifle",)))
    for i, name in enumerate(weap[0][2:], start=2):
        if name:
            label = next((k for k, keys in kinds if any(x in name for x in keys)), name)
            heard.setdefault(label, wrow["weapon_fire_zero_distance"][i])
    base["shot_heard_m"] = {k: _r(v) for k, v in heard.items()}
    base["hit_alarm_m"] = _r(wrow["projectile_hit_animal"][1])
    base["impact_heard_m"] = _r(wrow["projectile_impact_zero_distance"][1])

    plat = {}
    for r in sheets["platform_data"][1:]:
        if r[1] and isinstance(r[2], float):
            plat[r[0]] = {"vision": _r(r[2]), "scent": _r(r[3]), "hearing": _r(r[4])}
    base["structures"] = plat
    weather = {}
    for r in sheets["weather_data"][1:]:
        if r[0] and r[0].startswith("one_") and isinstance(r[1], float):
            weather[r[0][4:]] = {"vision": _r(r[1]), "scent": _r(r[2]), "hearing": _r(r[3])}
    base["weather"] = weather
    return {"species": species, "base": base}


# ---------------------------------------------------------------- Reserves

def reserves(org: Path) -> dict:
    types = rtpc.load((org / "global" / "global_animal_types.blo").read_bytes()).children[0].children
    by_id = {a.props.get(HASH_SPECIES_ID): a.props.get(HASH_NAME) for a in types if a.props.get(HASH_NAME)}
    out = {}
    for f in sorted((org / "settings" / "hp_settings").glob("reserve_*.bin"),
                    key=lambda p: int(p.stem.split("_")[1])):
        rid = f.stem.split("_")[1]
        root = rtpc.load(f.read_bytes())
        table = next((t for t in root.children if t.name_hash == HASH_POPULATION_TABLE), None)
        if table is None:
            continue
        species = {}
        for node in table.children:
            name = by_id.get(node.props.get(HASH_SPECIES_ID))
            if not name:
                continue
            entry = {"solo_males": 0, "solo_females": 0, "groups": [], "need_zones": [], "overlap_h": 0.0}
            for c in node.children:
                p = c.props
                if SOLO_MALES in p or SOLO_FEMALES in p:
                    entry["solo_males"] += p.get(SOLO_MALES, 0)
                    entry["solo_females"] += p.get(SOLO_FEMALES, 0)
                for g in c.children:
                    q = g.props
                    if GROUP_MALES in q or GROUP_FEMALES in q:
                        entry["groups"].append({
                            "males": q.get(GROUP_MALES, 0), "females": q.get(GROUP_FEMALES, 0),
                            "max_size": q.get(MAX_GROUP), "min_males": q.get(MIN_MALES),
                            "max_males": q.get(MAX_MALES), "min_females": q.get(MIN_FEMALES),
                            "max_females": q.get(MAX_FEMALES)})
                slots = [g for g in c.children if NEED_START in g.props]
                if slots:
                    entry["overlap_h"] = _r(p.get(NEED_OVERLAP, 0.0))
                    for s in slots:
                        kind = s.props[jenkins(b"need_type")]
                        entry["need_zones"].append([_r(s.props[NEED_START]), kind])
                    entry["need_zones"].sort()
            species[name] = entry
        out[rid] = species
    return out


# ---------------------------------------------------------------- Game archives

def archive_file(game_dir: Path, name: str) -> bytes | None:
    """A file from archives_win64 by its path (only entries stored uncompressed)."""
    key = struct.pack("<I", jenkins(name.encode()))
    for tab in sorted(glob.glob(str(game_dir / "archives_win64" / "*.tab"))):
        d = Path(tab).read_bytes()
        i = d.find(key)
        while i >= 0:
            if i % 4 == 0:
                off, size = struct.unpack_from("<II", d, i + 4)
                with open(tab[:-4] + ".arc", "rb") as f:
                    f.seek(off)
                    data = f.read(size)
                if data[:4] == b" FDA":
                    return data
            i = d.find(key, i + 1)
    return None


def hunting_pressure(game_dir: Path) -> dict:
    data = archive_file(game_dir, "settings/hunting_pressure.huntingpresstunec")
    if data is None:
        raise SystemExit("hunting_pressure.huntingpresstunec not found in the game archives")
    inst = adf.plain(adf.Adf(bytearray(data)).instances)
    t = next(iter(inst.values()))
    return {"dead_zone": t["NeedZoneToxicThreshold"], "structure_multiplier": _r(t["HuntingStructureMultiplier"]),
            "bow_multiplier": _r(t["BowMultiplier"])}


def main() -> None:
    org = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "referenz" / "modbuilder" / "_internal" / "org"
    install = game.find_game()
    if install is None:
        raise SystemExit("Game not found")
    data = {"senses": senses(org), "reserves": reserves(org), "hunting_pressure": hunting_pressure(install.path),
            "source": (org / "version.txt").read_text().strip() + " / build " + str(install.version)}
    out = ROOT / "src" / "hunter_tool" / "data" / "game_data.json"
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{out}: {len(data['senses']['species'])} species, {len(data['reserves'])} reserves, "
          f"{out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
