"""Live: player switches (ammo, sway, cooldown, speed) and Freeze Animals.

Template: Cheat Engine table "theHunterCotW_F.CT" by Face007 (VGTimes, 2026-01-22,
freely shared), sections INF AMMO, NO SWAY, INSTANT COOLDOWN, PLAYER SPEED.
Checked again for the game build from 2026-12-10 (statically on the exe, 2026-12-12):

- Cooldown: every frame the game subtracts the elapsed time from the remaining time of each
  skill (``subss xmm0,xmm6 ; movss [rbx+F0],xmm0``). We replace the subtraction
  with ``xorps xmm0,xmm0`` → the remaining time becomes 0 at once. Same length, no code cave.
- Sway: a time counter for the scope sway is advanced every frame
  (``movss [rbx],xmm0``). We write 0 instead (like Face007).
- Ammo: two setters of the weapon (virtual functions) write the number of rounds
  in the magazine. Face007 fixes it at 10; we only never let it get smaller
  (confirmed in the game: no more reloading). Since v0.13.7 the ammo stock in the
  inventory stays the same too (own research, see STOCK_PATTERN).
- Speed: Python finds the physics body of the player character (see below), the cave
  multiplies the movement (x and z) of this body by the factor.
- Freeze Animals: the same cave sets the movement of all animal bodies in a list to 0.

All switches can be turned off and on again at any time. Even if Hunter Tool
crashes, it finds the locations again on the next connect (patterns with wildcards)
and can reset them.

Single player only.
"""

from __future__ import annotations

import math
import struct

from .live import CodeSwitch, LiveError
from .memory import GAME_EXE, GameProcess


def _rel(src_next: int, target: int) -> bytes:
    return struct.pack("<i", target - src_next)


def _jmp(src: int, target: int) -> bytes:
    return b"\xE9" + _rel(src + 5, target)


class CaveSwitch:
    """On/off feature with a code cave: while switched on, every location holds
    a jump (E9) into our own code. Turning it off writes the original bytes back.

    `sites`: list of (name, pattern, offset, original bytes). Original bytes = at least
    5 bytes, whole instructions. The pattern must contain these bytes as wildcards.
    `build(cave, addrs)` returns the code of the cave; the code for location i starts at
    ``cave + i * 0x100``, data from ``cave + DATA``.
    """

    DATA = 0x800

    def __init__(self, p: GameProcess, sites: list[tuple[str, str, int, bytes]], build):
        self.p = p
        self.build = build
        self.addrs: list[int] = []
        self.originals: list[bytes] = []
        for name, pattern, offset, original in sites:
            hits = p.scan_module(GAME_EXE, pattern)
            if len(hits) != 1:
                raise LiveError(f"{name}: code location not found uniquely ({len(hits)} matches). "
                                "A game update has probably changed it.")
            addr = hits[0] + offset
            cur = p.read(addr, len(original))
            if cur != original and cur[0] != 0xE9:
                raise LiveError(f"{name}: the code location is already modified. Is Cheat Engine or another trainer running?")
            self.addrs.append(addr)
            self.originals.append(original)
        self.cave: int | None = None
        if self.enabled:
            # still switched on from an earlier Hunter Tool start: find the cave again
            rel = struct.unpack("<i", p.read(self.addrs[0] + 1, 4))[0]
            self.cave = self.addrs[0] + 5 + rel

    @property
    def enabled(self) -> bool:
        return all(self.p.read(a, 1) == b"\xE9" for a in self.addrs)

    def set(self, on: bool) -> None:
        if not on:
            for addr, original in zip(self.addrs, self.originals):
                self.p.patch_code(addr, original)
            return
        if self.enabled:
            return
        if self.cave is None:
            self.cave = self.p.alloc_near(self.addrs[0])
            for a in self.addrs:
                if abs(a - self.cave) > 0x7FFF0000:
                    raise LiveError("Code cave is too far away from the game code")
        self.p.write(self.cave, self.build(self.cave, self.addrs))
        for i, (addr, original) in enumerate(zip(self.addrs, self.originals)):
            self.p.patch_code(addr, _jmp(addr, self.cave + i * 0x100) + b"\x90" * (len(original) - 5))
        # The cave stays reserved, also when switching off (see live.hook_capture_r14).


