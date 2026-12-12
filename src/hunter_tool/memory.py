"""Access to the memory of the running game (read, write, search).

Uses only Windows functions from kernel32 (via ctypes), no third-party programs.
Meant for single player only.
"""

from __future__ import annotations

import ctypes
import re
import struct
import subprocess
from ctypes import wintypes
from dataclasses import dataclass

GAME_EXE = "theHunterCotW_F.exe"

PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_VM_OPERATION = 0x0008
PROCESS_QUERY_INFORMATION = 0x0400

MEM_COMMIT = 0x1000
MEM_PRIVATE = 0x20000
MEM_IMAGE = 0x1000000
PAGE_GUARD = 0x100
PAGE_NOACCESS = 0x01
WRITABLE = 0x04 | 0x08 | 0x40 | 0x80  # READWRITE, WRITECOPY, EXECUTE_READWRITE, EXECUTE_WRITECOPY

CHUNK = 4 * 1024 * 1024


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wintypes.DWORD),
        ("PartitionId", wintypes.WORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wintypes.DWORD),
        ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
    ]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                   ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
_k32.WriteProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                    ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
_k32.VirtualQueryEx.restype = ctypes.c_size_t
_k32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p,
                                ctypes.POINTER(MEMORY_BASIC_INFORMATION), ctypes.c_size_t]
_k32.VirtualAllocEx.restype = ctypes.c_void_p
_k32.VirtualAllocEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t,
                                wintypes.DWORD, wintypes.DWORD]
_k32.VirtualFreeEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD]
_k32.VirtualProtectEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t,
                                  wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
_k32.FlushInstructionCache.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t]

_psapi = ctypes.WinDLL("psapi", use_last_error=True)


class MODULEINFO(ctypes.Structure):
    _fields_ = [("lpBaseOfDll", ctypes.c_void_p), ("SizeOfImage", wintypes.DWORD),
                ("EntryPoint", ctypes.c_void_p)]


_psapi.EnumProcessModulesEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.HMODULE),
                                        wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
