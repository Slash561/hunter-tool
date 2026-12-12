"""Collecting hook: briefly hook into a code location and record the values of a register
(e.g. all objects a function works on). Afterwards the original code is restored
right away.
"""

from __future__ import annotations

import struct
import threading
import time

from .memory import GameProcess

REGS = {"rcx": 1, "rdx": 2, "rbp": 5, "rsi": 6, "rdi": 7, "r8": 8, "r9": 9, "r10": 10,
        "r11": 11, "r12": 12, "r13": 13, "r14": 14, "r15": 15}
RING = 256
_LOCK = threading.Lock()  # never two collecting hooks at the same time (Freeze Animals runs in the background)
# Caves are never freed (a game thread could still be inside), but they are reused for
# the same location: Freeze Animals collects every few seconds.
_CAVES: dict[tuple, int] = {}


def _rel(src_next: int, target: int) -> bytes:
    return struct.pack("<i", target - src_next)


def build_collector(cave: int, addr: int, original: bytes, reg: str) -> tuple[bytes, int, int]:
    """Machine code of the code cave. Returns (code, counter address, buffer address)."""
    r = REGS[reg]
    counter = cave + 0x100
    buf = cave + 0x108
    c = bytearray()
    c += b"\x9C\x50\x53"                                   # pushfq; push rax; push rbx
    c += b"\x48\x8D\x1D" + _rel(cave + len(c) + 7, buf)     # lea rbx,[buf]
    c += b"\x48\x8B\x05" + _rel(cave + len(c) + 7, counter)  # mov rax,[counter]
    c += b"\x25\xFF\x00\x00\x00"                           # and eax,0xFF
    c += bytes([0x48 | (4 if r >= 8 else 0), 0x89, ((r & 7) << 3) | 4, 0xC3])  # mov [rbx+rax*8],reg
    c += b"\x48\xFF\x05" + _rel(cave + len(c) + 7, counter)  # inc qword [counter]
    c += b"\x5B\x58\x9D"                                   # pop rbx; pop rax; popfq
    c += original                                          # original instruction
    c += b"\xE9" + _rel(cave + len(c) + 5, addr + len(original))  # jmp back
    assert len(c) < 0x100
    return bytes(c), counter, buf


def check_relocatable(code: bytes, addr: int) -> None:
    """Checks with capstone (only installed in the research environment) that `code` consists
    of whole instructions that can be copied to another address without changes. A split
    instruction crashed the game on 2026-12-12.
    Without capstone (finished program) nothing is checked."""
    try:
        import capstone
    except ImportError:
        return
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    md.detail = True
    used = 0
    for ins in md.disasm(code, addr):
        text = f"{ins.mnemonic} {ins.op_str}"
        if "rip" in ins.op_str or ins.group(capstone.CS_GRP_JUMP) or ins.group(capstone.CS_GRP_CALL) \
                or ins.group(capstone.CS_GRP_RET):
            raise ValueError(f"Instruction cannot be relocated: {text}")
        used += ins.size
        if used >= len(code):
            break
    if used != len(code):
        raise ValueError(f"{len(code)} bytes end in the middle of an instruction (whole instructions: {used})")


def restore_leftover(p: GameProcess, addr: int, original: bytes) -> bool:
    """Removes a collecting hook left behind at `addr` (e.g. if Hunter Tool was closed in the
    middle of a collection, 2026-12-12). Only if the jump leads into a cave that contains
    `original` and then jumps back to `addr`. True if it was reset."""
    cur = p.read(addr, len(original))
    if cur == original or cur[0] != 0xE9:
        return False
    cave = addr + 5 + struct.unpack("<i", cur[1:5])[0]
    try:
        code = p.read(cave, 0x100)
    except OSError:
        return False
    i = code.find(original)
    if i < 0 or code[i + len(original)] != 0xE9:
        return False
    back = cave + i + len(original) + 5 + struct.unpack("<i", code[i + len(original) + 1:i + len(original) + 5])[0]
    if back != addr + len(original):
        return False
    p.patch_code(addr, original)
    return True


def collect(p: GameProcess, addr: int, original: bytes, reg: str, seconds: float = 2.0) -> tuple[int, list[int]]:
    """Records for `seconds`. Returns (number of calls, distinct values).
    `original` = the bytes at `addr` (at least 5, whole instructions, not RIP-relative)."""
    if len(original) < 5:
        raise ValueError("At least 5 bytes needed")
    check_relocatable(original, addr)
    with _LOCK:
        return _collect(p, addr, original, reg, seconds)


def _collect(p: GameProcess, addr: int, original: bytes, reg: str, seconds: float) -> tuple[int, list[int]]:
    if p.read(addr, len(original)) != original:
        raise RuntimeError("The code location looks different than expected")
    key = (p.pid, addr, original, reg)
    cave = _CAVES.get(key)
    if cave is None:
        cave = _CAVES[key] = p.alloc_near(addr)
    code, counter, buf = build_collector(cave, addr, original, reg)
    p.write(cave, code)
    p.write(counter, b"\0" * (8 + RING * 8))
    jump = b"\xE9" + _rel(addr + 5, cave) + b"\x90" * (len(original) - 5)
    seen: set[int] = set()
    p.patch_code(addr, jump)
    try:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            data = p.read(buf, RING * 8)
            seen.update(v for v in struct.unpack(f"<{RING}Q", data) if v)
            time.sleep(0.02)
    finally:
        p.patch_code(addr, original)
    time.sleep(0.05)
    data = p.read(buf, RING * 8)
    seen.update(v for v in struct.unpack(f"<{RING}Q", data) if v)
    calls = struct.unpack("<Q", p.read(counter, 8))[0]
    # the code cave stays reserved (see live.hook_capture_r14)
    return calls, sorted(seen)
