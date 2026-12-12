"""Creates src/hunter_tool/data/animal_data.json from extracted game files.

Source: the files extracted by the Mod Builder (global/global_animal_types.blo,
settings/hp_settings/reserve_<id>.bin). Run it again after a game update with new animals
or reserves:

  .venv\\Scripts\\python.exe scripts\\make_animal_data.py [folder with the files] [apc-animal_details.json]

Medal thresholds (bronze/silver/gold/diamond from a score), difficulty levels by
weight and the TruRACS marker are not in these files. They come from apc
("Animal Population Changer", github.com/RyMaxim/apc, MIT, Copyright (c) 2018-2019
Krzysztof Kamieniecki, (c) 2024-2025 Ryan Maxim), file apc/config/animal_details.json.
Without a second argument the existing values in animal_data.json are kept.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from hunter_tool import rtpc  # noqa: E402

HASH_NAME = 0xD31AB684
HASH_SPECIES_ID = 0x19B8918C
HASH_POPULATION_TABLE = 0x1DB9A1B5
# ScoringSettings
W_LOW, W_HIGH, S_LOW, S_HIGH, VAR = 0x87EA42C8, 0x29F241F4, 0x140687D8, 0xE3062A0E, 0xAC99DDC9
# fur variants
FUR_NAME, FUR_GENDER, FUR_RARITY, FUR_WEIGHT, FUR_GREAT_ONE, FUR_INDEX = (
    0xF336B29F, 0x69E88C57, 0xC82AF7B4, 0xD8A03DB0, 0xEB13FCD3, 0x73EAD679)


def main() -> None:
    org = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "referenz" / "modbuilder" / "_internal" / "org"
    types = rtpc.load((org / "global" / "global_animal_types.blo").read_bytes()).children[0].children
    by_id = {}
    species = {}
    for a in types:
        name = a.props.get(HASH_NAME)
        if not name:
            continue
        by_id[a.props.get(HASH_SPECIES_ID)] = name
        entry = {"scoring": {}, "furs": []}
        for c in a.children:
            kind = c.props.get(HASH_NAME)
            if kind == "ScoringSettings":
                for s in c.children:
                    p = s.props
                    if W_LOW in p:
                        entry["scoring"][p[HASH_NAME]] = [p[W_LOW], p[W_HIGH], p[S_LOW], p[S_HIGH], p[VAR]]
            elif kind == "VisualVariationSettings":
                for v in c.children:
                    p = v.props
                    entry["furs"].append({
                        "index": p.get(FUR_INDEX), "name": p.get(FUR_NAME) or p.get(HASH_NAME),
                        "gender": p.get(FUR_GENDER), "rarity": p.get(FUR_RARITY),
                        "weight": p.get(FUR_WEIGHT), "great_one": p.get(FUR_GREAT_ONE, 0),
                    })
        # keep the order of the file: the game rolls the fur in this order
        species[name] = entry
    reserves = {}
    for f in sorted((org / "settings" / "hp_settings").glob("reserve_*.bin")):
        rid = int(f.stem.split("_")[1])
        root = rtpc.load(f.read_bytes())
        table = {}
        for t in root.children:
            if t.name_hash == HASH_POPULATION_TABLE:
                for c in t.children:
                    table[str(c.name_hash)] = by_id.get(c.props.get(HASH_SPECIES_ID), f"{c.name_hash:#x}")
        reserves[str(rid)] = table
    out = ROOT / "src" / "hunter_tool" / "data" / "animal_data.json"
    out.parent.mkdir(exist_ok=True)
    medal_keys = ("medals", "levels", "truracs")
    if len(sys.argv) > 2:
        apc = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        for name, entry in species.items():
            a = apc.get(name)
            if a and "trophy" in a:
                entry["medals"] = [a["trophy"][m]["score_low"] for m in ("bronze", "silver", "gold", "diamond")]
                entry["levels"] = a.get("level", [])
                entry["truracs"] = bool(a.get("truracs"))
    elif out.exists():
        old = json.loads(out.read_text(encoding="utf-8"))["species"]
        for name, entry in species.items():
            entry.update({k: v for k, v in old.get(name, {}).items() if k in medal_keys})
    out.write_text(json.dumps({"source": "COTW Mod Builder - Revived, _internal/org", "species": species, "reserves": reserves},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{out}: {len(species)} species, {len(reserves)} reserves")


if __name__ == "__main__":
    main()
