"""Tests hooking in our own process on a small rebuilt piece of code
that contains the same instruction as the game (mov r8d,[r14+A0])."""

import ctypes
import os
import threading
import unittest

from hunter_tool.live import MONEY_READ_CODE, hook_capture_r14
from hunter_tool.memory import GameProcess

# int f(void* p) { return *(int*)((char*)p + 0xA0); }  but via r14/r8d like in the game
FUNC = (bytes.fromhex("4156")          # push r14
        + bytes.fromhex("4C8BF1")      # mov r14, rcx
        + MONEY_READ_CODE              # mov r8d,[r14+A0]   <- the hook goes here
        + bytes.fromhex("4889C0")      # mov rax, rax
        + bytes.fromhex("4489C0")      # mov eax, r8d
        + bytes.fromhex("415E")        # pop r14
        + bytes.fromhex("C3"))         # ret
HOOK_OFFSET = 5


class HookTest(unittest.TestCase):
    def test_capture_and_restore(self):
        data = (ctypes.c_int32 * 64)()
        data[0xA0 // 4] = 4711
        with GameProcess(os.getpid()) as p:
            code = p.alloc_near(ctypes.cast(ctypes.pythonapi.Py_Initialize, ctypes.c_void_p).value)
            p.write(code, FUNC)
            fn = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p)(code)
            self.assertEqual(fn(ctypes.addressof(data)), 4711)

            stop = threading.Event()
            results = set()

            def game_loop():
                while not stop.is_set():
                    results.add(fn(ctypes.addressof(data)))

            t = threading.Thread(target=game_loop)
            t.start()
            try:
                base = hook_capture_r14(p, code + HOOK_OFFSET, timeout=5)
            finally:
                stop.set()
                t.join()

            self.assertEqual(base, ctypes.addressof(data))
            self.assertEqual(results, {4711})            # the function ran correctly during the hook
            self.assertEqual(p.read(code, len(FUNC)), FUNC)  # original restored

    def test_not_executed_returns_zero(self):
        with GameProcess(os.getpid()) as p:
            code = p.alloc_near(ctypes.cast(ctypes.pythonapi.Py_Initialize, ctypes.c_void_p).value)
            p.write(code, FUNC)
            self.assertEqual(hook_capture_r14(p, code + HOOK_OFFSET, timeout=0.3), 0)
            self.assertEqual(p.read(code, len(FUNC)), FUNC)


class CollectTest(unittest.TestCase):
    def test_collect_many_objects(self):
        from hunter_tool.hooks import collect

        objs = [(ctypes.c_int32 * 64)() for _ in range(5)]
        for i, o in enumerate(objs):
            o[0xA0 // 4] = 100 + i
        with GameProcess(os.getpid()) as p:
            code = p.alloc_near(ctypes.cast(ctypes.pythonapi.Py_Initialize, ctypes.c_void_p).value)
            p.write(code, FUNC)
            fn = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p)(code)
            stop = threading.Event()
            results = []

            def game_loop():
                while not stop.is_set():
                    for o in objs:
                        results.append(fn(ctypes.addressof(o)) == o[0xA0 // 4])

            t = threading.Thread(target=game_loop)
            t.start()
            try:
                calls, seen = collect(p, code + HOOK_OFFSET, MONEY_READ_CODE, "r14", seconds=0.5)
            finally:
                stop.set()
                t.join()
            self.assertGreater(calls, 0)
            self.assertEqual(set(seen), {ctypes.addressof(o) for o in objs})
            self.assertTrue(all(results))
            self.assertEqual(p.read(code, len(FUNC)), FUNC)


class ModuleTest(unittest.TestCase):
    def test_module_and_scan(self):
        with GameProcess(os.getpid()) as p:
            base, size = p.module("kernel32.dll")
            self.assertGreater(size, 0)
            self.assertEqual(p.read(base, 2), b"MZ")
            self.assertIn(base, p.scan_module("kernel32.dll", "4D 5A"))


if __name__ == "__main__":
    unittest.main()
