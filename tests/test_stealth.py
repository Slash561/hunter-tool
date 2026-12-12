"""Tests "Animals Ignore You" without the game: table search in our own process
on rebuilt tables, values while switched on, and the search patterns."""

import ctypes
import os
import struct
import unittest

from hunter_tool import stealth
from hunter_tool.memory import GameProcess, parse_pattern

SPECIES = [0.2, 0.5, 1.3, 1.7, 0.1, 0.4, 1.2, 1.6, 600, 900, 18, 23, 22, 27]
OWN = [0.8, 1.0, 1.15, 1.3, 0.7, 0.9, 1.05, 1.25, 600, 900, 18, 23, 22, 27]  # species with its own thresholds
WEAPON = [200.0, 10.0, 2.0, 50.0, 25.0, 1.0, 250.0]


class FindTablesTest(unittest.TestCase):
    def test_finds_all_tables(self):
        buf = (ctypes.c_ubyte * 0x2000)()
        base = ctypes.addressof(buf)
        ctypes.memmove(base + 0x10, struct.pack("<14f", *stealth.EVENT_RANGES), 56)
        ctypes.memmove(base + 0x100, struct.pack("<7f", *WEAPON), 28)
        # three species in a row, the middle one with its own thresholds
        for i, values in enumerate((SPECIES, OWN, SPECIES)):
            ctypes.memmove(base + 0x400 + i * stealth.SPECIES_STRIDE, struct.pack("<14f", *values), 56)
        with GameProcess(os.getpid()) as p:
            t = stealth.find_tables(p)
        self.assertIn(base + 0x10, t["events"])
        self.assertEqual(t["weapons"][base + 0x100], WEAPON)
        for i in range(3):
            self.assertIn(base + 0x400 + i * stealth.SPECIES_STRIDE, t["species"])
        self.assertEqual([round(x, 2) for x in t["species"][base + 0x400 + stealth.SPECIES_STRIDE]], OWN)


class ValuesTest(unittest.TestCase):
    def test_on_values(self):
        self.assertEqual(stealth.on_values("events", [30.0, 20.0]), [0.0, 0.0])
        self.assertEqual(stealth.on_values("weapons", WEAPON), [200.0, 10.0, 0.0, 50.0, 25.0, 0.0, 0.0])
        on = stealth.on_values("species", SPECIES)
        self.assertEqual(len(on), 14)
        self.assertTrue(all(x >= 999 for x in on[:8]) and on[8:] == [0.0] * 6)

    def test_species_check(self):
        self.assertTrue(stealth._species_ok(tuple(SPECIES)))
        self.assertTrue(stealth._species_ok(tuple(OWN)))
        self.assertFalse(stealth._species_ok(tuple([1000.0] * 14)))


class PatternTest(unittest.TestCase):
    def test_patterns(self):
        for name, pattern, original in stealth.SENSES:
            parse_pattern(pattern)  # valid
            self.assertEqual(len(original), len(stealth.RETURN_ZERO), name)
            self.assertTrue(pattern.startswith("CC ?? ?? ?? ??"), name)


if __name__ == "__main__":
    unittest.main()
