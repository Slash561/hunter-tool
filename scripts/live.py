"""Test live features over SSH.

  python scripts\\live.py                     show all player values
  python scripts\\live.py set money 5000000   set a value
  python scripts\\live.py unaware on|off|status  Animals Ignore You
  python scripts\\live.py player                 show the player switches
  python scripts\\live.py player health|deploy|ammo|sway|cooldown|speed|freeze on|off
  python scripts\\live.py player speed 5         Super Speed factor
  python scripts\\live.py spot                   set the spot for Bring Animals
  python scripts\\live.py bring [radius]         bring animals to the spot
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from hunter_tool.live import FIELDS, LiveError, PlayerStats  # noqa: E402
from hunter_tool.stealth import Unaware  # noqa: E402
from hunter_tool.memory import GameProcess  # noqa: E402


def main() -> None:
    args = sys.argv[1:]
    try:
        with GameProcess.attach() as p:
            if args[:1] in (["spot"], ["bring"]):
                import json, os, time
                from hunter_tool.animals import AnimalTools
                store = Path(os.environ["TEMP"]) / "hunter-tool-spot.json"
                tools = AnimalTools(p)
                if args[0] == "spot":
                    pt = tools.player_pos()
                    store.write_text(json.dumps(pt))
                    print("Spot set:", [round(c, 1) for c in pt])
                    return
                pt = tuple(json.loads(store.read_text()))
                radius = float(args[1]) if len(args) > 1 else 200
                t0 = time.monotonic()
                found = tools.find_animals(tools.player_pos(), radius)
                print(f"{len(found)} animals found within {radius:.0f} m ({time.monotonic()-t0:.1f} s)")
                moved = tools.teleport(found, pt)
                print(f"{moved} of them arrived at the spot ({time.monotonic()-t0:.1f} s)")
                return
            if args[:1] == ["player"]:
                from hunter_tool.live import log
                from hunter_tool.player import SWITCHES, load_switches
                found, errors = load_switches(p)
                if len(args) == 3 and args[1] in found:
                    sw = found[args[1]]
                    if args[2] in ("on", "off"):
                        sw.set(args[2] == "on")
                        if args[1] == "freeze" and args[2] == "on":
                            # The script ends right away: stop the background search cleanly
                            # (otherwise the collecting hook may stay behind) and search once directly.
                            sw._stop.set()
                            sw._thread.join(timeout=4.0)
                            sw.refresh()
                            print(f"  {sw.count} animals frozen (new animals only after running it again)")
                        log(f"{args[1]}: {args[2]} (script)")
                    elif args[1] == "speed":
                        sw.set_factor(float(args[2]))
                for key, title, _, _ in SWITCHES:
                    if key in errors:
                        print(f"  {title:<24} ERROR: {errors[key]}")
                        continue
                    sw = found[key]
                    extra = f"  (factor {sw.read_factor():g})" if key == "speed" and sw.cave else ""
                    where = sw.addrs[0] if hasattr(sw, "addrs") else getattr(sw, "addr", None)
                    if key == "deploy":
                        extra = "  (limits " + ", ".join(str(sw._read(a)) for a in sw.entries()) + ")"
                    if key == "carry":
                        extra = f"  (capacity {sw.value():g} kg + backpack)"
                    if key == "health":
                        extra = "  (health %d/%d)" % sw.health()
                    print(f"  {title:<24} {'ON' if sw.enabled else 'off'}{extra}" + (f"  at {where:#x}" if where else ""))
                return
            if args[:1] == ["unaware"]:
                sw = Unaware(p)
                sw.prepare()
                if len(args) > 1 and args[1] in ("on", "off"):
                    sw.set(args[1] == "on")
                n = {k: len(v) for k, v in sw.tables.items()}
                print(f"Animals Ignore You: {'ON' if sw.enabled else 'off'}  (tables {n})")
                return
            stats = PlayerStats(p)
            print(f"Player data at {stats.base:#x}")
            if len(args) == 3 and args[0] == "set":
                old = stats.set(args[1], int(args[2]))
                print(f"{FIELDS[args[1]][1]}: {old} -> {args[2]}")
            for key, value in stats.read_all().items():
                print(f"  {FIELDS[key][1]:<22} {value:>12,}")
    except (LiveError, RuntimeError, OSError) as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()
