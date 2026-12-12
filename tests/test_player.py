"""Tests the player switches without a running game:
- search patterns against the game exe on disk (if present): exactly one hit,
  original bytes at the right place
- disassemble the code of the caves with capstone (if installed)
- CaveSwitch on/off/find again in our own process
"""

import ctypes
import os
import struct
import unittest
from pathlib import Path

from hunter_tool import player
from hunter_tool.memory import GameProcess, parse_pattern

EXE = Path(r"D:\SteamLibrary\steamapps\common\theHunterCotW\theHunterCotW_F.exe")

try:
    import capstone
except ImportError:  # only installed in the development environment
    capstone = None


def _image():
    import pefile
    return pefile.PE(str(EXE), fast_load=True).get_memory_mapped_image()


def _dis(code: bytes, addr: int) -> list[str]:
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    return [f"{i.mnemonic} {i.op_str}".strip() for i in md.disasm(code, addr)]


ALL_SITES = ([("Cooldown", player.COOLDOWN_PATTERN, player.COOLDOWN_OFFSET, player.COOLDOWN_ORIGINAL),
              ("Ammo stock", player.STOCK_PATTERN, player.STOCK_OFFSET, player.STOCK_ORIGINAL),
              ("Keep placed items", player.KEEP_PATTERN, player.KEEP_OFFSET, player.KEEP_ORIGINAL)]
             + player.SWAY_SITES + player.AMMO_SITES + player.SPEED_SITES + player.HEALTH_SITES
             + player.SPEED_SITES_V2 + player.GROUND_SITES)


@unittest.skipUnless(EXE.exists(), "game not installed")
class GameExeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.data = _image()
        except ImportError:
            raise unittest.SkipTest("pefile fehlt")

    def test_patterns_unique(self):
        for name, pattern, offset, original in ALL_SITES:
            hits = [m.start() for m in parse_pattern(pattern).finditer(self.data)]
            self.assertEqual(len(hits), 1, name)
            self.assertEqual(self.data[hits[0] + offset:hits[0] + offset + len(original)], original, name)

    def test_data_patterns_unique(self):
        # pointer to the player (health) and to the manager of the structure limits
        for pattern in (player.PLAYER_GLOBAL_PATTERN, player.DEPLOY_PATTERN, player.CONTROLLER_PATTERN,
                        player.WATER_PATTERN, player.INVENTORY_PATTERN, player.CARRY_PATTERN):
            hits = [m.start() for m in parse_pattern(pattern).finditer(self.data)]
            self.assertEqual(len(hits), 1, pattern)

    def test_offsets_from_patterns(self):
        """The offsets the switches read from the code (build from 2026-12-10)."""
        def hit(pattern):
            return next(parse_pattern(pattern).finditer(self.data)).start()
        self.assertEqual(struct.unpack_from("<i", self.data, hit(player.WATER_PATTERN) + 19)[0], 0x2434)
        self.assertEqual(struct.unpack_from("<i", self.data, hit(player.CARRY_PATTERN) + 26)[0], 0xEB98)
        self.assertEqual(self.data[hit(player.INVENTORY_PATTERN) + 17], 0x28)

    def test_old_stock_pattern(self):
        hits = [m.start() for m in parse_pattern(player.OLD_STOCK_PATTERN).finditer(self.data)]
        self.assertEqual(len(hits), 1)
        off, original, _ = player.OLD_STOCK
        self.assertEqual(self.data[hits[0] + off:hits[0] + off + len(original)], original)


SPEED_DATA = "SPEED_CTRL SPEED_BODY SPEED_VECTOR SPEED_INVERSE"


