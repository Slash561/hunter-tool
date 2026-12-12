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


# --- small assembler with labels (for the larger caves) -------------------------
def _asm(origin: int, items: list) -> bytes:
    """Items: bytes | ("L", name) | ("j8", opcode, name) short jump | ("j32", 0x8?, name) near jcc |
    ("jmpl", name) near jmp to a label |
    ("rip", prefix, target, imm) instruction with a RIP-relative operand | ("jmp", target)."""
    def size(it):
        if isinstance(it, (bytes, bytearray)):
            return len(it)
        fixed = {"L": 0, "j8": 2, "j32": 6, "jmp": 5, "jmpl": 5}
        return fixed[it[0]] if it[0] in fixed else len(it[1]) + 4 + len(it[3])
    labels, pos = {}, origin
    for it in items:
        if not isinstance(it, (bytes, bytearray)) and it[0] == "L":
            labels[it[1]] = pos
        pos += size(it)
    out, pos = bytearray(), origin
    for it in items:
        n = size(it)
        if isinstance(it, (bytes, bytearray)):
            out += it
        elif it[0] == "j8":
            rel = labels[it[2]] - (pos + 2)
            if not -128 <= rel <= 127:
                raise ValueError(f"short jump to {it[2]} too far")
            out += bytes([it[1], rel & 0xFF])
        elif it[0] == "j32":
            out += bytes([0x0F, it[1]]) + _rel(pos + 6, labels[it[2]])
        elif it[0] == "jmp":
            out += _jmp(pos, it[1])
        elif it[0] == "jmpl":
            out += _jmp(pos, labels[it[1]])
        elif it[0] == "rip":
            out += it[1] + _rel(pos + n, it[2]) + it[3]
        pos += n
    return bytes(out)


# --- shared movement location: Freeze Animals and Walk on Water -----------------
# Own research (2026-12-12, hardware breakpoints while walking): the player character
# ([player+0x170], as for health) has a movement controller at +0x1AD0. Through
# the same chain as for Bring Animals you get to its transform entry (0x90 bytes) and
# from there (+0x68) to the physics body (0x80 bytes) in the list [world+0xE0]. The physics
# (Havok) moves each body by velocity · time at the location below (rsi = body).
SPEED_SITES = [  # (old name: up to v1.2 Super Speed multiplied the movement here)
    # Movement: movaps xmm0,[rsi] ; addps xmm0,xmm8 ; mulps xmm5,xmm6 ; movaps [rbp-30],xmm0
    ("Movement", "0F 28 06 ?? ?? ?? ?? ?? ?? ?? 0F 29 45 D0 0F 29 6E 10", 3,
     bytes.fromhex("410F58C00F59EE")),
]
# test byte [rdi+1AF1],20 ; jne … ; mov rcx,[rdi+Controller] ; lea rdx,[rbp-70] ; call
CONTROLLER_PATTERN = "F6 87 ?? ?? ?? ?? 20 0F 85 ?? ?? ?? ?? 48 8B 8F ?? ?? ?? ?? 48 8D 55 90 E8"
PLAYER_SLOT = CaveSwitch.DATA          # physics body of the player (8 bytes)
LEVEL_SLOT = CaveSwitch.DATA + 0x08    # address of the water level at the player (float, wave height after it)
WATER_HEIGHT = CaveSwitch.DATA + 0x10  # body centre above the feet (float)
WATER_TOLERANCE = CaveSwitch.DATA + 0x14  # standing on the water: at most this much above the surface (negative float)
ON_WATER = CaveSwitch.DATA + 0x18      # byte: 1 = the player stands on the water (read by the ground cave)
PHYS_FLAGS = CaveSwitch.DATA + 0x20    # byte 0: unused (Super Speed up to v1.2), 1: animals frozen, 2: walk on water
PHYS_TEMP = CaveSwitch.DATA + 0x40     # 16 bytes scratch (16-byte aligned)
FREEZE_LIST = CaveSwitch.DATA + 0x80   # bodies of the frozen animals (8 bytes per body, 0 = end)
FREEZE_MAX = 200                       # fits into the 4 KB cave together with the end marker