def _place(parts: dict[int, bytes]) -> bytes:
    """Puts pieces of code at fixed offsets into one block."""
    size = max(o + len(b) for o, b in parts.items())
    out = bytearray(b"\xCC" * size)
    for o, b in parts.items():
        out[o:o + len(b)] = b
    return bytes(out)


# --- Instant Cooldown ---------------------------------------------------------
# movss xmm0,[rbx+F0] ; comiss xmm0,xmm7 ; jbe +C ; subss xmm0,xmm6 ; movss [rbx+F0],xmm0
COOLDOWN_PATTERN = "F3 0F 10 83 F0 00 00 00 0F 2F C7 76 0C ?? ?? ?? ?? F3 0F 11 83 F0 00 00 00"
COOLDOWN_OFFSET = 13
COOLDOWN_ORIGINAL = bytes.fromhex("F30F5CC6")  # subss xmm0,xmm6
COOLDOWN_PATCHED = bytes.fromhex("0F57C090")   # xorps xmm0,xmm0 ; nop


def instant_cooldown(p: GameProcess) -> CodeSwitch:
    return CodeSwitch(p, COOLDOWN_PATTERN, COOLDOWN_OFFSET, COOLDOWN_ORIGINAL, COOLDOWN_PATCHED)


# --- No Sway ------------------------------------------------------------------
# movss xmm1,[r8+24] ; call fmodf ; movss [rbx],xmm0 ; jmp +61 ; movaps xmm1,xmm6 ; addss xmm1,[rdx]
SWAY_SITES = [("Sway", "F3 41 0F 10 48 24 E8 ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? 0F 28 CE F3 0F 58 0A",
               11, bytes.fromhex("F30F1103EB61"))]


def build_sway(cave: int, addrs: list[int]) -> bytes:
    target = addrs[0] + 6 + 0x61  # target of the short jump EB 61
    code = b"\x0F\x57\xC0" + b"\xF3\x0F\x11\x03"  # xorps xmm0,xmm0 ; movss [rbx],xmm0
    return code + _jmp(cave + len(code), target)


def no_sway(p: GameProcess) -> CaveSwitch:
    return CaveSwitch(p, SWAY_SITES, build_sway)


# --- Unlimited Ammo -----------------------------------------------------------
# Two setters right after each other:
#   SetCurrent(this, value): ... mov rax,[r9+220] ; mov [rax+rcx*8+4],edx ; ret   (2 branches)
#   SetByIndex(this, value, index): mov rax,[rcx+220] ; movsxd r8,r8d ; mov [rax+r8*8+4],edx ; ret
AMMO_PATTERN = ("4C 8B 81 E0 02 00 00 4C 8B C9 4C 3B 81 E8 02 00 00 74 22 48 8B 81 F8 02 00 00 "
                "4D 8B 04 C0 41 0F B6 80 A9 00 00 00 0F B6 C8 49 8B 81 20 02 00 00 ?? ?? ?? ?? ?? "
                "32 C0 0F B6 C8 49 8B 81 20 02 00 00 ?? ?? ?? ?? ?? CC CC CC CC CC CC CC CC CC CC "
                "48 8B 81 20 02 00 00 4D 63 C0 ?? ?? ?? ?? ?? ??")
AMMO_SITE = bytes.fromhex("8954C804C3")        # mov [rax+rcx*8+4],edx ; ret
AMMO_INDEX_SITE = bytes.fromhex("428954C004C3")  # mov [rax+r8*8+4],edx ; ret
AMMO_SITES = [
    ("Ammo 1", AMMO_PATTERN, 0x30, AMMO_SITE),
    ("Ammo 2", AMMO_PATTERN, 0x41, AMMO_SITE),
    ("Ammo 3", AMMO_PATTERN, 0x5A, AMMO_INDEX_SITE),
]


def build_ammo(cave: int, addrs: list[int]) -> bytes:
    # Only write if the new value is not smaller (signed).
    by_rcx = (b"\x3B\x54\xC8\x04"        # cmp edx,[rax+rcx*8+4]
              b"\x7C\x04"                # jl  ret
              b"\x89\x54\xC8\x04"        # mov [rax+rcx*8+4],edx
              b"\xC3")                   # ret
    by_r8 = (b"\x42\x3B\x54\xC0\x04"     # cmp edx,[rax+r8*8+4]
             b"\x7C\x05"                 # jl  ret
             b"\x42\x89\x54\xC0\x04"     # mov [rax+r8*8+4],edx
             b"\xC3")                    # ret
    return _place({0x000: by_rcx, 0x100: by_rcx, 0x200: by_r8})


