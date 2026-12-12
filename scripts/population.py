"""Examine the animal populations in the save (research tool).

  python scripts\\population.py show [reserve]   overview (all or one reserve)
  python scripts\\population.py snap <name>      copy all population files
  python scripts\\population.py diff <old> [new] compare two snapshots (or a snapshot
                                                 and the current save)
Snapshots are stored in Documents\\Hunter Tool\\Backups\\Population\\<name>.
"""

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from hunter_tool import population as popmod  # noqa: E402
from hunter_tool.game import data_dir, find_saves  # noqa: E402

GENDER = {1: "m", 2: "f"}


def save_dir() -> Path:
    return find_saves()[0].path


def snap_dir(name: str) -> Path:
    return data_dir() / "Backups" / "Population" / name


def files(folder: Path) -> dict[int, Path]:
    return {int(f.name.rsplit("_", 1)[1]): f for f in folder.glob("animal_population_*")}


def show(folder: Path, only: int | None) -> None:
    for rid, f in sorted(files(folder).items()):
        if only is not None and rid != only:
            continue
        data = popmod.load(f)
        print(f"\n=== Reserve {rid} ({popmod.RESERVES.get(rid, '?')}), seed {data['ReserveSeed']}")
        for p in data["Populations"]:
            an = popmod.animals(p)
            if not an:
                print(f"  {p['species']:22}    0 animals, repopulation {p['RepopulateData']}")
                continue
            m = sum(a.gender == 1 for a in an)
            top = max(an, key=lambda a: a.score)
            flags = sorted({a.flags for a in an})
            print(f"  {p['species']:22} {len(an):4} animals ({m} m / {len(an)-m} f), "
                  f"{len(p['Groups']):3} groups, rev {p['Revision']}, "
                  f"best {top.score:.1f} pts / {top.weight:.1f} kg, Flags {flags}, "
                  f"repopulation {len(p['RepopulateData'])}")
            for r in p["RepopulateData"]:
                print(f"      waiting: {GENDER.get(r['Gender'], r['Gender'])} {r['Weight']:.2f} kg {r['Score']:.2f} pts")


def diff(old: Path, new: Path) -> None:
    fo, fn = files(old), files(new)
    for rid in sorted(set(fo) | set(fn)):
        if rid not in fo or rid not in fn:
            print(f"Reserve {rid}: file only in {'new' if rid in fn else 'old'}")
            continue
        if fo[rid].read_bytes() == fn[rid].read_bytes():
            continue
        a, b = popmod.load(fo[rid]), popmod.load(fn[rid])
        print(f"\n=== Reserve {rid} ({popmod.RESERVES.get(rid, '?')}) has changed")
        for k in a:
            if k not in ("Populations", "HuntingPressureMap") and a[k] != b[k]:
                print(f"  {k}: {a[k]} -> {b[k]}")
        if a["HuntingPressureMap"] != b["HuntingPressureMap"]:
            n = sum(x != y for x, y in zip(a["HuntingPressureMap"], b["HuntingPressureMap"]))
            print(f"  Hunting pressure map: {n} cells changed")
        pa = {p["species"]: p for p in a["Populations"]}
        for p in b["Populations"]:
            q = pa.get(p["species"])
            if q is None:
                print(f"  new species {p['species']}")
                continue
            for k in p:
                if k not in ("Groups", "species") and p[k] != q[k]:
                    print(f"  {p['species']}: {k}: {q[k]} -> {p[k]}")
            # match animals by fur seed (practically unique)
            old_an = {x.seed: x for x in popmod.animals(q)}
            new_an = {x.seed: x for x in popmod.animals(p)}
            if len(q["Groups"]) != len(p["Groups"]):
                print(f"  {p['species']}: Gruppen {len(q['Groups'])} -> {len(p['Groups'])}")
            for seed in old_an.keys() - new_an.keys():
                print(f"  {p['species']} GONE: group {old_an[seed].group}: {fmt(old_an[seed])}")
            for seed in new_an.keys() - old_an.keys():
                print(f"  {p['species']} NEW:  group {new_an[seed].group}: {fmt(new_an[seed])}")
            for seed in old_an.keys() & new_an.keys():
                x, y = old_an[seed], new_an[seed]
                if (x.gender, x.weight, x.score, x.flags, x.scripted, x.id, x.pos) != \
                        (y.gender, y.weight, y.score, y.flags, y.scripted, y.id, y.pos):
                    print(f"  {p['species']} CHANGED:\n     old: {fmt(x)}\n     new: {fmt(y)}")