# Walk on Water (own research 2026-12-12): every tick the character asks the water manager
# for the water level at its position (vtable+8) and stores it in the character
# ([figure+0x2434], wave height at +0x2438; "feet above the water" at +0x242c, negative
# means swimming). The pattern below finds the offset of the level.
WATER_PATTERN = "FF 50 08 F3 0F 10 54 24 34 0F 57 FF 0F 28 CA F3 0F 11 83 ?? ?? ?? ?? F3 0F 5C C8"
WATER_BODY_HEIGHT = 1.0  # the body centre is 1 m above the feet (measured)
WATER_STAND = 0.1        # up to 10 cm above the surface still counts as standing on it (waves)


def build_physics(cave: int, addrs: list[int]) -> bytes:
    """Shared cave at the movement location:
    - player body and walk on water on: the new height never goes below the water surface,
      downward speed is then dropped;
    - body in the freeze list: movement 0."""
    (b,) = addrs
    items = [
        ("rip", b"\x48\x3B\x35", cave + PLAYER_SLOT, b""),       # cmp rsi,[player]
        ("j32", 0x85, "list"),                                   # jne list
        ("rip", b"\xF6\x05", cave + PHYS_FLAGS + 2, b"\x01"),    # test byte [water],1
        ("j32", 0x84, "orig"),                                   # jz original
        b"\x50",                                                 # push rax
        ("rip", b"\x48\x8B\x05", cave + LEVEL_SLOT, b""),        # mov rax,[level]
        b"\x48\x85\xC0",                                         # test rax,rax
        ("j8", 0x74, "pop"),                                     # jz pop
        b"\x48\x83\xEC\x10", b"\x0F\x11\x0C\x24",                # sub rsp,10 ; movups [rsp],xmm1
        b"\xF3\x0F\x10\x08",                                     # movss xmm1,[rax]        level
        b"\xF3\x0F\x58\x48\x04",                                 # addss xmm1,[rax+4]      + wave
        ("rip", b"\xF3\x0F\x58\x0D", cave + WATER_HEIGHT, b""),  # addss xmm1,[height]     surface for the body
        b"\xF3\x0F\x5C\x4E\x04",                                 # subss xmm1,[rsi+4]      = smallest allowed step
        ("rip", b"\xC6\x05", cave + ON_WATER, b"\x00"),           # mov byte [on water],0
        ("rip", b"\x0F\x2F\x0D", cave + WATER_TOLERANCE, b""),    # comiss xmm1,[tolerance]
        ("j8", 0x76, "air"),                                     # jbe (more than 10 cm above: in the air)
        ("rip", b"\xC6\x05", cave + ON_WATER, b"\x01"),           # mov byte [on water],1
        ("L", "air"),
        ("rip", b"\x44\x0F\x29\x05", cave + PHYS_TEMP, b""),     # movaps [temp],xmm8
        ("rip", b"\x0F\x2F\x0D", cave + PHYS_TEMP + 4, b""),     # comiss xmm1,[temp+4]
        ("j8", 0x76, "restore"),                                 # jbe restore (not below the water)
        ("rip", b"\xF3\x0F\x11\x0D", cave + PHYS_TEMP + 4, b""), # movss [temp+4],xmm1
        ("rip", b"\x44\x0F\x28\x05", cave + PHYS_TEMP, b""),     # movaps xmm8,[temp]
        b"\x0F\x57\xC9",                                         # xorps xmm1,xmm1
        b"\x0F\x2F\x4E\x64", ("j8", 0x76, "v2"),                 # comiss xmm1,[rsi+64] ; jbe
        b"\xF3\x0F\x11\x4E\x64",                                 # movss [rsi+64],xmm1   (falling speed 0)
        ("L", "v2"),
        b"\x0F\x2F\x4E\x44", ("j8", 0x76, "restore"),            # comiss xmm1,[rsi+44] ; jbe
        b"\xF3\x0F\x11\x4E\x44",                                 # movss [rsi+44],xmm1
        ("L", "restore"),
        b"\x0F\x10\x0C\x24", b"\x48\x83\xC4\x10",                # movups xmm1,[rsp] ; add rsp,10
        ("L", "pop"), b"\x58",                                   # pop rax
        ("jmpl", "orig"),
        ("L", "list"), b"\x50",                                  # push rax
        ("rip", b"\x48\x8D\x05", cave + FREEZE_LIST, b""),       # lea rax,[list]
        ("L", "next"), b"\x48\x83\x38\x00",                      # cmp qword [rax],0
        ("j8", 0x74, "done"),
        b"\x48\x3B\x30", ("j8", 0x74, "freeze"),                 # cmp rsi,[rax] ; je freeze
        b"\x48\x83\xC0\x08", ("j8", 0xEB, "next"),               # add rax,8 ; jmp next
        ("L", "freeze"), b"\x45\x0F\x57\xC0",                    # xorps xmm8,xmm8
        ("L", "done"), b"\x58",                                  # pop rax
        ("L", "orig"), b"\x41\x0F\x58\xC0\x0F\x59\xEE",          # addps xmm0,xmm8 ; mulps xmm5,xmm6
        ("jmp", b + 7),
    ]
    return _place({0: _asm(cave, items), PLAYER_SLOT: b"\0" * 16,
                   WATER_HEIGHT: struct.pack("<ff", WATER_BODY_HEIGHT, -WATER_STAND), ON_WATER: b"\0" * 8,
                   PHYS_FLAGS: b"\0" * 8, PHYS_TEMP: b"\0" * 16, FREEZE_LIST: b"\0" * 8})


