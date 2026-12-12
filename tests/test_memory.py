import ctypes
import os
import unittest

from hunter_tool.memory import GameProcess, parse_pattern


class PatternTest(unittest.TestCase):
    def test_wildcards(self):
        rx = parse_pattern("48 8B ?? 05")
        self.assertTrue(rx.search(b"\x00\x48\x8b\xff\x05"))
        self.assertFalse(rx.search(b"\x48\x8b\xff\x06"))

    def test_empty(self):
        with self.assertRaises(ValueError):
            parse_pattern("   ")


class OwnProcessTest(unittest.TestCase):
    """Searches, reads and writes in our own process: just like later in the game."""

    def test_scan_filter_write(self):
        box = ctypes.c_int32(918_273_645)
        addr = ctypes.addressof(box)
        with GameProcess(os.getpid()) as p:
            hits = p.scan_value(918_273_645)
            self.assertIn(addr, hits)
            box.value = 918_273_646
            self.assertEqual(p.filter_value(hits, 918_273_646), [addr])
            p.write_value(addr, 1234)
            self.assertEqual(box.value, 1234)
            self.assertEqual(p.read_value(addr), 1234)

    def test_pattern(self):
        buf = ctypes.create_string_buffer(b"\x13\x37\xc0\xde\x99\x42")
        with GameProcess(os.getpid()) as p:
            self.assertIn(ctypes.addressof(buf), p.scan_pattern("13 37 C0 ?? 99 42", writable_only=True))


if __name__ == "__main__":
    unittest.main()
