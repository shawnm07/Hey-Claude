"""Is anything on this computer still working? Used before Hey Claude lets a locked laptop sleep.

Windows only knows about programs that ask it to stay awake; many renders, downloads and scripts never do. So
this also looks at what the programs are really doing: processor, disk + network, graphics card, and Claude
sessions. When something can't be read, the answer is "working": a wrong guess must keep the laptop awake.
Every reading is read-only and none of them wakes the NVIDIA card.
"""
import ctypes
import os
import struct
import time
import winreg
from collections import defaultdict
from pathlib import Path

CPU_CORE_SHARE = 0.35          # one program using this much of one core, averaged between two looks
IO_BYTES_PER_S = 1_000_000     # ...or reading/writing/transferring this much
GPU_PERCENT = 15               # ...or this much of a graphics engine
QUIET = {"", "system idle process", "idle", "memory compression", "registry"}
GPU_QUIET = {"dwm.exe", "wallpaper64.exe", "wallpaper32.exe", "logonui.exe", "lockapp.exe", "csrss.exe"}
SHELLS = {"bash.exe", "sh.exe", "powershell.exe", "pwsh.exe"}      # Claude Code runs each command in one of these
CLAUDE_FILES = Path.home() / ".claude" / "projects"

_ntdll = ctypes.WinDLL("ntdll")
_u32 = ctypes.WinDLL("user32")
_wts = ctypes.WinDLL("wtsapi32")


def really_locked():
    """True / False from Windows' own session state, None if it can't tell. Unlike looking at which desktop is
    showing, a screen saver or an administrator prompt does not count as locked."""
    buf, size = ctypes.c_void_p(), ctypes.c_uint32()
    try:                                              # -1 = this session, 25 = WTSSessionInfoEx
        if not _wts.WTSQuerySessionInformationW(None, 0xFFFFFFFF, 25, ctypes.byref(buf), ctypes.byref(size)):
            return None
        try:
            info = ctypes.string_at(buf, 20)           # Level, (padding), SessionId, SessionState, SessionFlags
            level, flags = struct.unpack_from("<I", info, 0)[0], struct.unpack_from("<i", info, 16)[0]
        finally:
            _wts.WTSFreeMemory(buf)
        return {0: True, 1: False}.get(flags) if level == 1 else None
    except (OSError, struct.error):
        return None


def screen_saver_running() -> bool:
    on = ctypes.c_int(0)
    return bool(_u32.SystemParametersInfoW(0x0072, 0, ctypes.byref(on), 0) and on.value)


def screen_saver_grace() -> float:
    """Seconds a screen saver runs before Windows asks for sign-in (scripts/power-screensaver.ps1 sets it)."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon") as k:
            return float(winreg.QueryValueEx(k, "ScreenSaverGracePeriod")[0])
    except (OSError, ValueError):
        return 5.0


def idle_seconds() -> float:
    """Since the last key press, click or mouse move."""
    class LII(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint32), ("dwTime", ctypes.c_uint32)]
    i = LII(8, 0)
    if not _u32.GetLastInputInfo(ctypes.byref(i)):
        return 0.0
    k = ctypes.WinDLL("kernel32")
    k.GetTickCount.restype = ctypes.c_uint32
    return ((k.GetTickCount() - i.dwTime) & 0xFFFFFFFF) / 1000


def processes() -> dict:
    """{pid: (name, parent pid, cpu seconds, bytes moved)} in one call (NtQuerySystemInformation, class 5)."""
    size = 1 << 20
    for _ in range(6):
        buf, need = ctypes.create_string_buffer(size), ctypes.c_uint32()
        st = _ntdll.NtQuerySystemInformation(5, buf, size, ctypes.byref(need)) & 0xFFFFFFFF
        if st == 0:
            break
        size = max(size * 2, need.value + 65536)
    else:
        raise OSError("process list unavailable")
    out, off, base = {}, 0, ctypes.addressof(buf)
    while True:
        nxt, = struct.unpack_from("<I", buf, off)
        user, kern = struct.unpack_from("<qq", buf, off + 40)
        ln, = struct.unpack_from("<H", buf, off + 56)
        ptr, = struct.unpack_from("<Q", buf, off + 64)
        pid, ppid = struct.unpack_from("<QQ", buf, off + 80)
        io = struct.unpack_from("<qqq", buf, off + 232)
        name = ctypes.wstring_at(ptr, ln // 2).lower() if ptr and base <= ptr < base + size else ""
        out[pid] = (name, ppid, (user + kern) / 1e7, sum(io))
        if not nxt:
            return out
        off += nxt


class _Gpu:
    """Graphics engine use per program, from Windows' own counters."""
    def __init__(self):
        self.pdh, self.q, self.c = ctypes.WinDLL("pdh"), ctypes.c_void_p(), ctypes.c_void_p()
        if self.pdh.PdhOpenQueryW(None, None, ctypes.byref(self.q)) or self.pdh.PdhAddEnglishCounterW(
                self.q, r"\GPU Engine(*)\Utilization Percentage", None, ctypes.byref(self.c)):
            raise OSError("GPU counters unavailable")
        self.pdh.PdhCollectQueryData(self.q)

    def read(self) -> dict:
        class Item(ctypes.Structure):
            _fields_ = [("name", ctypes.c_wchar_p), ("status", ctypes.c_uint32), ("value", ctypes.c_double)]
        self.pdh.PdhCollectQueryData(self.q)
        size, n = ctypes.c_uint32(0), ctypes.c_uint32(0)
        self.pdh.PdhGetFormattedCounterArrayW(self.c, 0x200, ctypes.byref(size), ctypes.byref(n), None)
        if not size.value:
            return {}
        buf = ctypes.create_string_buffer(size.value)
        if self.pdh.PdhGetFormattedCounterArrayW(self.c, 0x200, ctypes.byref(size), ctypes.byref(n), buf):
            return {}
        use = defaultdict(float)
        for it in ctypes.cast(buf, ctypes.POINTER(Item * n.value)).contents:
            if it.name.startswith("pid_") and it.status in (0, 1):
                use[int(it.name.split("_")[1])] += it.value
        return use