class PhysicsSite(CaveSwitch):
    """The movement location, shared by Freeze Animals and Walk on Water.
    The jump into the cave stays as long as at least one of them is on."""

    FREEZE, WATER = 1, 2

    def __init__(self, p: GameProcess):
        super().__init__(p, SPEED_SITES, build_physics)
        if self.cave is not None:
            code = build_physics(self.cave, self.addrs)[:PLAYER_SLOT]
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
            if self.p.read(self.cave + PHYS_FLAGS, 3) == b"\0\0\0":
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


def _controller_offset(p: GameProcess) -> int:
    hits = p.scan_module(GAME_EXE, CONTROLLER_PATTERN)
    if len(hits) != 1:
        raise LiveError(f"Movement controller not found uniquely ({len(hits)} matches).")
    return struct.unpack("<i", p.read(hits[0] + 16, 4))[0]


class _PlayerParts:
    """Finds character, movement controller and physics body of the player."""

    def __init__(self, p: GameProcess):
        self.p = p
        self.glob = _player_global(p)
        self.ctrl_offset = _controller_offset(p)

    def find(self) -> tuple[int, int, int]:
        """(character, controller, physics body); LiveError if not in a reserve."""
        p = self.p
        try:
            figure = player_figure(p, self.glob)
            ctrl = p.read_pointer(figure + self.ctrl_offset)
            return figure, ctrl, body_of(p, ctrl)[0]
        except OSError:
            raise LiveError("Player character not found. Are you already in a reserve?") from None


# --- Super Speed --------------------------------------------------------------
# Own research (2026-12-12/13, v1.3). Up to v1.2 the movement of the physics body was
# multiplied (location above). The physics then still believed the player was slow:
# at 20× you ended up deep in a rock after one frame and were pushed out hard, and
# sliding on slopes (gravity) was multiplied as well.
# Now: every frame the game writes the velocity it wants for the player into the movement
# controller ([ctrl+0x3C], exe+0x6fcb82); the controller update (exe+0x25a7c0) copies it into
# the input of Havok's hknpCharacterRigidBody. We multiply this copy, so Havok moves the player
# at the real higher velocity (collisions work, gravity stays normal).
# The game computes the next wanted velocity from the measured one (GetVelocity of the
# controller, exe+0x23c5b0, reads [body+0x40]); multiplying alone made the speed run away
# within a fraction of a second. So for the player GetVelocity returns the measured velocity
# divided by the factor: the game sees its normal pace.
# The start of GetVelocity is the location of the collecting hook (Bring Animals, Freeze
# Animals), so we patch further down, where the body address is in r9+rcx.
SPEED_INPUT = bytes.fromhex("0F295D70") + bytes.fromhex("4C8B8BC0000000")  # movaps [rbp+70],xmm3 ; mov r9,[rbx+C0]
SPEED_MEASURED = bytes.fromhex("418B440948") + bytes.fromhex("894208")     # mov eax,[r9+rcx+48] ; mov [rdx+8],eax
SPEED_SITES_V2 = [
    ("Speed input", "0F 14 D9 0F 16 DD ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? 4D 8B 41 20 49 63 41 10", 6, SPEED_INPUT),
    ("Speed measure", "4C 8B 40 20 48 63 40 10 48 8D 0C C0 49 8B 40 20 48 03 C9 4C 63 4C C8 68 49 8B 88 E0 00 00 00 "
                      "49 C1 E1 07 41 8B 44 09 40 89 02 41 8B 44 09 44 89 42 04 ?? ?? ?? ?? ?? ?? ?? ?? 48 8B C2 C3",
     0x32, SPEED_MEASURED),
]
SPEED_CTRL = CaveSwitch.DATA          # movement controller of the player (8 bytes)
SPEED_BODY = CaveSwitch.DATA + 0x08   # physics body of the player (8 bytes)
SPEED_VECTOR = CaveSwitch.DATA + 0x10  # factor x, height, factor z, 1 (16-byte aligned)
SPEED_INVERSE = CaveSwitch.DATA + 0x20  # 1 / the same
SPEED_MAX = 50.0
JUMP_RATIO = 4.0  # jump height grows along: factor / 4, at least 1 (wish: 20× → 5× as high)