# Ammo stock (own research 2026-12-12, hardware breakpoints while shooting):
# The white number in the game = total in the inventory − magazine. When shooting, the weapon calls
# ConsumeAmmo(this, n) (exe+0x792740): magazine = max(magazine − n, 0) via the
# setter (see above), then RemoveItem(ammo type, n) (exe+0x766530 → exe+0xad1c50,
# subtracts, deletes at 0). We pass 0 instead of n there (``mov edx,edi`` → ``xor edx,edx``).
# Selling, placing etc. do not go through this location.
STOCK_PATTERN = ("48 8B 03 48 8B CB FF 90 98 01 00 00 8B C8 ?? ?? E8 ?? ?? ?? ?? 48 8B 03 48 8B CB "
                 "FF 90 E8 00 00 00 85 C0")
STOCK_OFFSET = 14
STOCK_ORIGINAL = bytes.fromhex("8BD7")  # mov edx,edi
STOCK_PATCHED = bytes.fromhex("31D2")   # xor edx,edx
# Wrong location from v0.13.6 (consumption of the equipped item, not the shot):
# reset it on connect if it is still modified.
OLD_STOCK_PATTERN = ("48 8B 81 00 04 00 00 48 8B D9 48 85 C0 0F 84 ?? ?? ?? ?? 48 8B 0D ?? ?? ?? ?? "
                     "?? ?? ?? 8B 10 48 83 C1 28 E8")
OLD_STOCK = (26, bytes.fromhex("448BC2"), bytes.fromhex("4531C0"))


def _undo_old_stock(p: GameProcess) -> None:
    hits = p.scan_module(GAME_EXE, OLD_STOCK_PATTERN)
    off, original, patched = OLD_STOCK
    if len(hits) == 1 and p.read(hits[0] + off, len(patched)) == patched:
        p.patch_code(hits[0] + off, original)


class UnlimitedAmmo:
    """Unlimited Ammo: magazine (weapon setter, cave) and ammo stock in the inventory
    (CodeSwitch) are switched together."""

    def __init__(self, p: GameProcess):
        self.magazine = CaveSwitch(p, AMMO_SITES, build_ammo)
        _undo_old_stock(p)
        try:
            self.stock = CodeSwitch(p, STOCK_PATTERN, STOCK_OFFSET, STOCK_ORIGINAL, STOCK_PATCHED)
        except LiveError as e:
            raise LiveError(f"Ammo stock: {e}") from None

    @property
    def enabled(self) -> bool:
        return self.magazine.enabled and self.stock.enabled

    def set(self, on: bool) -> None:
        self.magazine.set(on)
        self.stock.set(on)


def unlimited_ammo(p: GameProcess) -> UnlimitedAmmo:
    return UnlimitedAmmo(p)


# --- Super Speed --------------------------------------------------------------
# Own research (2026-12-12, hardware breakpoints while walking): the player character
# ([player+0x170], as for health) has a movement controller at +0x1AD0. Through
# the same chain as for Bring Animals you get to its transform entry (0x90 bytes) and
# from there (+0x68) to the physics body (0x80 bytes) in the list [world+0xE0]. The physics
# moves this body by velocity · time (location below), the character follows it.
# At the same spot there is a second body that is only dragged along; Face007 took
# the first entry of the list, neither is the player in the current build.
SPEED_SITES = [
    # Movement: movaps xmm0,[rsi] ; addps xmm0,xmm8 ; mulps xmm5,xmm6 ; movaps [rbp-30],xmm0
    ("Speed", "0F 28 06 ?? ?? ?? ?? ?? ?? ?? 0F 29 45 D0 0F 29 6E 10", 3,
     bytes.fromhex("410F58C00F59EE")),
]
# test byte [rdi+1AF1],20 ; jne … ; mov rcx,[rdi+Controller] ; lea rdx,[rbp-70] ; call
CONTROLLER_PATTERN = "F6 87 ?? ?? ?? ?? 20 0F 85 ?? ?? ?? ?? 48 8B 8F ?? ?? ?? ?? 48 8D 55 90 E8"
SPEED_SLOT = CaveSwitch.DATA          # physics body of the player (8 bytes, 0 = speed off)
SPEED_VECTOR = CaveSwitch.DATA + 0x10  # factor x, height, factor z, 1 (16-byte aligned)
PHYS_FLAGS = CaveSwitch.DATA + 0x20    # byte 0: speed on, byte 1: animals frozen
FREEZE_LIST = CaveSwitch.DATA + 0x80   # bodies of the frozen animals (8 bytes per body, 0 = end)
FREEZE_MAX = 200                       # fits into the 4 KB cave together with the end marker
SPEED_MAX = 50.0
JUMP_RATIO = 4.0  # height (jump, uphill) grows along: factor / 4, at least 1 (wish: 20× → 5× as high)


