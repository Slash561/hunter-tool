"""Search values in the running game (research tool).

  python scripts\\scan.py first 12345 [--type int32]   first scan
  python scripts\\scan.py next 12000                   narrow down the hits
  python scripts\\scan.py show                         hits with their current value
  python scripts\\scan.py write 0x1234ABCD 99999       write a value
  python scripts\\scan.py pattern "48 8B ?? 05"        search a byte pattern

The hits are stored in %TEMP%\\hunter-tool-scan.json.
"""

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from hunter_tool.memory import TYPES, GameProcess  # noqa: E402

STATE = Path(os.environ["TEMP"]) / "hunter-tool-scan.json"


def number(text: str, kind: str):
    return float(text) if kind in ("float", "double") else int(text, 0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["first", "next", "show", "write", "pattern"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--type", default=None, choices=list(TYPES))
    a = ap.parse_args()

    state = json.loads(STATE.read_text()) if STATE.exists() else {"type": "int32", "hits": []}
    kind = a.type or state["type"]

    with GameProcess.attach() as p:
        if a.cmd == "first":
            hits = p.scan_value(number(a.args[0], kind), kind)
            state = {"type": kind, "hits": hits, "pid": p.pid}
        elif a.cmd == "next":
            if state.get("pid") != p.pid:
                sys.exit("The game was restarted: please search again with 'first'.")
            hits = p.filter_value(state["hits"], number(a.args[0], kind), kind)
            state["hits"] = hits
        elif a.cmd == "show":
            hits = state["hits"]
        elif a.cmd == "write":
            addr = int(a.args[0], 0)
            old = p.read_value(addr, kind)
            p.write_value(addr, number(a.args[1], kind), kind)
            print(f"{addr:#x}: {old} -> {p.read_value(addr, kind)}")
            return
        else:
            for h in p.scan_pattern(" ".join(a.args))[:50]:
                print(f"{h:#x}")
            return

    STATE.write_text(json.dumps(state))
    print(f"{len(hits)} hits ({kind})")
    if len(hits) <= 40:
        with GameProcess.attach() as p:
            for h in hits:
                try:
                    print(f"  {h:#x} = {p.read_value(h, kind)}")
                except OSError:
                    print(f"  {h:#x} = (not readable)")


if __name__ == "__main__":
    main()