def jump_factor(factor: float) -> float:
    """Factor for the vertical velocity. The jump height grows with the square of the
    take-off velocity, so for a jump factor/4 times as high the velocity gets the root of it.
    (Tested in the game at 3× all directions: the jump was far too high.)"""
    return math.sqrt(max(1.0, factor / JUMP_RATIO))


def build_speed(cave: int, addrs: list[int]) -> bytes:
    a_in, a_measure = addrs
    first = _asm(cave, [
        ("rip", b"\x48\x3B\x1D", cave + SPEED_CTRL, b""),     # cmp rbx,[ctrl]
        ("j8", 0x75, "orig"),                                  # jne original
        ("rip", b"\x0F\x59\x1D", cave + SPEED_VECTOR, b""),   # mulps xmm3,[vector]
        ("L", "orig"), SPEED_INPUT,
        ("jmp", a_in + len(SPEED_INPUT)),
    ])
    at = cave + 0x100
    items = [SPEED_MEASURED,
             b"\x4A\x8D\x04\x09",                                       # lea rax,[rcx+r9]
             ("rip", b"\x48\x3B\x05", cave + SPEED_BODY, b""),          # cmp rax,[body]
             ("j8", 0x75, "back"),
             b"\x48\x83\xEC\x10", b"\x0F\x11\x04\x24"]                  # sub rsp,10 ; movups [rsp],xmm0
    for i in range(3):
        items += [b"\xF3\x0F\x10\x42" + bytes([4 * i]),                 # movss xmm0,[rdx+i]
                  ("rip", b"\xF3\x0F\x59\x05", cave + SPEED_INVERSE + 4 * i, b""),  # mulss xmm0,[inverse+i]
                  b"\xF3\x0F\x11\x42" + bytes([4 * i])]                 # movss [rdx+i],xmm0
    items += [b"\x0F\x10\x04\x24", b"\x48\x83\xC4\x10",                 # movups xmm0,[rsp] ; add rsp,10
              ("L", "back"), ("jmp", a_measure + len(SPEED_MEASURED))]
    return _place({0: first, 0x100: _asm(at, items), SPEED_CTRL: b"\0" * 16,
                   SPEED_VECTOR: struct.pack("<4f", 1, 1, 1, 1), SPEED_INVERSE: struct.pack("<4f", 1, 1, 1, 1)})


class SuperSpeed(CaveSwitch):
    """Super Speed with an adjustable factor (1–50); the jump grows along."""

    def __init__(self, p: GameProcess):
        super().__init__(p, SPEED_SITES_V2, build_speed)
        self.parts = _PlayerParts(p)
        if self.enabled:  # cave of another version: reset it, rebuild later
            code = build_speed(self.cave, self.addrs)[:SPEED_CTRL]
            if p.read(self.cave, len(code)) != code:
                CaveSwitch.set(self, False)
                self.cave = None
        self.factor = self.read_factor() if self.enabled else 5.0
        # Up to v1.2 Super Speed sat in the shared movement cave: PhysicsSite resets
        # such an old cave when it is created.
        physics_site(p)

    def read_factor(self) -> float:
        return round(struct.unpack("<f", self.p.read(self.cave + SPEED_VECTOR, 4))[0], 2)

    def set(self, on: bool) -> None:
        if on:
            _, ctrl, body = self.parts.find()  # check first: error if the player cannot be found
            super().set(True)
            self.set_factor(self.factor)
            self.p.write(self.cave + SPEED_CTRL, struct.pack("<QQ", ctrl, body))
            return
        if self.cave is not None and self.enabled:
            self.p.write(self.cave + SPEED_CTRL, b"\0" * 16)
        super().set(False)

    def set_factor(self, factor: float) -> None:
        self.factor = max(1.0, min(SPEED_MAX, float(factor)))
        if self.enabled:
            f, h = self.factor, jump_factor(self.factor)
            self.p.write(self.cave + SPEED_VECTOR, struct.pack("<8f", f, h, f, 1.0, 1 / f, 1 / h, 1 / f, 1.0))

    def track(self) -> bool:
        """Registers controller and body of the player. True if found."""
        if not self.enabled:
            return False
        try:
            _, ctrl, body = self.parts.find()
        except LiveError:
            return False
        if self.p.read(self.cave + SPEED_CTRL, 16) != struct.pack("<QQ", ctrl, body):
            self.p.write(self.cave + SPEED_CTRL, struct.pack("<QQ", ctrl, body))
        return True

    def maintain(self) -> None:
        """Call regularly: finds the player again after a reserve change or reload."""
        self.track()