_psapi.GetModuleBaseNameW.argtypes = [wintypes.HANDLE, wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
_psapi.GetModuleInformation.argtypes = [wintypes.HANDLE, wintypes.HMODULE,
                                        ctypes.POINTER(MODULEINFO), wintypes.DWORD]

MEM_RESERVE = 0x2000
MEM_RELEASE = 0x8000
MEM_FREE = 0x10000
PAGE_EXECUTE_READWRITE = 0x40


# Number types: name -> struct format
TYPES = {"int32": "<i", "uint32": "<I", "int64": "<q", "float": "<f", "double": "<d"}


@dataclass
class Region:
    base: int
    size: int
    protect: int
    type: int


def find_game_pid(exe: str = GAME_EXE) -> int | None:
    """Process ID of the game, or None if it is not running."""
    out = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {exe}", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, encoding="oem",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[0].lower() == exe.lower():
            return int(parts[1])
    return None


def parse_pattern(pattern: str) -> re.Pattern[bytes]:
    """Turns a byte pattern like "48 8B 05 ?? ?? ?? ?? 89" into a regex (?? = any byte)."""
    parts = pattern.split()
    if not parts:
        raise ValueError("empty pattern")
    out = b""
    for p in parts:
        if p in ("?", "??"):
            out += b"."
        else:
            out += re.escape(bytes([int(p, 16)]))
    return re.compile(out, re.DOTALL)


class GameProcess:
    """Open access to a process. Use it with `with`."""

    def __init__(self, pid: int):
        self.pid = pid
        access = PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_VM_OPERATION | PROCESS_QUERY_INFORMATION
        self.handle = _k32.OpenProcess(access, False, pid)
        if not self.handle:
            raise OSError(ctypes.get_last_error(), f"Cannot open process {pid}")

    @classmethod
    def attach(cls) -> "GameProcess":
        pid = find_game_pid()
        if pid is None:
            raise RuntimeError("The game is not running.")
        return cls(pid)

    def close(self) -> None:
        if self.handle:
            _k32.CloseHandle(self.handle)
            self.handle = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # --- Read / write -----------------------------------------------------
    def read(self, address: int, size: int) -> bytes:
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t()
        if not _k32.ReadProcessMemory(self.handle, address, buf, size, ctypes.byref(got)):
            raise OSError(ctypes.get_last_error(), f"Reading at {address:#x} failed")
        return buf.raw[: got.value]

    def write(self, address: int, data: bytes) -> None:
        got = ctypes.c_size_t()
        if not _k32.WriteProcessMemory(self.handle, address, data, len(data), ctypes.byref(got)):
            raise OSError(ctypes.get_last_error(), f"Writing at {address:#x} failed")

    def read_value(self, address: int, kind: str = "int32"):
        fmt = TYPES[kind]
        return struct.unpack(fmt, self.read(address, struct.calcsize(fmt)))[0]

    def write_value(self, address: int, value, kind: str = "int32") -> None:
        self.write(address, struct.pack(TYPES[kind], value))

    def read_pointer(self, address: int) -> int:
        return struct.unpack("<Q", self.read(address, 8))[0]

    # --- Modules, changing code -------------------------------------------
    def module(self, name: str) -> tuple[int, int]:
        """(Start address, size) of a loaded module, e.g. the game exe."""
        arr = (wintypes.HMODULE * 1024)()
        needed = wintypes.DWORD()
        if not _psapi.EnumProcessModulesEx(self.handle, arr, ctypes.sizeof(arr), ctypes.byref(needed), 3):
            raise OSError(ctypes.get_last_error(), "Cannot list modules")
        buf = ctypes.create_unicode_buffer(260)
        for h in arr[: needed.value // ctypes.sizeof(wintypes.HMODULE)]:
            _psapi.GetModuleBaseNameW(self.handle, h, buf, 260)
            if buf.value.lower() == name.lower():
                info = MODULEINFO()
                _psapi.GetModuleInformation(self.handle, h, ctypes.byref(info), ctypes.sizeof(info))
                return info.lpBaseOfDll, info.SizeOfImage
        raise LookupError(f"Module {name} not found")

    def scan_module(self, name: str, pattern: str) -> list[int]:
        """Searches a byte pattern only within one module (fast, for code)."""
        base, size = self.module(name)
        rx = parse_pattern(pattern)
        hits = set()
        for r in self.regions(writable_only=False):
            start, end = max(r.base, base), min(r.base + r.size, base + size)
            off = start
            while off < end:
                n = min(CHUNK + 256, end - off)
                try:
                    data = self.read(off, n)
                except OSError:
                    data = b""
                hits.update(off + m.start() for m in rx.finditer(data))
                off += CHUNK
        return sorted(hits)

    def alloc_near(self, target: int, size: int = 4096) -> int:
        """Reserves executable memory at most ~1.5 GB away from `target`
        (needed so that a 5-byte jump can reach it)."""
        step = 0x10000
        limit = 0x60000000
        start = (target - limit) & ~(step - 1)
        mbi = MEMORY_BASIC_INFORMATION()
        addr = max(start, step)
        while addr < target + limit:
            if not _k32.VirtualQueryEx(self.handle, addr, ctypes.byref(mbi), ctypes.sizeof(mbi)):
                break
            base = mbi.BaseAddress or 0
            if mbi.State == MEM_FREE:
                cand = (base + step - 1) & ~(step - 1)
                if cand + size <= base + mbi.RegionSize:
                    got = _k32.VirtualAllocEx(self.handle, cand, size, MEM_COMMIT | MEM_RESERVE,
                                              PAGE_EXECUTE_READWRITE)
                    if got:
                        return got
            addr = base + mbi.RegionSize
        raise MemoryError("No free memory near the game code")

    def free(self, address: int) -> None:
        _k32.VirtualFreeEx(self.handle, address, 0, MEM_RELEASE)

    def patch_code(self, address: int, data: bytes) -> None:
        """Replaces code bytes (briefly lifts the write protection and restores it)."""
        old = wintypes.DWORD()
        if not _k32.VirtualProtectEx(self.handle, address, len(data), PAGE_EXECUTE_READWRITE, ctypes.byref(old)):
            raise OSError(ctypes.get_last_error(), f"Cannot change protection at {address:#x}")
        try:
            self.write(address, data)
        finally:
            _k32.VirtualProtectEx(self.handle, address, len(data), old.value, ctypes.byref(wintypes.DWORD()))
            _k32.FlushInstructionCache(self.handle, address, len(data))

    # --- Memory regions ---------------------------------------------------
    def regions(self, writable_only: bool = True):
        """All committed, readable memory regions."""
        mbi = MEMORY_BASIC_INFORMATION()
        addr = 0
        while _k32.VirtualQueryEx(self.handle, addr, ctypes.byref(mbi), ctypes.sizeof(mbi)):
            base = mbi.BaseAddress or 0
            size = mbi.RegionSize
            ok = (mbi.State == MEM_COMMIT
                  and not mbi.Protect & (PAGE_GUARD | PAGE_NOACCESS)
                  and (not writable_only or mbi.Protect & WRITABLE))
            if ok:
                yield Region(base, size, mbi.Protect, mbi.Type)
            addr = base + size
            if addr >= 0x7FFFFFFFFFFF:
                break

    def _chunks(self, writable_only: bool = True, overlap: int = 0):
        for r in self.regions(writable_only):
            off = 0
            while off < r.size:
                size = min(CHUNK, r.size - off)
                try:
                    yield r.base + off, self.read(r.base + off, min(size + overlap, r.size - off))
                except OSError:
                    pass
                off += size

    # --- Search -----------------------------------------------------------
    def scan_value(self, value, kind: str = "int32", align: int = 4) -> list[int]:
        """All addresses that hold `value` (first scan)."""
        needle = struct.pack(TYPES[kind], value)
        hits = []
        for base, data in self._chunks():
            i = data.find(needle)
            while i != -1:
                if (base + i) % align == 0:
                    hits.append(base + i)
                i = data.find(needle, i + 1)
        return hits

    def filter_value(self, addresses: list[int], value, kind: str = "int32") -> list[int]:
        """Keeps only those of the previous hits that now hold `value`."""
        keep = []
        for a in addresses:
            try:
                if self.read_value(a, kind) == value:
                    keep.append(a)
            except OSError:
                pass
        return keep

    def scan_pattern(self, pattern: str, writable_only: bool = False) -> list[int]:
        """Searches a byte pattern in memory (for code: writable_only=False)."""
        rx = parse_pattern(pattern)
        hits = {base + m.start()
                for base, data in self._chunks(writable_only, overlap=256)
                for m in rx.finditer(data)}
        return sorted(hits)
