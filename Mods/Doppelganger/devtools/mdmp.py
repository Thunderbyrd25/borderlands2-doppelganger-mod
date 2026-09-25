"""
DIAGNOSTIC: what a Borderlands 2 crash dump says, without a debugger or symbols.

The game writes two dumps per crash: Binaries/Win32/borderlands2_*_crash_*.mdmp and
Documents/My Games/Borderlands 2/WillowGame/Logs/willow-*.dmp. Neither opens in anything we have,
so this reads the three streams that matter - the exception record, the module list and the
faulting thread's stack - and maps every address to `module+offset`.

    python devtools/mdmp.py <dump> [<dump> ...] [--all]

What to read off it:

  * `RaiseException` in KERNELBASE is the engine's own error path (appError, the "Bad name index"
    style message box), not a memory fault. An ACCESS_VIOLATION is a real one.
  * A fault inside pyunrealsdk.dll, with python314.dll frames under it and no Borderlands2.exe
    return addresses above the stack pointer, means our Python read a property off a dead UObject
    - the engine is the victim, not the cause. See the stale-reference notes in the README.
  * The faulting address minus the register it came from is the property offset the SDK was
    reading (0x34, 0x4C ... ). If that register holds something that is obviously not a pointer
    (0xC3D688D2 is a float, about -428.0) the object's memory has already been reused.
  * Two dumps with the same run of `pyunrealsdk.dll+0x...` offsets are the same bug, whatever the
    repro steps looked like.

The 2026-09-23 recall-then-save-quit crash was found this way in one pass, after two guesses at
the wrong subsystem; `--all` keeps duplicate frames so a chain can be compared between dumps.
"""
import struct
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

STREAM = {3: "ThreadList", 4: "ModuleList", 6: "Exception", 7: "SystemInfo", 5: "MemoryList",
          9: "Memory64List", 15: "MemoryInfoList"}

EXC = {0xC0000005: "ACCESS_VIOLATION", 0xC0000006: "IN_PAGE_ERROR", 0xC000001D: "ILLEGAL_INSTRUCTION",
       0xC0000025: "NONCONTINUABLE_EXCEPTION", 0xC0000026: "INVALID_DISPOSITION",
       0xC000008C: "ARRAY_BOUNDS_EXCEEDED", 0xC0000094: "INT_DIVIDE_BY_ZERO",
       0xC0000096: "PRIV_INSTRUCTION", 0xC00000FD: "STACK_OVERFLOW", 0x80000003: "BREAKPOINT",
       0xE06D7363: "C++ EH (throw)", 0xC0000374: "HEAP_CORRUPTION"}


class Dump:
    def __init__(self, path):
        self.d = open(path, "rb").read()
        sig, ver, nstreams, rva = struct.unpack_from("<4sIII", self.d, 0)
        assert sig == b"MDMP", "not a minidump"
        self.streams = {}
        for i in range(nstreams):
            t, size, loc = struct.unpack_from("<III", self.d, rva + i * 12)
            self.streams[t] = (loc, size)

    def _str(self, rva):
        n = struct.unpack_from("<I", self.d, rva)[0]
        return self.d[rva + 4:rva + 4 + n].decode("utf-16-le", "replace")

    def modules(self):
        rva, _ = self.streams[4]
        n = struct.unpack_from("<I", self.d, rva)[0]
        out = []
        for i in range(n):
            o = rva + 4 + i * 108
            base, size = struct.unpack_from("<QI", self.d, o)
            name = self._str(struct.unpack_from("<I", self.d, o + 20)[0])   # ModuleNameRva
            out.append((base, size, name.split("\\")[-1]))
        return sorted(out)

    def where(self, addr):
        for base, size, name in self.modules():
            if base <= addr < base + size:
                return f"{name}+0x{addr - base:X}"
        return None

    def exception(self):
        if 6 not in self.streams:
            return None
        rva, _ = self.streams[6]
        # MINIDUMP_EXCEPTION_STREAM: tid, align, then MINIDUMP_EXCEPTION at +8 (152 bytes),
        # then the thread's CONTEXT location at +160. Inside the record: code +0, flags +4,
        # nested record +8 (u64), address +16 (u64), count +24, params +32.
        tid = struct.unpack_from("<I", self.d, rva)[0]
        code, flags = struct.unpack_from("<II", self.d, rva + 8)
        addr = struct.unpack_from("<Q", self.d, rva + 8 + 16)[0]
        nparams = struct.unpack_from("<I", self.d, rva + 8 + 24)[0]
        params = struct.unpack_from("<15Q", self.d, rva + 8 + 32)
        ctx_size, ctx_rva = struct.unpack_from("<II", self.d, rva + 160)
        return tid, code, addr, params[:nparams], ctx_rva, ctx_size

    def threads(self):
        rva, _ = self.streams[3]
        n = struct.unpack_from("<I", self.d, rva)[0]
        out = {}
        for i in range(n):
            o = rva + 4 + i * 48
            tid = struct.unpack_from("<I", self.d, o)[0]
            st_start, st_size, st_rva = struct.unpack_from("<QII", self.d, o + 24)
            ctx_size, ctx_rva = struct.unpack_from("<II", self.d, o + 40)
            out[tid] = (st_start, st_size, st_rva, ctx_rva)
        return out


def main(path):
    d = Dump(path)
    print(f"== {path.split(chr(92))[-1]}")
    ex = d.exception()
    if ex is None:
        print("  no exception stream")
        return
    tid, code, addr, params, ctx_rva, _ = ex
    print(f"  {EXC.get(code, hex(code))} at 0x{addr:08X}  -> {d.where(addr) or 'UNMAPPED'}")
    if code == 0xC0000005 and len(params) >= 2:
        kind = {0: "read", 1: "write", 8: "execute"}.get(params[0], params[0])
        print(f"  {kind} of 0x{params[1]:08X}  -> {d.where(params[1]) or 'not in any module'}")
    # x86 CONTEXT: Eip at +0xB8, Esp at +0xC4, Ebp at +0xB4
    regs = {n: struct.unpack_from("<I", d.d, ctx_rva + o)[0] for n, o in
            (("edi", 0x9C), ("esi", 0xA0), ("ebx", 0xA4), ("edx", 0xA8), ("ecx", 0xAC),
             ("eax", 0xB0), ("ebp", 0xB4), ("eip", 0xB8), ("esp", 0xC4))}
    eip, esp, ebp = regs["eip"], regs["esp"], regs["ebp"]
    print("  " + "  ".join(f"{n}={v:08X}" for n, v in regs.items()))
    for n in ("eax", "ecx", "edx", "ebx", "esi", "edi"):
        w = d.where(regs[n])
        if w:
            print(f"    {n} -> {w}")
    st_start, st_size, st_rva, _ = d.threads()[tid]
    stack = d.d[st_rva:st_rva + st_size]
    print(f"  stack 0x{st_start:08X}..0x{st_start + st_size:08X} ({st_size} bytes)")
    print("  --- return addresses on the stack (top 40) ---")
    seen, shown = set(), 0
    dedupe = "--all" not in sys.argv
    lo = max(0, min(esp - st_start, len(stack) - 4)) & ~3
    for off in range(lo, len(stack) - 4, 4):
        v = struct.unpack_from("<I", stack, off)[0]
        w = d.where(v)
        if w is None or v == 0:
            continue
        if dedupe and w in seen:
            continue
        seen.add(w)
        print(f"    0x{st_start + off:08X}  0x{v:08X}  {w}")
        shown += 1
        if shown >= (400 if not dedupe else 40):
            break


for p in [a for a in sys.argv[1:] if not a.startswith("--")]:
    main(p)
    print()
