"""Live features: player values (money, skill points, perk points …) in the running game.

Approach from the Cheat Engine table "theHunterCotW_F.CT" by Face007
(VGTimes, 2026-01-22, freely shared), section "PLAYER STATS":
The game reads the money with the instruction  mov r8d,[r14+A0].  We briefly hook
into this location, remember r14 (= player data) and restore the code right
away. After that the values are read and written normally.

Single player only.
"""

from __future__ import annotations

import json
import shutil
import struct
import time
from datetime import datetime
from pathlib import Path

from . import game
from .memory import GAME_EXE, GameProcess

# Search pattern and original instruction (mov r8d,[r14+000000A0]), 7 bytes
MONEY_READ_PATTERN = "45 8B 86 A0 00 00 00 48"
MONEY_READ_CODE = bytes.fromhex("458B86A0000000")

# Offsets from the player data (r14). All 4-byte integers.
FIELDS: dict[str, tuple[int, str]] = {
    "level": (0x0C, "Level"),
    "xp": (0x10, "Experience"),
    "skill_points": (0x14, "Skill Points"),
    "perk_points": (0x18, "Perk Points"),
    "money": (0xA0, "Money"),
    "score_rifle": (0xB8, "Rifles"),
    "score_handgun": (0xBC, "Handguns"),
    "score_shotgun": (0xC0, "Shotguns"),
    "score_bow": (0xC4, "Bows"),
}


class LiveError(RuntimeError):
    pass


def _plausible(p: GameProcess, base: int) -> bool:
    try:
        level = p.read_value(base + FIELDS["level"][0])
        money = p.read_value(base + FIELDS["money"][0])
    except OSError:
        return False
    return 1 <= level <= 1000 and 0 <= money


# Way 1 (own research, 2026-12-11): a global pointer in the exe points to the
# "game manager"; the player data is at +0x300 in it. Code that loads the pointer
# (mov reg,[rip+disp32]) serves as the search pattern. No hook needed.
MANAGER_PATTERNS = [
    "48 8B 05 ?? ?? ?? ?? 8B 90 4C EE 00 00",
    "48 8B 3D ?? ?? ?? ?? 49 8B F0 48 8B 9F 28 ED 00 00",
]
PLAYER_OFFSET_IN_MANAGER = 0x300


def find_player_data_static(p: GameProcess) -> int | None:
    """Finds the player data through the global pointer; None if that does not work."""
    for pattern in MANAGER_PATTERNS:
        hits = p.scan_module(GAME_EXE, pattern)
        if len(hits) != 1:
            continue
        disp = struct.unpack("<i", p.read(hits[0] + 3, 4))[0]
        try:
            manager = p.read_pointer(hits[0] + 7 + disp)
        except OSError:
            continue
        base = manager + PLAYER_OFFSET_IN_MANAGER
        if manager and _plausible(p, base):
            return base
    return None


def capture_player_data(p: GameProcess, timeout: float = 15.0) -> int:
    """Finds the address of the player data (short code hook, then the original is restored)."""
    hits = p.scan_module(GAME_EXE, MONEY_READ_PATTERN)
    if len(hits) != 1:
        raise LiveError(f"Code location not found uniquely ({len(hits)} matches). "
                        "A game update has probably changed it.")
    base = hook_capture_r14(p, hits[0], timeout)
    if not base:
        raise LiveError("The game did not run the code location. "
                        "Briefly open the map or a menu that shows your money in the game, then try again.")
    if not _plausible(p, base):
        raise LiveError(f"The player data found at {base:#x} does not look plausible.")
    return base