# --- Walk on Water --------------------------------------------------------------
# The shared movement cave keeps the player on the surface (see build_physics). Havok
# then thinks the player is in the air: no braking, he kept running after letting go
# of the key ("like on ice", tested 2026-12-13). The game asks IsOnGround(controller)
# (exe+0x240b20: support state [ctrl+0x61] == 2, 5 callers, all character code, e.g. the
# braking at exe+0x6fc6be). For the player on the water it answers yes.
# Jumping is decided by Havok's character state machine: the controller update passes
# "supported" (2) or not (0) in its input (exe+0x25a9d7, from [ctrl+0x61]). On the water we
# pass 2 as well (found with read breakpoints on [ctrl+0x61] while jumping, 2026-12-13).
GROUND_SITES = [("On ground", "?? ?? ?? ?? ?? ?? ?? ?? CC CC CC CC CC CC CC CC 80 B9 ?? ?? 00 00 00 74 ?? "
                 "4C 63 89 ?? ?? 00 00 45 32 C0", 0, bytes.fromhex("807961020F94C0C3")),
                ("Supported", "?? ?? ?? ?? ?? ?? ?? ?? ?? ?? ?? 40 88 75 F1 41 0F B6 46 01 88 45 B8", 0,
                 bytes.fromhex("B802000000384361 0F44F0".replace(" ", "")))]
GROUND_CTRL = CaveSwitch.DATA          # movement controller of the player (8 bytes)
GROUND_FLAG = CaveSwitch.DATA + 0x08   # address of the byte ON_WATER in the movement cave (8 bytes)


def build_ground(cave: int, addrs: list[int]) -> bytes:
    items = [
        ("rip", b"\x48\x3B\x0D", cave + GROUND_CTRL, b""),  # cmp rcx,[ctrl]
        ("j8", 0x75, "orig"),
        ("rip", b"\x48\x8B\x05", cave + GROUND_FLAG, b""),  # mov rax,[flag]
        b"\x48\x85\xC0", ("j8", 0x74, "orig"),             # test rax,rax ; jz
        b"\x80\x38\x00", ("j8", 0x74, "orig"),             # cmp byte [rax],0 ; je
        b"\xB0\x01\xC3",                                   # mov al,1 ; ret
        ("L", "orig"), GROUND_SITES[0][3],                  # cmp byte [rcx+61],2 ; sete al ; ret
    ]
    at = cave + 0x100
    support = [
        GROUND_SITES[1][3],                                 # mov eax,2 ; cmp [rbx+61],al ; cmove esi,eax
        ("rip", b"\x48\x3B\x1D", cave + GROUND_CTRL, b""),  # cmp rbx,[ctrl]
        ("j8", 0x75, "back"),
        b"\x51",                                            # push rcx
        ("rip", b"\x48\x8B\x0D", cave + GROUND_FLAG, b""),  # mov rcx,[flag]
        b"\x48\x85\xC9", ("j8", 0x74, "pop"),             # test rcx,rcx ; jz
        b"\x80\x39\x00", ("j8", 0x74, "pop"),             # cmp byte [rcx],0 ; je
        b"\x8B\xF0",                                       # mov esi,eax  (supported = 2)
        ("L", "pop"), b"\x59",                              # pop rcx
        ("L", "back"), ("jmp", addrs[1] + len(GROUND_SITES[1][3])),
    ]
    return _place({0: _asm(cave, items), 0x100: _asm(at, support), GROUND_CTRL: b"\0" * 16})