@unittest.skipUnless(capstone, "capstone missing")
class CaveCodeTest(unittest.TestCase):
    CAVE = 0x7FF600000000
    A, B = 0x7FF6200532AD, 0x7FF6215F7C93

    def _annotated(self, code: bytes, start: int, sites: dict[str, int], data: str) -> list[str]:
        """Disassembly with RIP targets as data names and jumps as labels (cave+x / site+x).
        `data`: names of the data offsets of this cave."""
        import re
        names = {getattr(player, k): k for k in data.split()}
        md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
        blk = code[start:]
        blk = blk[:blk.index(b"\xCC\xCC\xCC")]
        out = []
        for i in md.disasm(blk, self.CAVE + start):
            text = f"{i.mnemonic} {i.op_str}".strip()
            m = re.search(r"\[rip ([+-]) (0x[0-9a-f]+)\]", text)
            if m:
                off = i.address + i.size + int(m.group(2), 16) * (1 if m.group(1) == "+" else -1) - self.CAVE
                base = max(v for v in names if v <= off)
                label = names[base] + (f"+{off - base}" if off != base else "")
                text = text[:m.start()] + f"[{label}]" + text[m.end():]
            elif i.mnemonic.startswith("j"):
                target = int(i.op_str, 16)
                if 0 <= target - self.CAVE < 0x1000:
                    text = f"{i.mnemonic} cave+{target - self.CAVE:#x}"
                else:
                    name, at = min(((n, target - a) for n, a in sites.items() if target >= a), key=lambda x: x[1])
                    text = f"{i.mnemonic} {name}+{at:#x}"
            out.append(text)
        return out

    def test_physics(self):
        """Shared cave: player → never below the water surface (if on), body in the list → 0."""
        code = player.build_physics(self.CAVE, [self.B])
        self.assertEqual(self._annotated(code, 0, {"site": self.B},
                                         "PLAYER_SLOT LEVEL_SLOT WATER_HEIGHT WATER_TOLERANCE ON_WATER PHYS_FLAGS "
                                         "PHYS_TEMP FREEZE_LIST"), [
            "cmp rsi, qword ptr [PLAYER_SLOT]",
            "jne cave+0xa4",
            "test byte ptr [PHYS_FLAGS+2], 1",          # walk on water on?
            "je cave+0xc2",
            "push rax",
            "mov rax, qword ptr [LEVEL_SLOT]",
            "test rax, rax", "je cave+0x9e",
            "sub rsp, 0x10", "movups xmmword ptr [rsp], xmm1",
            "movss xmm1, dword ptr [rax]",              # water level
            "addss xmm1, dword ptr [rax + 4]",          # + wave
            "addss xmm1, dword ptr [WATER_HEIGHT]",     # + body height
            "subss xmm1, dword ptr [rsi + 4]",          # − body y = smallest allowed step
            "mov byte ptr [ON_WATER], 0",
            "comiss xmm1, dword ptr [WATER_TOLERANCE]",
            "jbe cave+0x5c",
            "mov byte ptr [ON_WATER], 1",
            "movaps xmmword ptr [PHYS_TEMP], xmm8",
            "comiss xmm1, dword ptr [PHYS_TEMP+4]",
            "jbe cave+0x96",                            # step not below the surface
            "movss dword ptr [PHYS_TEMP+4], xmm1",
            "movaps xmm8, xmmword ptr [PHYS_TEMP]",
            "xorps xmm1, xmm1",
            "comiss xmm1, dword ptr [rsi + 0x64]", "jbe cave+0x8b", "movss dword ptr [rsi + 0x64], xmm1",
            "comiss xmm1, dword ptr [rsi + 0x44]", "jbe cave+0x96", "movss dword ptr [rsi + 0x44], xmm1",
            "movups xmm1, xmmword ptr [rsp]", "add rsp, 0x10",
            "pop rax",                                  # cave+0x9e
            "jmp cave+0xc2",
            "push rax",                                 # cave+0xa4: freeze list
            "lea rax, [FREEZE_LIST]",
            "cmp qword ptr [rax], 0", "je cave+0xc1",
            "cmp rsi, qword ptr [rax]", "je cave+0xbd",
            "add rax, 8", "jmp cave+0xac",
            "xorps xmm8, xmm8",
            "pop rax",
            "addps xmm0, xmm8", "mulps xmm5, xmm6",     # cave+0xc2: original
            "jmp site+0x7",
        ])
        self.assertEqual(player.PHYS_TEMP % 16, 0)
        height, tolerance = struct.unpack_from("<ff", code, player.WATER_HEIGHT)
        self.assertEqual(height, player.WATER_BODY_HEIGHT)
        self.assertAlmostEqual(tolerance, -player.WATER_STAND, places=6)
        self.assertEqual(code[player.FREEZE_LIST:player.FREEZE_LIST + 8], b"\0" * 8)
        self.assertLessEqual(player.FREEZE_LIST + (player.FREEZE_MAX + 1) * 8, 0x1000)

    def test_speed(self):
        """Havok input × factor for the player's controller; measured velocity ÷ factor for its body."""
        a, b = 0x7FF62025AA47, 0x7FF62023C5E9
        code = player.build_speed(self.CAVE, [a, b])
        sites = {"input": a, "measure": b}
        self.assertEqual(self._annotated(code, 0, sites, SPEED_DATA), [
            "cmp rbx, qword ptr [SPEED_CTRL]", "jne cave+0x10",
            "mulps xmm3, xmmword ptr [SPEED_VECTOR]",
            "movaps xmmword ptr [rbp + 0x70], xmm3", "mov r9, qword ptr [rbx + 0xc0]",
            "jmp input+0xb",
        ])
        self.assertEqual(self._annotated(code, 0x100, sites, SPEED_DATA), [
            "mov eax, dword ptr [r9 + rcx + 0x48]", "mov dword ptr [rdx + 8], eax",
            "lea rax, [rcx + r9]", "cmp rax, qword ptr [SPEED_BODY]", "jne cave+0x15b",
            "sub rsp, 0x10", "movups xmmword ptr [rsp], xmm0",
            "movss xmm0, dword ptr [rdx]", "mulss xmm0, dword ptr [SPEED_INVERSE]", "movss dword ptr [rdx], xmm0",
            "movss xmm0, dword ptr [rdx + 4]", "mulss xmm0, dword ptr [SPEED_INVERSE+4]",
            "movss dword ptr [rdx + 4], xmm0",
            "movss xmm0, dword ptr [rdx + 8]", "mulss xmm0, dword ptr [SPEED_INVERSE+8]",
            "movss dword ptr [rdx + 8], xmm0",
            "movups xmm0, xmmword ptr [rsp]", "add rsp, 0x10",
            "jmp measure+0x8",
        ])
        self.assertEqual(player.SPEED_VECTOR % 16, 0)
        self.assertAlmostEqual(player.jump_factor(20.0) ** 2, 5.0, places=5)  # 20× → jump 5× as high
        self.assertEqual(player.jump_factor(2.0), 1.0)

    def test_ground(self):
        """IsOnGround and Havok's "supported" input say yes for the player on the water."""
        a, b = 0x7FF620240B20, 0x7FF62025A9D7
        code = player.build_ground(self.CAVE, [a, b])
        sites = {"ground": a, "support": b}
        self.assertEqual(self._annotated(code, 0, sites, "GROUND_CTRL GROUND_FLAG"), [
            "cmp rcx, qword ptr [GROUND_CTRL]", "jne cave+0x1d",
            "mov rax, qword ptr [GROUND_FLAG]", "test rax, rax", "je cave+0x1d",
            "cmp byte ptr [rax], 0", "je cave+0x1d",
            "mov al, 1", "ret",
            "cmp byte ptr [rcx + 0x61], 2", "sete al", "ret",
        ])
        self.assertEqual(self._annotated(code, 0x100, sites, "GROUND_CTRL GROUND_FLAG"), [
            "mov eax, 2", "cmp byte ptr [rbx + 0x61], al", "cmove esi, eax",
            "cmp rbx, qword ptr [GROUND_CTRL]", "jne cave+0x129",
            "push rcx", "mov rcx, qword ptr [GROUND_FLAG]", "test rcx, rcx", "je cave+0x128",
            "cmp byte ptr [rcx], 0", "je cave+0x128",
            "mov esi, eax",
            "pop rcx",
            "jmp support+0xb",
        ])

    def test_keep_bytes(self):
        self.assertEqual(_dis(player.KEEP_ORIGINAL, 0), ["mov edx, 1"])
        self.assertEqual(_dis(player.KEEP_PATCHED, 0), ["xor edx, edx", "nop dword ptr [rax]"])

    def test_health(self):
        site, glob = 0x7FF620745370, 0x7FF6227FA548
        code = player.build_health(glob)(self.CAVE, [site])
        c = self.CAVE
        self.assertEqual(_dis(code, c), [
            "cmp dx, word ptr [rcx + 0x220]",
            f"jge {c + 0x2B:#x}",                      # not less → original
            "push rax",
            f"mov rax, qword ptr [rip + {glob - (c + 0x11):#x}]",
            "test rax, rax", f"je {c + 0x2A:#x}",
            "mov rax, qword ptr [rax + 0x60]",
            "test rax, rax", f"je {c + 0x2A:#x}",
            "cmp rcx, qword ptr [rax + 0x170]", f"jne {c + 0x2A:#x}",
            "pop rax", "ret",                          # discard damage to the player
            "pop rax", "push rbx", "sub rsp, 0x50",
            f"jmp {site + 6:#x}",
        ])

    def test_sway(self):
        code = player.build_sway(self.CAVE, [self.A])
        self.assertEqual(_dis(code, self.CAVE), [
            "xorps xmm0, xmm0", "movss dword ptr [rbx], xmm0", f"jmp {self.A + 6 + 0x61:#x}"])

    def test_ammo(self):
        code = player.build_ammo(self.CAVE, [self.A, self.A + 0x11, self.A + 0x2A])
        for off in (0, 0x100):
            self.assertEqual(_dis(code[off:off + 11], self.CAVE + off), [
                "cmp edx, dword ptr [rax + rcx*8 + 4]", f"jl {self.CAVE + off + 10:#x}",
                "mov dword ptr [rax + rcx*8 + 4], edx", "ret"])
        self.assertEqual(_dis(code[0x200:0x200 + 13], self.CAVE + 0x200), [
            "cmp edx, dword ptr [rax + r8*8 + 4]", f"jl {self.CAVE + 0x200 + 12:#x}",
            "mov dword ptr [rax + r8*8 + 4], edx", "ret"])

    def test_stock_bytes(self):
        self.assertEqual(_dis(player.STOCK_ORIGINAL, 0), ["mov edx, edi"])
        self.assertEqual(_dis(player.STOCK_PATCHED, 0), ["xor edx, edx"])

    def test_cooldown_bytes(self):
        self.assertEqual(_dis(player.COOLDOWN_ORIGINAL, 0), ["subss xmm0, xmm6"])
        self.assertEqual(_dis(player.COOLDOWN_PATCHED, 0), ["xorps xmm0, xmm0", "nop"])