def jump_factor(factor: float) -> float:
    """Factor for the vertical movement. The physics computes position + velocity · time;
    if the height is multiplied by k, a jump is k times as high but takes the same time.
    Without it the height stayed at the old pace uphill, and you slid on slopes as if on ice."""
    return max(1.0, factor / JUMP_RATIO)


def build_physics(cave: int, addrs: list[int]) -> bytes:
    """Shared cave for Super Speed and Freeze Animals (same location):
    body of the player → movement times factor; body in the list → movement 0."""
    (b,) = addrs
    slot, vec, lst = cave + SPEED_SLOT, cave + SPEED_VECTOR, cave + FREEZE_LIST
    c = bytearray()
    c += b"\x48\x3B\x35" + _rel(cave + len(c) + 7, slot)    # cmp rsi,[slot]
    c += b"\x75\x0A"                                      # jne list
    c += b"\x44\x0F\x59\x05" + _rel(cave + len(c) + 8, vec)  # mulps xmm8,[vec]  (distance of this frame)
    c += b"\xEB\x1E"                                      # jmp original
    c += b"\x50"                                          # list: push rax
    c += b"\x48\x8D\x05" + _rel(cave + len(c) + 7, lst)     # lea rax,[list]
    c += b"\x48\x83\x38\x00"                              # next: cmp qword [rax],0
    c += b"\x74\x0F"                                      # je done
    c += b"\x48\x3B\x30"                                  # cmp rsi,[rax]
    c += b"\x74\x06"                                      # je freeze
    c += b"\x48\x83\xC0\x08"                              # add rax,8
    c += b"\xEB\xEF"                                      # jmp next
    c += b"\x45\x0F\x57\xC0"                              # freeze: xorps xmm8,xmm8
    c += b"\x58"                                          # done: pop rax
    c += b"\x41\x0F\x58\xC0\x0F\x59\xEE"                  # original: addps xmm0,xmm8 ; mulps xmm5,xmm6
    c += _jmp(cave + len(c), b + 7)
    return _place({0: bytes(c), SPEED_SLOT: b"\0" * 8,
                   SPEED_VECTOR: struct.pack("<4f", 1.0, 1.0, 1.0, 1.0),
                   PHYS_FLAGS: b"\0" * 8, FREEZE_LIST: b"\0" * 8})


build_speed = build_physics  # old name (tests, scripts)


class PhysicsSite(CaveSwitch):
    """The movement location, shared by Super Speed and Freeze Animals.
    The jump into the cave stays as long as at least one of the two is on."""

    SPEED, FREEZE = 0, 1

    def __init__(self, p: GameProcess):
        super().__init__(p, SPEED_SITES, build_physics)
        if self.cave is not None:
            code = build_physics(self.cave, self.addrs)[:SPEED_SLOT]
            if p.read(self.cave, len(code)) != code:
                # cave of an older Hunter Tool version: reset it, rebuild later
                CaveSwitch.set(self, False)
                self.cave = None

    def flag(self, i: int) -> bool:
        return self.enabled and self.p.read(self.cave + PHYS_FLAGS + i, 1) != b"\0"

    def use(self, i: int, on: bool) -> None:
        if on:
            CaveSwitch.set(self, True)  # only builds the cave if the jump is still missing
            self.p.write(self.cave + PHYS_FLAGS + i, b"\1")
        elif self.cave is not None and self.enabled:
            self.p.write(self.cave + PHYS_FLAGS + i, b"\0")
            if self.p.read(self.cave + PHYS_FLAGS, 2) == b"\0\0":
                CaveSwitch.set(self, False)