class WalkOnWater:
    """Switch "Walk on Water": the player never sinks below the water surface and walks
    on it as on the ground."""

    def __init__(self, p: GameProcess):
        self.p = p
        self.site = physics_site(p)
        self.ground = CaveSwitch(p, GROUND_SITES, build_ground)
        self.parts = _PlayerParts(p)
        hits = p.scan_module(GAME_EXE, WATER_PATTERN)
        if len(hits) != 1:
            raise LiveError(f"Water level: code location not found uniquely ({len(hits)} matches). "
                            "A game update has probably changed it.")
        self.level_offset = struct.unpack("<i", p.read(hits[0] + 19, 4))[0]

    @property
    def enabled(self) -> bool:
        return self.site.flag(PhysicsSite.WATER)

    def _write(self, figure: int, ctrl: int, body: int) -> None:
        want = struct.pack("<QQ", body, figure + self.level_offset)
        if self.p.read(self.site.cave + PLAYER_SLOT, 16) != want:
            self.p.write(self.site.cave + PLAYER_SLOT, want)
        if self.ground.enabled:
            want = struct.pack("<QQ", ctrl, self.site.cave + ON_WATER)
            if self.p.read(self.ground.cave + GROUND_CTRL, 16) != want:
                self.p.write(self.ground.cave + GROUND_CTRL, want)

    def set(self, on: bool) -> None:
        if on:
            figure, ctrl, body = self.parts.find()
            self.site.use(PhysicsSite.WATER, True)
            self.ground.set(True)
            self._write(figure, ctrl, body)
            return
        self.ground.set(False)
        self.site.use(PhysicsSite.WATER, False)

    def maintain(self) -> None:
        """Call regularly: finds the player again after a reserve change or reload."""
        if not self.enabled:
            return
        try:
            figure, ctrl, body = self.parts.find()
        except LiveError:
            return
        if not self.ground.enabled:  # e.g. the movement cave was rebuilt by Freeze Animals
            self.ground.set(True)
        self._write(figure, ctrl, body)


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
# Keep placed items in the inventory (own research 2026-12-12, execution breakpoints
# on all callers of RemoveItem while placing a tent, a feeder and a decoy): the
# placement function (exe+0x794c50, all structures and decoys) calls RemoveItem(item, 1)
# at exe+0x794d6d. We pass 0 instead of 1 (``mov edx,1`` → ``xor edx,edx ; nop``), as for the ammo stock.
KEEP_PATTERN = "8B 8B 94 01 00 00 ?? ?? ?? ?? ?? E8 ?? ?? ?? ?? 48 8B 83 E8 01 00 00 80 78 24 00"
KEEP_OFFSET = 6
KEEP_ORIGINAL = bytes.fromhex("BA01000000")  # mov edx,1
KEEP_PATCHED = bytes.fromhex("31D20F1F00")   # xor edx,edx ; nop dword [rax]


