"""Hardware breakpoints: who accesses these addresses?
python hwbp.py <seconds> <rw|w|x> <addr1> [addr2 addr3 addr4]
Prints the count and a register sample per code location (RIP after the access).
"""
import ctypes, sys, time, json, struct
from ctypes import wintypes as W
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from hunter_tool.memory import find_game_pid

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenThread.restype = W.HANDLE
k32.CreateToolhelp32Snapshot.restype = W.HANDLE
k32.OpenProcess.restype = W.HANDLE

class DEBUG_EVENT(ctypes.Structure):
    _fields_ = [("code", W.DWORD), ("pid", W.DWORD), ("tid", W.DWORD), ("pad", W.DWORD),
                ("u", ctypes.c_ubyte * 160)]

class THREADENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ThreadID", W.DWORD),
                ("th32OwnerProcessID", W.DWORD), ("tpBasePri", W.LONG), ("tpDeltaPri", W.LONG),
                ("dwFlags", W.DWORD)]

CTX_SIZE = 1232
CONTEXT_AMD64 = 0x100000
FLAGS = CONTEXT_AMD64 | 0x1 | 0x2 | 0x10  # control, integer, debug registers
MAXHITS = 3000
REGS = ["rax", "rcx", "rdx", "rbx", "rsp", "rbp", "rsi", "rdi", "r8", "r9", "r10", "r11", "r12", "r13", "r14", "r15"]

class Ctx:
    def __init__(self):
        self.raw = ctypes.create_string_buffer(CTX_SIZE + 16)
        off = (-ctypes.addressof(self.raw)) % 16
        self.addr = ctypes.addressof(self.raw) + off
    def q(self, o): return ctypes.c_uint64.from_address(self.addr + o)
    def set_flags(self): ctypes.c_uint32.from_address(self.addr + 0x30).value = FLAGS

DR = [0x48, 0x50, 0x58, 0x60]; DR6 = 0x68; DR7 = 0x70; RIP = 0xF8

def get_ctx(h):
    c = Ctx(); c.set_flags()
    if not k32.GetThreadContext(h, ctypes.c_void_p(c.addr)):
        return None
    return c

def set_drs(h, addrs, rw):
    c = get_ctx(h)
    if c is None: return False
    dr7 = 0
    for i in range(4):
        if i < len(addrs):
            c.q(DR[i]).value = addrs[i]
            dr7 |= 1 << (2 * i)
            dr7 |= ((rw | (0b11 << 2)) if rw else 0) << (16 + 4 * i)  # LEN=4 bytes, 0 for execute
        else:
            c.q(DR[i]).value = 0
    c.q(DR7).value = dr7
    c.q(DR6).value = 0
    return bool(k32.SetThreadContext(h, ctypes.c_void_p(c.addr)))

def threads(pid):
    snap = k32.CreateToolhelp32Snapshot(4, 0)
    te = THREADENTRY32(); te.dwSize = ctypes.sizeof(te)
    out = []
    ok = k32.Thread32First(snap, ctypes.byref(te))
    while ok:
        if te.th32OwnerProcessID == pid: out.append(te.th32ThreadID)
        ok = k32.Thread32Next(snap, ctypes.byref(te))
    k32.CloseHandle(snap)
    return out