def fmt(a) -> str:
    if a is None:
        return "-"
    return (f"{GENDER.get(a.gender, a.gender)} {a.weight:.2f} kg {a.score:.2f} pts "
            f"flags {a.flags} scripted {a.scripted} fur seed {a.seed} id {a.id} pos {a.pos}")


def backup_saves() -> Path:
    """Copies the whole save folder to Backups\\Save-<time>."""
    import datetime
    target = data_dir() / "Backups" / f"Save-{datetime.datetime.now():%Y-%m-%d_%H-%M-%S}"
    shutil.copytree(save_dir(), target)
    return target


def log(text: str) -> None:
    import datetime
    from hunter_tool.live import log_path
    with open(log_path(), "a", encoding="utf-8") as f:
        f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {text}\n")


def great_one(reserve: int, species: str, wmin: float, wmax: float, smin: float, smax: float) -> None:
    import random
    from hunter_tool.adf import SaveFile
    from hunter_tool.game import is_game_running
    if is_game_running():
        sys.exit("The game is still running. Please close it completely first.")
    path = files(save_dir())[reserve]
    sf = SaveFile.load(path.read_bytes())
    names = popmod.species_names(reserve)
    pops = [p for p in sf.adf.instances["0"]["Populations"]
            if names.get(p["NameHashId"].value) == species]
    if not pops:
        sys.exit(f"There is no species {species} in reserve {reserve}.")
    backup = backup_saves()
    print(f"Backup: {backup}")
    n = 0
    for g in pops[0]["Groups"]:
        for a in g["Animals"]:
            if a["Gender"].value != 1:
                continue
            w = random.uniform(wmin, wmax)
            s = smin + (w - wmin) / (wmax - wmin) * (smax - smin)
            old = f"{a['Weight'].value:.2f} kg {a['Score'].value:.2f} pts Flags {a['FeatureModifiers']['Flags'].value}"
            sf.set(a["Weight"], w)
            sf.set(a["Score"], s)
            sf.set(a["FeatureModifiers"]["Flags"], 1)
            n += 1
            print(f"  {old}  ->  {w:.2f} kg {s:.2f} pts Flags 1")
    path.write_bytes(sf.to_bytes())
    log(f"Population reserve {reserve}: {n} male {species} to Great One (flags=1, "
        f"{wmin}-{wmax} kg, {smin}-{smax} pts). Backup: {backup}")
    print(f"{n} animals changed.")


def set_flags(reserve: int, species: str, value: int) -> None:
    from hunter_tool.adf import SaveFile
    from hunter_tool.game import is_game_running
    if is_game_running():
        sys.exit("The game is still running. Please close it completely first.")
    path = files(save_dir())[reserve]
    sf = SaveFile.load(path.read_bytes())
    names = popmod.species_names(reserve)
    backup = backup_saves()
    n = 0
    for p in sf.adf.instances["0"]["Populations"]:
        if names.get(p["NameHashId"].value) != species:
            continue
        for g in p["Groups"]:
            for a in g["Animals"]:
                if a["Gender"].value == 1:
                    sf.set(a["FeatureModifiers"]["Flags"], value)
                    n += 1
    path.write_bytes(sf.to_bytes())
    log(f"Population reserve {reserve}: flags={value} for {n} male {species}. Backup: {backup}")
    print(f"Backup: {backup}\nflags={value} set for {n} animals.")