def hook_capture_r14(p: GameProcess, addr: int, timeout: float) -> int:
    """Briefly hooks into `addr` (instruction mov r8d,[r14+A0]) and catches r14; 0 = not executed."""
    if p.read(addr, 7) != MONEY_READ_CODE:
        raise LiveError("The code location is already modified. Is Cheat Engine or another trainer running?")

    # Small piece of code ("code cave"):
    #   mov [slot], r14 ; mov r8d,[r14+A0] ; jmp back
    cave = p.alloc_near(addr)
    slot = cave + 0x80
    code = (b"\x4C\x89\x35" + struct.pack("<i", slot - (cave + 7))
            + MONEY_READ_CODE
            + b"\xE9" + struct.pack("<i", (addr + 7) - (cave + 19)))
    p.write(cave, code)
    p.write(slot, b"\0" * 8)
    jump = b"\xE9" + struct.pack("<i", cave - (addr + 5)) + b"\x90\x90"

    p.patch_code(addr, jump)
    try:
        end = time.monotonic() + timeout
        base = 0
        while time.monotonic() < end:
            base = p.read_pointer(slot)
            if base:
                break
            time.sleep(0.05)
    finally:
        p.patch_code(addr, MONEY_READ_CODE)
    # The code cave stays reserved on purpose (4 KB): if a game thread is inside it
    # right now, freeing it would crash the game.
    return base


class PlayerStats:
    """Reads and writes player values. Remembers the address per game start."""

    def __init__(self, p: GameProcess, cache: Path | None = None):
        self.p = p
        self.cache = cache or (game.data_dir() / "live-cache.json")
        # Order: remembered address, global pointer, short hook as a last resort
        self.base = self._load_cached() or self._capture()

    def _load_cached(self) -> int | None:
        try:
            c = json.loads(self.cache.read_text())
        except (OSError, ValueError):
            return None
        if c.get("pid") == self.p.pid and _plausible(self.p, c.get("base", 0)):
            return c["base"]
        return None

    def _capture(self) -> int:
        base = find_player_data_static(self.p) or capture_player_data(self.p)
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        self.cache.write_text(json.dumps({"pid": self.p.pid, "base": base}))
        return base

    def read_all(self) -> dict[str, int]:
        return {k: self.p.read_value(self.base + off) for k, (off, _) in FIELDS.items()}

    def set(self, field: str, value: int) -> int:
        """Sets a value; returns the old value. Backs up the saves first."""
        if field not in FIELDS:
            raise KeyError(field)
        if not 0 <= value <= 2_000_000_000:
            raise ValueError("Value must be between 0 and 2,000,000,000")
        backup_saves_once()
        addr = self.base + FIELDS[field][0]
        old = self.p.read_value(addr)
        self.p.write_value(addr, value)
        log(f"{FIELDS[field][1]}: {old} -> {value}")
        return old


class CodeSwitch:
    """An on/off feature that swaps a few bytes in the game code (same length,
    no code cave needed). Turning it off writes the original bytes back."""

    def __init__(self, p: GameProcess, pattern: str, offset: int, original: bytes, patched: bytes):
        self.p = p
        hits = p.scan_module(GAME_EXE, pattern)
        if len(hits) != 1:
            raise LiveError(f"Code location not found uniquely ({len(hits)} matches). "
                            "A game update has probably changed it.")
        self.addr = hits[0] + offset
        self.original, self.patched = original, patched
        if self.p.read(self.addr, len(original)) not in (original, patched):
            raise LiveError("The code location is already modified. Is Cheat Engine or another trainer running?")

    @property
    def enabled(self) -> bool:
        return self.p.read(self.addr, len(self.patched)) == self.patched

    def set(self, on: bool) -> None:
        self.p.patch_code(self.addr, self.patched if on else self.original)


_backed_up = False


def backup_saves_once() -> Path | None:
    """Backs up all saves before the first change per program start."""
    global _backed_up
    if _backed_up:
        return None
    target = game.data_dir() / "Backups" / f"Saves {datetime.now():%Y-%m-%d %H-%M-%S}"
    for prof in game.find_saves():
        shutil.copytree(prof.path, target / prof.folder_name)
    _backed_up = True
    return target


LOG_NAME = "Change log.txt"
OLD_LOG_NAME = "Live-Änderungen.txt"  # name until v0.13 (German interface)


def log_path() -> Path:
    """Log of all changes; a log under the old name is renamed once."""
    folder = game.data_dir()
    new, old = folder / LOG_NAME, folder / OLD_LOG_NAME
    if old.exists() and not new.exists():
        try:
            old.rename(new)
        except OSError:
            pass
    return new


def log(line: str) -> None:
    log = log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {line}\n")
