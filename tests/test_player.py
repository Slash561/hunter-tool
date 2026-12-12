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
              ("Ammo stock", player.STOCK_PATTERN, player.STOCK_OFFSET, player.STOCK_ORIGINAL)]
             + player.SWAY_SITES + player.AMMO_SITES + player.SPEED_SITES + player.HEALTH_SITES)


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
        for pattern in (player.PLAYER_GLOBAL_PATTERN, player.DEPLOY_PATTERN, player.CONTROLLER_PATTERN):
            hits = [m.start() for m in parse_pattern(pattern).finditer(self.data)]
            self.assertEqual(len(hits), 1, pattern)

    def test_old_stock_pattern(self):
        hits = [m.start() for m in parse_pattern(player.OLD_STOCK_PATTERN).finditer(self.data)]
        self.assertEqual(len(hits), 1)
        off, original, _ = player.OLD_STOCK
        self.assertEqual(self.data[hits[0] + off:hits[0] + off + len(original)], original)


@unittest.skipUnless(capstone, "capstone missing")
class CaveCodeTest(unittest.TestCase):
    CAVE = 0x7FF600000000
    A, B = 0x7FF6200532AD, 0x7FF6215F7C93

    def test_physics(self):
        """Shared cave: player → times factor, body in the list → 0, otherwise unchanged."""
        code = player.build_physics(self.CAVE, [self.B])
        c, x = self.CAVE, self.CAVE
        self.assertEqual(_dis(code[:0x100].rstrip(b"\xCC"), c), [
            f"cmp rsi, qword ptr [rip + {player.SPEED_SLOT - 7:#x}]",
            f"jne {c + 0x13:#x}",
            f"mulps xmm8, xmmword ptr [rip + {player.SPEED_VECTOR - 0x11:#x}]",
            f"jmp {c + 0x31:#x}",
            "push rax",                                                    # c+0x13
            f"lea rax, [rip + {player.FREEZE_LIST - 0x1B:#x}]",
            "cmp qword ptr [rax], 0",                                      # c+0x1B
            f"je {c + 0x30:#x}",
            "cmp rsi, qword ptr [rax]",
            f"je {c + 0x2C:#x}",
            "add rax, 8",
            f"jmp {c + 0x1B:#x}",
            "xorps xmm8, xmm8",                                            # c+0x2C
            "pop rax",                                                     # c+0x30
            "addps xmm0, xmm8", "mulps xmm5, xmm6",                        # c+0x31
            f"jmp {self.B + 7:#x}",
        ])
        self.assertEqual(player.SPEED_VECTOR % 16, 0)
        self.assertEqual(struct.unpack_from("<4f", code, player.SPEED_VECTOR), (1.0, 1.0, 1.0, 1.0))
        self.assertEqual(code[player.FREEZE_LIST:player.FREEZE_LIST + 8], b"\0" * 8)
        self.assertLessEqual(player.FREEZE_LIST + (player.FREEZE_MAX + 1) * 8, 0x1000)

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
    """Super Speed and Freeze Animals share the movement location."""

    def test_shared_on_off(self):
        site = bytes.fromhex("0F2806 410F58C00F59EE 0F2945D0 0F296E10")
        buf = ctypes.create_string_buffer(site + b"\0" * 32)
        S, F = player.PhysicsSite.SPEED, player.PhysicsSite.FREEZE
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
