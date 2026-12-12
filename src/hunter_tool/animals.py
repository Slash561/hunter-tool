"""Finds animals in the running game and teleports them (own research, 2026-12-11).

How it works:
- Player position: a small game function returns the address of a data block
  (lea rax,[…]; ret). The player's position is at +0x30 in it.
- Animals: the physics location  mov rax,[rcx+C0]  (also used by the fly mode of the
  Face007 table) is called for every character. A collecting hook briefly records all
  characters. Each character points to an entry (0x90 bytes) in a transform list, with
  the position at +0x30. Animals have two bodies at the same spot.
- Teleport: the game does not take over a new position right away (the animal AI holds
  a standing animal in place). So the target position is written again and again for
  ~2 seconds until the game takes it over. After that the animal moves normally.

Single player only.
"""

from __future__ import annotations

import math
import struct
import time
from dataclasses import dataclass, field

from .hooks import collect, restore_leftover
from .live import LiveError
from .memory import GAME_EXE, GameProcess

PLAYER_BLOCK_PATTERN = ("48 8D 05 ?? ?? ?? ?? C3 CC CC CC CC CC CC CC CC "
                        "48 8B 05 ?? ?? ?? ?? 48 8B 40 60 48 8B 80 50 01 00 00 C3")
PLAYER_POS_OFFSET = 0x30
PHYS_PATTERN = "48 8B 81 C0 00 00 00 4C 8B 40"
PHYS_CODE = bytes.fromhex("488B81C0000000")
PHYS_LEFTOVER_PATTERN = "E9 ?? ?? ?? ?? 90 90 4C 8B 40"  # location with the jump of a collecting hook
RECORD_SIZE = 0x90
RECORD_POS = 0x30

Vec = tuple[float, float, float]


@dataclass
class Animal:
    pos: Vec
    records: list[int] = field(default_factory=list)  # addresses of the positions (+0x30)


def _vec(p: GameProcess, addr: int) -> Vec:
    return struct.unpack("<3f", p.read(addr, 12))


def _ok(v: Vec) -> bool:
    return all(math.isfinite(c) for c in v) and abs(v[1]) > 1.0


class AnimalTools:
    def __init__(self, p: GameProcess):
        self.p = p
        hits = p.scan_module(GAME_EXE, PLAYER_BLOCK_PATTERN)
        phys = p.scan_module(GAME_EXE, PHYS_PATTERN)
        if not phys:  # leftover of an interrupted collecting hook? Then clean up.
            left = p.scan_module(GAME_EXE, PHYS_LEFTOVER_PATTERN)
            if len(left) == 1 and restore_leftover(p, left[0], PHYS_CODE):
                phys = left
        if len(hits) != 1 or len(phys) != 1:
            raise LiveError("Animal code locations not found uniquely. "
                            "A game update has probably changed them.")
        h = hits[0]
        self.player_block = h + 7 + struct.unpack("<i", p.read(h + 3, 4))[0]
        self.phys_addr = phys[0]
        if p.read(self.phys_addr, len(PHYS_CODE)) != PHYS_CODE:
            raise LiveError("The code location is already modified. Is Cheat Engine or another trainer running?")

    def player_pos(self) -> Vec:
        v = _vec(self.p, self.player_block + PLAYER_POS_OFFSET)
        if not _ok(v):
            raise LiveError("Cannot read your position. Are you in a reserve?")
        return v

    def _record_of(self, obj: int) -> int:
        p = self.p
        comp = p.read_pointer(obj + 0xC0)
        world = p.read_pointer(comp + 0x20)
        idx = p.read_value(comp + 0x10)
        arr = p.read_pointer(world + 0x20)
        return arr + idx * RECORD_SIZE + RECORD_POS

    def find_animals(self, center: Vec, radius: float, seconds: float = 1.5) -> list[Animal]:
        """All animals within the radius around `center` (the player is left out)."""
        _, objs = collect(self.p, self.phys_addr, PHYS_CODE, "rcx", seconds)
        player = self.player_pos()
        animals: list[Animal] = []
        for obj in objs:
            try:
                rec = self._record_of(obj)
                v = _vec(self.p, rec)
            except OSError:
                continue
            if not _ok(v) or math.dist(v, player) < 1.5 or math.dist(v, center) > radius:
                continue
            for a in animals:  # second body of the same animal?
                if math.dist(a.pos, v) < 0.5:
                    a.records.append(rec)
                    break
            else:
                animals.append(Animal(v, [rec]))
        return animals

    def teleport(self, animals: list[Animal], point: Vec, duration: float = 3.0) -> int:
        """Places animals around `point`. Returns how many arrived.

        Each animal is only written until the game has taken over the position
        (two checks in a row without writing), so that it is not held in the air
        afterwards."""
        pending = []
        for i, a in enumerate(animals):
            ang = i * 2.39996  # golden angle: evenly spread, no stacks
            r = 3.0 + 2.0 * math.sqrt(i)
            target = (point[0] + r * math.cos(ang), point[1], point[2] + r * math.sin(ang))
            pending.append({"target": target, "data": struct.pack("<3f", *target),
                            "records": a.records, "hits": 0})
        arrived = 0
        end = time.monotonic() + duration
        while pending and time.monotonic() < end:
            for t in pending:
                if t["hits"] == 0:  # only write animals that have not been taken over yet
                    for rec in t["records"]:
                        try:
                            self.p.write(rec, t["data"])
                        except OSError:
                            pass
            time.sleep(0.06)  # wait for several game frames
            still = []
            for t in pending:
                try:
                    # 2 m leeway: an animal may already start walking after arriving
                    there = math.dist(_vec(self.p, t["records"][0]), t["target"]) < 2.0
                except OSError:
                    continue
                t["hits"] = t["hits"] + 1 if there else 0
                if t["hits"] >= 2:
                    arrived += 1
                else:
                    still.append(t)
            pending = still
        return arrived