class Watcher:
    """Call look() every so often; it compares with the previous look and returns why the computer is busy, or ''."""
    def __init__(self, ignore=()):
        self.ignore = {str(n).lower() for n in ignore}
        self.last, self.at, self.gpu = None, 0.0, None

    def look(self) -> str:
        try:
            return self._look()
        except Exception as e:                        # can't tell: count it as working
            self.last = None
            return f"activity check failed ({e})"

    def _look(self) -> str:
        now, procs = time.monotonic(), processes()
        if self.gpu is None:
            self.gpu = _Gpu()
        gpu = self.gpu.read()
        old, span = self.last, now - self.at
        self.last, self.at = procs, now
        for pid, (name, ppid, _, _) in procs.items():  # a Claude command that is still running, however quiet
            if name in SHELLS and self._under_claude(procs, ppid):
                return "a Claude command is running"
        if self.newest_claude_file() > time.time() - 180:
            return "a Claude session is working"
        if old is None or span < 5:
            return "first look"
        cpu, io = defaultdict(float), defaultdict(float)
        for pid, (name, _, c, b) in procs.items():
            if name in QUIET or name in self.ignore:
                continue
            was = old.get(pid)
            if was is None or was[0] != name:
                was = (name, 0, 0.0 if was is None else c, 0 if was is None else b)
                if c > span * 1.5 or b > IO_BYTES_PER_S * span * 100:      # an old process we only now see
                    was = (name, 0, c, b)
            cpu[name] += c - was[2]
            io[name] += b - was[3]
        self.cpu, self.io = {k: v / span for k, v in cpu.items()}, {k: v / span for k, v in io.items()}
        self.gpu_use = defaultdict(float)
        for pid, v in gpu.items():
            self.gpu_use[procs.get(pid, ("?",))[0]] += v
        for use, limit, what in ((self.cpu, CPU_CORE_SHARE, "processor"), (self.io, IO_BYTES_PER_S, "disk/network")):
            name = max(use, key=use.get, default="")
            if name and use[name] >= limit:
                return f"{name} is working ({what})"
        for name, v in self.gpu_use.items():
            if name not in GPU_QUIET and name not in self.ignore and v >= GPU_PERCENT:
                return f"{name} is working (graphics)"
        return ""

    @staticmethod
    def _under_claude(procs, pid) -> bool:
        for _ in range(12):
            p = procs.get(pid)
            if p is None:
                return False
            if p[0] == "claude.exe":
                return True
            pid = p[1]
        return False

    @staticmethod
    def newest_claude_file() -> float:
        """When any Claude Code / Claude app session last wrote to its transcript."""
        newest = 0.0
        for d in os.scandir(CLAUDE_FILES) if CLAUDE_FILES.is_dir() else ():
            if d.is_dir():
                for f in os.scandir(d.path):
                    if f.name.endswith(".jsonl"):
                        newest = max(newest, f.stat().st_mtime)
        return newest