def physics_site(p: GameProcess) -> PhysicsSite:
    """One shared PhysicsSite per connection to the game."""
    site = getattr(p, "_hunter_physics", None)
    if site is None:
        site = PhysicsSite(p)
        p._hunter_physics = site
    return site


def player_figure(p: GameProcess, glob: int) -> int:
    return p.read_pointer(p.read_pointer(p.read_pointer(glob) + 0x60) + 0x170)


def body_of(p: GameProcess, ctrl: int) -> tuple[int, tuple, int]:
    """Movement controller → (physics body, position, body no.). Same chain as for Bring Animals."""
    comp = p.read_pointer(ctrl + 0xC0)
    idx = struct.unpack("<i", p.read(comp + 0x10, 4))[0]
    world = p.read_pointer(comp + 0x20)
    record = p.read_pointer(world + 0x20) + idx * 0x90
    nr = struct.unpack("<i", p.read(record + 0x68, 4))[0]
    pos = struct.unpack("<3f", p.read(record + 0x30, 12))
    if not (0 <= idx < 100000 and 0 <= nr < 100000):
        raise OSError("invalid body")
    entry = p.read_pointer(world + 0xE0) + nr * 0x80
    at = struct.unpack("<3f", p.read(entry, 12))
    if not all(map(math.isfinite, pos)) or math.dist(pos, at) > 5.0:
        raise OSError("body does not match the character")
    return entry, pos, nr


class SuperSpeed:
    """Super Speed with an adjustable factor (1–50); jumping and uphill grow along."""

    def __init__(self, p: GameProcess):
        self.p = p
        self.site = physics_site(p)
        self.glob = _player_global(p)
        hits = p.scan_module(GAME_EXE, CONTROLLER_PATTERN)
        if len(hits) != 1:
            raise LiveError(f"Movement controller not found uniquely ({len(hits)} matches).")
        self.ctrl_offset = struct.unpack("<i", p.read(hits[0] + 16, 4))[0]
        self.factor = self.read_factor() if self.enabled else 5.0

    @property
    def cave(self) -> int | None:
        return self.site.cave

    @property
    def enabled(self) -> bool:
        return self.site.flag(PhysicsSite.SPEED)

    def read_factor(self) -> float:
        return round(struct.unpack("<f", self.p.read(self.cave + SPEED_VECTOR, 4))[0], 2)

    def set(self, on: bool) -> None:
        if on:
            entry = self.player_body()  # check first: error if the player cannot be found
            self.site.use(PhysicsSite.SPEED, True)
            self.set_factor(self.factor)
            self.p.write(self.cave + SPEED_SLOT, struct.pack("<Q", entry))
            return
        if self.cave is not None and self.site.enabled:
            self.p.write(self.cave + SPEED_SLOT, b"\0" * 8)  # first: stop speeding up the player
        self.site.use(PhysicsSite.SPEED, False)

    def set_factor(self, factor: float) -> None:
        self.factor = max(1.0, min(SPEED_MAX, float(factor)))
        if self.enabled:
            self.p.write(self.cave + SPEED_VECTOR,
                         struct.pack("<4f", self.factor, jump_factor(self.factor), self.factor, 1.0))

    def player_body(self) -> int:
        """Address of the physics body that moves the player."""
        p = self.p
        try:
            figure = player_figure(p, self.glob)
            return body_of(p, p.read_pointer(figure + self.ctrl_offset))[0]
        except OSError:
            raise LiveError("Player character not found. Are you already in a reserve?") from None

    def track(self) -> bool:
        """Registers the player body. True if found."""
        if not self.enabled:
            return False
        try:
            entry = self.player_body()
        except LiveError:
            return False
        if self.p.read_pointer(self.cave + SPEED_SLOT) != entry:
            self.p.write(self.cave + SPEED_SLOT, struct.pack("<Q", entry))
        return True

    def maintain(self) -> None:
        """Call regularly: finds the player again after a reserve change or reload."""
        self.track()


