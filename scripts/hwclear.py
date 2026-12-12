"""Emergency tool: clears the hardware breakpoints (debug registers) of all game threads."""
import ctypes, sys
sys.argv = ["x", "0", "rw"]
import importlib.util
spec = importlib.util.spec_from_file_location("hw", __file__.replace("hwclear.py", "hwbp.py"))
src = open(spec.origin, encoding="utf-8").read().replace("\nmain()\n", "\n")
ns = {"__name__": "hw"}; exec(compile(src, "hwbp", "exec"), ns)
k32 = ns["k32"]; pid = ns["find_game_pid"]()
n = 0
for t in ns["threads"](pid):
    h = k32.OpenThread(0x0008 | 0x0010 | 0x0002, False, t)
    if not h: continue
    k32.SuspendThread(h)
    n += ns["set_drs"](h, [], 0)
    k32.ResumeThread(h)
    k32.CloseHandle(h)
print("cleared in", n, "threads")