class CaveSwitchTest(unittest.TestCase):
    """On a rebuilt "code location" in our own process."""

    def test_on_off_and_reattach(self):
        site = bytes.fromhex("AABBCCDD 420F100439 EEFF1122")
        buf = ctypes.create_string_buffer(site + b"\0" * 32)
        addr = ctypes.addressof(buf) + 4
        sites = [("Test", "AA BB CC DD ?? ?? ?? ?? ?? EE FF 11 22", 4, bytes.fromhex("420F100439"))]
        built = []

        def build(cave, addrs):
            built.append(cave)
            return b"\xC3"

        with GameProcess(os.getpid()) as p:
            p.scan_module = lambda name, pattern: [ctypes.addressof(buf)]  # module = buffer
            sw = player.CaveSwitch(p, sites, build)
            self.assertFalse(sw.enabled)
            sw.set(True)
            self.assertTrue(sw.enabled)
            rel = struct.unpack("<i", buf.raw[5:9])[0]
            self.assertEqual(addr + 5 + rel, built[0])
            # a new start of Hunter Tool finds the cave again
            again = player.CaveSwitch(p, sites, build)
            self.assertTrue(again.enabled)
            self.assertEqual(again.cave, built[0])
            again.set(False)
            self.assertEqual(buf.raw[:len(site)], site)
            self.assertFalse(sw.enabled)