# --- Freeze Animals -------------------------------------------------------------
# Own research (2026-12-12, confirmed in the game): in the shared cave the
# movement of the animal bodies is set to 0. The animal AI does not notice, so they
# walk on right away when switched off (unlike "freeze animals" from v0.5, which
# blocked the path target). Scared animals run in place meanwhile.
# The animals are found by a short collecting hook (as for Bring Animals): movement controller →
# character [ctrl+0x28] → body. The own character and the hunting dog (character+0x560 = 2,
# wild animals 1, player 1; stable over a longer time) are left out.
FIGURE_OF_CTRL = 0x28
FIGURE_KIND = 0x560
KIND_DOG = 2
FREEZE_REFRESH = 3.0  # seconds between two searches for animals


class FreezeAnimals:
    """Switch "Freeze Animals". Searches the animals again in the background every few seconds."""

    def __init__(self, p: GameProcess):
        from . import animals
        self.p = p
        self.site = physics_site(p)
        self.glob = _player_global(p)
        self.tools = animals.AnimalTools(p)
        self.count = 0
        self._stop = None
        self._thread = None
        if self.enabled:  # still switched on from an earlier start
            self._start()

    @property
    def enabled(self) -> bool:
        return self.site.flag(PhysicsSite.FREEZE)

    def bodies(self) -> list[int]:
        """Physics bodies of all animals nearby, without player and dog."""
        from . import animals
        from .hooks import collect
        p = self.p
        me = player_figure(p, self.glob)
        _, ctrls = collect(p, self.tools.phys_addr, animals.PHYS_CODE, "rcx", 1.5)
        out = []
        for ctrl in ctrls:
            try:
                fig = p.read_pointer(ctrl + FIGURE_OF_CTRL)
                if fig == me or struct.unpack("<I", p.read(fig + FIGURE_KIND, 4))[0] == KIND_DOG:
                    continue
                out.append(body_of(p, ctrl)[0])
            except OSError:
                continue
        return out[:FREEZE_MAX]

    def _write(self, bodies: list[int]) -> None:
        if self.site.cave is not None:
            self.p.write(self.site.cave + FREEZE_LIST, struct.pack(f"<{len(bodies) + 1}Q", *bodies, 0))
        self.count = len(bodies)

    def refresh(self) -> None:
        if self.enabled:
            self._write(self.bodies())

    def _start(self) -> None:
        import threading
        stop = self._stop = threading.Event()

        def run() -> None:
            while not stop.is_set():
                try:
                    if not self.enabled:
                        break
                    self._write(self.bodies())
                except (OSError, LiveError, RuntimeError):
                    pass  # game in the menu or busy: next time
                stop.wait(FREEZE_REFRESH)

        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()

    def set(self, on: bool) -> None:
        if on:
            try:
                player_figure(self.p, self.glob)
            except OSError:
                raise LiveError("Player character not found. Are you already in a reserve?") from None
            self.site.use(PhysicsSite.FREEZE, True)
            self._write([])  # the first search runs right away in the background (takes 1.5 s)
            if self._stop is None or self._stop.is_set():
                self._start()
            return
        if self._stop is not None:
            self._stop.set()
            # Wait for a running search: if Hunter Tool is closed in the middle of it, the jump
            # of the collecting hook stays behind (happened in v0.13.5, Bring Animals stopped working).
            if self._thread is not None and self._thread.is_alive():
                self._thread.join(timeout=4.0)
        if self.site.cave is not None and self.site.enabled:
            self._write([])
        self.site.use(PhysicsSite.FREEZE, False)
        self.count = 0


# --- Unlimited Health -----------------------------------------------------------
# Own research (2026-12-12): the skill "maximum health"
# (CSkillComponentSetPlayerMaxHealth) leads to the player object: [[global]+0x60] = player,
# [player+0x170] = character with health as a 16-bit number (max +0x1B8, current +0x220,
# previous +0x222, "knocked out" +0x21C). All changes go through SetHealth(this, new)
# (virtual function, slot 18); healing calls it too. For the player we only let
# values through that are not smaller. Animals have their own health system.
PLAYER_GLOBAL_PATTERN = "48 8B 05 ?? ?? ?? ?? 48 8B F9 48 8B 58 60 48 85 DB 74 ?? 48 8B 8B 70 01 00 00"
HEALTH_SITES = [("Health", "?? ?? ?? ?? ?? ?? 0F B7 81 20 02 00 00 48 8B D9 66 3B D0 75 0D 66 3B 81 22 02 00 00",
                 0, bytes.fromhex("405348 83EC50".replace(" ", "")))]