class MoreDeployables:
    """Switch "More Tents and Stands": limits per reserve to 999, and placed items
    stay in the inventory.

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
        try:
            self.keep = CodeSwitch(p, KEEP_PATTERN, KEEP_OFFSET, KEEP_ORIGINAL, KEEP_PATCHED)
        except LiveError as e:
            raise LiveError(f"Placed items: {e}") from None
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

    def _limits_raised(self) -> bool:
        changed = [a for a in self.entries() if a in self.originals]
        return bool(changed) and all(self._read(a) == DEPLOY_LIMIT for a in changed)

    @property
    def enabled(self) -> bool:
        # placed items kept: also in the main menu, where there are no limits
        return self.keep.enabled or self._limits_raised()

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
            self.keep.set(True)
            return
        self.keep.set(False)
        entries = set(self.entries())
        for a, v in self.originals.items():
            if a in entries and self._read(a) == DEPLOY_LIMIT:
                self.p.write(a, struct.pack("<i", v))
        self.originals = {}
        self._save_cache()

    def maintain(self) -> None:
        """Call regularly: after a reserve change, raise the new limits again."""
        if self.want and self.entries() and not self._limits_raised():
            self._apply()


# --- More Carry Capacity --------------------------------------------------------
# Own research (2026-12-12): the inventory is [[global]+0x28] (the same pointer that
# RemoveItem loads). GetCarryCapacity (exe+0x767870) returns the capacity of the
# equipped backpack + the carry capacity of the player (float, 23 kg without skills).
# The overweight check compares the weight of all items with this sum. Writing the float
# takes effect right away; the game sets it again when skills change or a save loads,
# so maintain() raises it again.
INVENTORY_PATTERN = "8B C1 44 8B C2 48 8B 0D ?? ?? ?? ?? 8B D0 48 83 C1 28 E9"
CARRY_PATTERN = ("48 81 C1 80 02 00 00 E8 ?? ?? ?? ?? 8B D0 48 8B CB E8 ?? ?? ?? ?? "
                 "F3 0F 58 83 ?? ?? ?? ?? 48 83 C4 20 5B C3")
CARRY_VALUE = 999.0
CARRY_MIN = 1.0  # plausibility check: a real carry capacity is between 1 and 999 kg


class MoreCarryCapacity:
    """Switch "More Carry Capacity": carry capacity of the player to 999 kg."""

    def __init__(self, p: GameProcess):
        self.p = p
        hits = p.scan_module(GAME_EXE, INVENTORY_PATTERN)
        cap = p.scan_module(GAME_EXE, CARRY_PATTERN)
        if len(hits) != 1 or len(cap) != 1:
            raise LiveError(f"Carry capacity: code location not found uniquely ({len(hits)}/{len(cap)} matches). "
                            "A game update has probably changed it.")
        h = hits[0]
        self.glob = h + 12 + struct.unpack("<i", p.read(h + 8, 4))[0]
        self.inv_offset = p.read(h + 17, 1)[0]
        self.offset = struct.unpack("<i", p.read(cap[0] + 26, 4))[0]
        self.original: float | None = None
        try:
            self.want = self.enabled
        except OSError:
            self.want = False

    def address(self) -> int:
        base = self.p.read_pointer(self.glob)
        if not base:
            raise OSError("no inventory")
        return base + self.inv_offset + self.offset

    def value(self) -> float:
        return struct.unpack("<f", self.p.read(self.address(), 4))[0]

    @property
    def enabled(self) -> bool:
        return self.value() == CARRY_VALUE

    def set(self, on: bool) -> None:
        self.want = on
        try:
            cur = self.value()
        except OSError:
            if on:
                raise LiveError("Inventory not found. Are you already in a reserve?") from None
            return
        if on:
            if not CARRY_MIN <= cur <= CARRY_VALUE:
                raise LiveError("Inventory not found. Are you already in a reserve?")
            if cur != CARRY_VALUE:
                self.original = cur
            self.p.write(self.address(), struct.pack("<f", CARRY_VALUE))
        elif cur == CARRY_VALUE:
            # Without a known original (tool restarted while on) the base value without skills.
            self.p.write(self.address(), struct.pack("<f", self.original or 23.0))

    def maintain(self) -> None:
        """Call regularly: the game sets the value again after loading or a skill change."""
        if not self.want:
            return
        try:
            cur = self.value()
        except OSError:
            return
        if cur != CARRY_VALUE and CARRY_MIN <= cur < CARRY_VALUE:
            self.original = cur
            self.p.write(self.address(), struct.pack("<f", CARRY_VALUE))


# --- all together ---------------------------------------------------------------
# (key, title, description, factory)
SWITCHES = [
    ("health", "Unlimited Health", "Falls and predators can't hurt you.", UnlimitedHealth),
    ("ammo", "Unlimited Ammo", "Your magazine and your ammo stock stay full. No reloading.", unlimited_ammo),
    ("sway", "No Sway", "Your scope stays steady in every stance.", no_sway),
    ("cooldown", "Instant Cooldown", "Skills with a cooldown are ready again right away.", instant_cooldown),
    ("deploy", "More Tents and Stands",
     f"Tents, blinds, stands, feeders and decoys: up to {DEPLOY_LIMIT} per reserve, "
     "and placing them doesn't use them up.",
     MoreDeployables),
    ("carry", "More Carry Capacity", "Carry up to 999 kg without being overweight.", MoreCarryCapacity),
    ("speed", "Super Speed", "You move faster in every stance and jump higher.", SuperSpeed),
    ("water", "Walk on Water", "Walk across lakes and rivers instead of swimming.", WalkOnWater),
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