class PhysicsSiteTest(unittest.TestCase):
    """Walk on Water and Freeze Animals share the movement location."""

    def test_shared_on_off(self):
        site = bytes.fromhex("0F2806 410F58C00F59EE 0F2945D0 0F296E10")
        buf = ctypes.create_string_buffer(site + b"\0" * 32)
        S, F = player.PhysicsSite.WATER, player.PhysicsSite.FREEZE
        with GameProcess(os.getpid()) as p:
            p.scan_module = lambda name, pattern: [ctypes.addressof(buf)]
            ps = player.PhysicsSite(p)
            self.assertFalse(ps.enabled)
            ps.use(S, True)
            ps.use(F, True)
            self.assertTrue(ps.flag(S) and ps.flag(F))
            ps.use(S, False)                      # animals stay frozen
            self.assertTrue(ps.enabled)
            self.assertFalse(ps.flag(S))
            self.assertTrue(ps.flag(F))
            again = player.PhysicsSite(p)          # new start of Hunter Tool
            self.assertEqual(again.cave, ps.cave)
            self.assertTrue(again.flag(F))
            again.use(F, False)
            self.assertEqual(buf.raw[:len(site)], site)
            self.assertFalse(ps.enabled)

    def test_old_cave_is_replaced(self):
        """The cave of an older version (different code) is reset on connect."""
        site = bytes.fromhex("0F2806 410F58C00F59EE 0F2945D0 0F296E10")
        buf = ctypes.create_string_buffer(site + b"\0" * 32)
        addr = ctypes.addressof(buf) + 3
        with GameProcess(os.getpid()) as p:
            p.scan_module = lambda name, pattern: [ctypes.addressof(buf)]
            old = player.CaveSwitch(p, player.SPEED_SITES, lambda cave, addrs: b"\xC3")
            old.set(True)
            ps = player.PhysicsSite(p)
            self.assertIsNone(ps.cave)
            self.assertEqual(p.read(addr, 7), bytes.fromhex("410F58C00F59EE"))


if __name__ == "__main__":
    unittest.main()