HEALTH_MAX, HEALTH_CUR = 0x1B8, 0x220


def _player_global(p: GameProcess) -> int:
    hits = p.scan_module(GAME_EXE, PLAYER_GLOBAL_PATTERN)
    if len(hits) != 1:
        raise LiveError(f"Player pointer not found uniquely ({len(hits)} matches).")
    return hits[0] + 7 + struct.unpack("<i", p.read(hits[0] + 3, 4))[0]


def build_health(glob: int):
    def build(cave: int, addrs: list[int]) -> bytes:
        site = addrs[0]
        c = bytearray()
        c += b"\x66\x3B\x91\x20\x02\x00\x00"                 # cmp dx,[rcx+220]
        c += b"\x7D\x22"                                     # jge original (not less)
        c += b"\x50"                                         # push rax
        c += b"\x48\x8B\x05" + _rel(cave + len(c) + 7, glob)  # mov rax,[global]
        c += b"\x48\x85\xC0\x74\x14"                         # test rax,rax ; jz other
        c += b"\x48\x8B\x40\x60\x48\x85\xC0\x74\x0B"         # mov rax,[rax+60] ; test ; jz other
        c += b"\x48\x3B\x88\x70\x01\x00\x00"                 # cmp rcx,[rax+170]
        c += b"\x75\x02"                                     # jne other
        c += b"\x58\xC3"                                     # pop rax ; ret  (discard the damage)
        c += b"\x58"                                         # other: pop rax
        c += HEALTH_SITES[0][3]                              # original: push rbx ; sub rsp,50
        c += _jmp(cave + len(c), site + 6)
        return bytes(c)
    return build


class UnlimitedHealth(CaveSwitch):
    """Unlimited Health: damage to the player is discarded, healing still works."""

    def __init__(self, p: GameProcess):
        self.glob = _player_global(p)
        super().__init__(p, HEALTH_SITES, build_health(self.glob))

    def figure(self) -> int:
        player = self.p.read_pointer(self.p.read_pointer(self.glob) + 0x60)
        return self.p.read_pointer(player + 0x170)

    def health(self) -> tuple[int, int]:
        """(current, maximum)"""
        f = self.figure()
        return (struct.unpack("<h", self.p.read(f + HEALTH_CUR, 2))[0],
                struct.unpack("<h", self.p.read(f + HEALTH_MAX, 2))[0])

    def set(self, on: bool) -> None:
        super().set(on)
        if on:
            try:  # heal fully once when switching on
                cur, mx = self.health()
                if 0 < cur < mx:
                    self.p.write(self.figure() + HEALTH_CUR, struct.pack("<h", mx))
            except OSError:
                pass


# --- More Tents and Stands ----------------------------------------------------
# Own research (2026-12-12): when a reserve loads, the game reads
# settings/hp_settings/reserve_<n>.bin `max_count` (hash 0x8FFF70CE) per structure type and
# registers it with a manager: [[global]+offset]+0xA0 = list with entries of 0x20
# bytes (list of item hashes, then the limit as int32 at +0x18). When placing,
# the game compares with this list ("No more structures of this type allowed"),
# changes take effect right away. On every reserve change the game rebuilds the list.
DEPLOY_PATTERN = "48 8B 0D ?? ?? ?? ?? 48 81 C1 ?? ?? ?? ?? 45 8B C6 48 8D 54 24 70 E8"
DEPLOY_LIST = 0xA0
DEPLOY_ENTRY = 0x20
DEPLOY_LIMIT = 999
DEPLOY_MIN = 2  # limit 1 (remote caller) stays as it is