def edit_species(reserve: int, species: str, change, text: str) -> None:
    """Calls change(animal, sf) for every animal of the species and saves (with backup)."""
    from hunter_tool.adf import SaveFile
    from hunter_tool.game import is_game_running
    if is_game_running():
        sys.exit("The game is still running. Please close it completely first.")
    path = files(save_dir())[reserve]
    sf = SaveFile.load(path.read_bytes())
    names = popmod.species_names(reserve)
    backup = backup_saves()
    n = 0
    for p in sf.adf.instances["0"]["Populations"]:
        if names.get(p["NameHashId"].value) == species:
            for g in p["Groups"]:
                for a in g["Animals"]:
                    n += bool(change(a, sf))
    path.write_bytes(sf.to_bytes())
    log(f"Population reserve {reserve}: {text} for {n} {species}. Backup: {backup}")
    print(f"Backup: {backup}\n{text}: {n} animals changed.")


def make_top(reserve: int, species: str) -> None:
    """All males to top animals (as the game would roll them)."""
    sc = popmod.scoring(species, 1)

    def change(a, sf):
        if a["Gender"].value != 1:
            return False
        w, s = popmod.top_trophy(sc)
        print(f"  {a['Weight'].value:7.2f} kg {a['Score'].value:7.2f} pts  ->  {w:7.2f} kg {s:7.2f} pts")
        sf.set(a["Weight"], w)
        sf.set(a["Score"], s)
        sf.set(a["FeatureModifiers"]["Flags"], 0)
        return True
    edit_species(reserve, species, change, "males to top animals")


def revert(reserve: int, species: str, snapshot: str) -> None:
    """Restores weight, points and flags from a snapshot (matched by fur seed)."""
    old = popmod.load(snap_dir(snapshot) / f"animal_population_{reserve}")
    orig = {a.seed: a for p in old["Populations"] if p["species"] == species for a in popmod.animals(p)}

    def change(a, sf):
        o = orig.get(a["VisualVariationSeed"].value)
        if o is None:
            return False
        sf.set(a["Weight"], o.weight)
        sf.set(a["Score"], o.score)
        sf.set(a["FeatureModifiers"]["Flags"], o.flags)
        return True
    edit_species(reserve, species, change, f"values restored from snapshot {snapshot}")


def restore(backup: Path) -> None:
    from hunter_tool.game import is_game_running
    if is_game_running():
        sys.exit("The game is still running. Please close it completely first.")
    safety = backup_saves()
    for f in files(backup).values():
        shutil.copy2(f, save_dir() / f.name)
    log(f"Populations restored from {backup} (previous state: {safety})")
    print(f"Population files restored from {backup}. Previous state backed up: {safety}")


def main() -> None:
    args = sys.argv[1:] or ["show"]
    cmd = args[0]
    if cmd == "show":
        show(save_dir(), int(args[1]) if len(args) > 1 else None)
    elif cmd == "snap":
        target = snap_dir(args[1])
        target.mkdir(parents=True, exist_ok=False)
        for f in files(save_dir()).values():
            shutil.copy2(f, target / f.name)
        print(f"Snapshot saved: {target}")
    elif cmd == "diff":
        old = snap_dir(args[1])
        new = snap_dir(args[2]) if len(args) > 2 else save_dir()
        diff(old, new)
    elif cmd == "greatone":
        # Test: make all males of a species Great Ones
        # python scripts\population.py greatone <reserve> <species> <weight min> <weight max> <pts min> <pts max>
        great_one(int(args[1]), args[2], *map(float, args[3:7]))
    elif cmd == "flags":
        # python scripts\population.py flags <reserve> <species> <value>   (males only)
        set_flags(int(args[1]), args[2], int(args[3]))
    elif cmd == "top":
        # python scripts\population.py top <reserve> <species>
        make_top(int(args[1]), args[2])
    elif cmd == "revert":
        # python scripts\population.py revert <reserve> <species> <snapshot>
        revert(int(args[1]), args[2], args[3])
    elif cmd == "restore":
        # python scripts\population.py restore <folder of a save backup>
        restore(Path(args[1]))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