def main():
    secs = float(sys.argv[1]); rw = {"rw": 0b11, "w": 0b01, "x": 0b00}[sys.argv[2]]
    addrs = [int(a, 16) for a in sys.argv[3:7]]
    pid = find_game_pid()
    hproc = k32.OpenProcess(0x1F0FFF, False, pid)
    handles = {}
    def th(tid):
        if tid not in handles:
            h = k32.OpenThread(0x0008 | 0x0010 | 0x0002, False, tid)  # get/set context, suspend
            handles[tid] = h
        return handles[tid]
    if not k32.DebugActiveProcess(pid):
        print("DebugActiveProcess failed", ctypes.get_last_error()); return
    k32.DebugSetProcessKillOnExit(False)
    ev = DEBUG_EVENT()
    hits = {}
    armed = False; disarm = False; t_end = None
    try:
        while True:
            if armed and not disarm and (time.time() > t_end or sum(e["n"] for e in hits.values()) > MAXHITS):
                disarm = True
                for t in threads(pid):  # clear right away, not only at the break
                    hh = k32.OpenThread(0x0008 | 0x0010 | 0x0002, False, t)
                    if hh:
                        k32.SuspendThread(hh); set_drs(hh, [], rw); k32.ResumeThread(hh); k32.CloseHandle(hh)
                k32.DebugBreakProcess(hproc)
            if not k32.WaitForDebugEvent(ctypes.byref(ev), 100):
                continue
            status = 0x00010002  # DBG_CONTINUE
            code = ev.code
            u = bytes(ev.u)
            if code == 3:  # CREATE_PROCESS
                hf = struct.unpack_from("<Q", u, 0)[0]
                if hf: k32.CloseHandle(W.HANDLE(hf))
            elif code == 6:  # LOAD_DLL
                hf = struct.unpack_from("<Q", u, 0)[0]
                if hf: k32.CloseHandle(W.HANDLE(hf))
            elif code == 2:  # CREATE_THREAD
                if armed and not disarm: set_drs(th(ev.tid), addrs, rw)
            elif code == 5:  # EXIT_PROCESS
                print("Game closed!"); break
            elif code == 1:
                exc = struct.unpack_from("<I", u, 0)[0]
                if exc == 0x80000003:  # breakpoint (attach or DebugBreak)
                    if not armed:
                        n = sum(set_drs(th(t), addrs, rw) for t in threads(pid))
                        armed = True; t_end = time.time() + secs
                        print(f"Breakpoints set in {n} threads", flush=True)
                    elif disarm:
                        for t in threads(pid): set_drs(th(t), [], rw)
                        break_after = True
                        k32.ContinueDebugEvent(ev.pid, ev.tid, status)
                        break
                elif exc == 0x80000004:  # single step = breakpoint hit
                    h = th(ev.tid)
                    c = get_ctx(h)
                    if c:
                        rip = c.q(RIP).value
                        dr6 = c.q(DR6).value
                        rsp = c.q(0x98).value
                        buf = ctypes.c_uint64(); got = ctypes.c_size_t()
                        k32.ReadProcessMemory(hproc, ctypes.c_void_p(rsp), ctypes.byref(buf), 8, ctypes.byref(got))
                        key = (rip, buf.value) if rw == 0 else rip
                        e = hits.setdefault(key, {"n": 0, "dr6": 0, "regs": None, "r8": set()})
                        e["r8"].add(c.q(0x78 + 8 * 8).value)
                        if rw == 0:
                            ef = ctypes.c_uint32.from_address(c.addr + 0x44)
                            ef.value |= 0x10000  # resume flag, otherwise it stops again right away
                        e["n"] += 1; e["dr6"] |= dr6 & 0xF
                        if e["regs"] is None:
                            e["regs"] = {r: hex(c.q(0x78 + 8 * i).value) for i, r in enumerate(REGS)}
                        c.q(DR6).value = 0
                        k32.SetThreadContext(h, ctypes.c_void_p(c.addr))
                else:
                    status = 0x80010001  # DBG_EXCEPTION_NOT_HANDLED
            k32.ContinueDebugEvent(ev.pid, ev.tid, status)
    finally:
        k32.DebugActiveProcessStop(pid)
        for h in handles.values(): k32.CloseHandle(h)
        k32.CloseHandle(hproc)
    for rip, e in sorted(hits.items(), key=lambda x: -x[1]["n"]):
        r = [hex(x) for x in rip] if isinstance(rip, tuple) else hex(rip)
        print(r, "n=", e["n"], "distinct r8:", len(e["r8"]), json.dumps(e["regs"]))
    print("done, debugger detached")

main()