class MoreDeployables:
    """Switch "More Tents and Stands": limits per reserve to 999.

    The original values are also stored in ``deployables-cache.json`` (with PID), so that
    Hunter Tool can reset them even after a crash while switched on."""

    def __init__(self, p: GameProcess, cache=None):
        from . import game
        self.p = p
        self.cache = cache or (game.data_dir() / "deployables-cache.json")
        hits = p.scan_module(GAME_EXE, DEPLOY_PATTERN)
        if len(hits) != 1:
            raise LiveError(f"Structure limits: code location not found uniquely ({len(hits)} matches). "
                            "A game update has probably changed it.")
        h = hits[0]
        self.glob = h + 7 + struct.unpack("<i", p.read(h + 3, 4))[0]
        self.offset = struct.unpack("<i", p.read(h + 10, 4))[0]
        self.originals: dict[int, int] = self._load_cache()
        try:  # still switched on from an earlier Hunter Tool start?
            self.want = self.enabled
        except OSError:
            self.want = False

    def entries(self) -> list[int]:
        """Addresses of the limits in the current reserve (empty in the main menu)."""
        mgr = self.p.read_pointer(self.glob)
        if not mgr:
            return []
        begin, end = struct.unpack("<QQ", self.p.read(mgr + self.offset + DEPLOY_LIST, 16))
        n = (end - begin) // DEPLOY_ENTRY
        if not begin or end < begin or n > 256:
            return []
        return [begin + i * DEPLOY_ENTRY + 0x18 for i in range(n)]

    def _read(self, addr: int) -> int:
        return struct.unpack("<i", self.p.read(addr, 4))[0]

    def _load_cache(self) -> dict[int, int]:
        import json
        try:
            c = json.loads(self.cache.read_text())
        except (OSError, ValueError):
            return {}
        if c.get("pid") != self.p.pid:
            return {}
        return {int(a, 16): v for a, v in c["originals"].items()}

    def _save_cache(self) -> None:
        import json
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        self.cache.write_text(json.dumps({"pid": self.p.pid,
                                          "originals": {hex(a): v for a, v in self.originals.items()}}))

    @property
    def enabled(self) -> bool:
        changed = [a for a in self.entries() if a in self.originals]
        return bool(changed) and all(self._read(a) == DEPLOY_LIMIT for a in changed)

    def _apply(self) -> None:
        entries = self.entries()
        # forget the entries of an earlier reserve (list rebuilt)
        self.originals = {a: v for a, v in self.originals.items() if a in entries}
        for a in entries:
            cur = self._read(a)
            if a not in self.originals and DEPLOY_MIN <= cur < DEPLOY_LIMIT:
                self.originals[a] = cur
            if a in self.originals and cur != DEPLOY_LIMIT:
                self.p.write(a, struct.pack("<i", DEPLOY_LIMIT))
        self._save_cache()

    def set(self, on: bool) -> None:
        self.want = on
        if on:
            if not self.entries():
                raise LiveError("No structure limits found. Are you already in a reserve?")
            self._apply()
            return
        entries = set(self.entries())
        for a, v in self.originals.items():
            if a in entries and self._read(a) == DEPLOY_LIMIT:
                self.p.write(a, struct.pack("<i", v))
        self.originals = {}
        self._save_cache()

    def maintain(self) -> None:
        """Call regularly: after a reserve change, raise the new limits again."""
        if self.want and self.entries() and not self.enabled:
            self._apply()


# --- all together ---------------------------------------------------------------
# (key, title, description, factory)
SWITCHES = [
    ("health", "Unlimited Health", "Falls and predators can't hurt you.", UnlimitedHealth),
    ("ammo", "Unlimited Ammo", "Your magazine and your ammo stock stay full. No reloading.", unlimited_ammo),
    ("sway", "No Sway", "Your scope stays steady in every stance.", no_sway),
    ("cooldown", "Instant Cooldown", "Skills with a cooldown are ready again right away.", instant_cooldown),
    ("deploy", "More Tents and Stands",
     f"Tents, ground blinds, tree stands, feeders and decoys: up to {DEPLOY_LIMIT} per reserve.",
     MoreDeployables),
    ("speed", "Super Speed", "You move faster in every stance and jump higher.", SuperSpeed),
    # shown on the page in the section "Animals", not with the gameplay cheats
    ("freeze", "Freeze Animals", "Animals near you stay where they are. Your dog keeps moving.",
     FreezeAnimals),
]
ANIMAL_SWITCHES = ("freeze",)


def load_switches(p: GameProcess) -> tuple[dict, dict[str, str]]:
    """Searches all switches. Returns (key → switch, key → error text)."""
    found, errors = {}, {}
    for key, _, _, factory in SWITCHES:
        try:
            found[key] = factory(p)
        except (LiveError, OSError) as e:
            errors[key] = str(e)
    return found, errors
