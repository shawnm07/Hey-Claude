"""
Hey Claude's on-screen HUD: the status pill, and the chat window it opens into.

  * The status pill at the top of the primary screen (listening / thinking / reply), as before,
    now sliding in and out.
  * Touch the top-center edge of the screen with the mouse and an idle pill drops down; move
    away and it slides back up. Hover the pill to preview the latest messages, click it to open
    the chat window. Tap F20 to open / close the chat; HOLD F20 to talk (like saying "Hey Claude").
  * Timers and alarms (clock_engine.py decides what rings): a ringing alarm or timer drops the pill down as a
    ring card (big time, label, Dismiss, Snooze / +1 min); the dropped idle pill lists running timers, the next
    alarms and the stopwatch, and clicking one opens the timers panel inside the chat window.
  * The chat window: scroll back through the conversation, type prompts, start a new
    conversation (gear menu). It stays on top until X, Esc or F20 closes it. Saying "Hey Claude"
    while it's open swaps the text box for a listening panel; the spoken command and its reply
    then appear in the chat like any other message.

Threading: every Tk call happens on the Tk (main) thread. Other threads use the queue-based API
below. User actions go back to the listener through `on_action(action)`:
  "finish" / "cancel"   the check / X buttons while listening
  ("send", text)        a typed prompt
  "stop"                stop the request Claude is working on
  "hush"                stop speaking
  "mic"                 start listening without the wake word (mic button, F20 hold)
  "new"                 start a new conversation
"""
import contextlib
import ctypes
import ctypes.wintypes as wt
import math
import os
import queue
import re
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path

from shapes import CHECK, COPY, CROSS, Shapes

# A private user32 handle so these signatures never clash with hey_claude.py's
_u32 = ctypes.WinDLL("user32", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class _MI(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


class _LII(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


def _sig(f, res, *args):
    f.restype, f.argtypes = res, list(args)


_sig(_u32.GetForegroundWindow, wt.HWND)
_sig(_u32.GetParent, wt.HWND, wt.HWND)
_sig(_u32.GetWindowLongW, ctypes.c_long, wt.HWND, ctypes.c_int)
_sig(_u32.SetWindowLongW, ctypes.c_long, wt.HWND, ctypes.c_int, ctypes.c_long)
_sig(_u32.ShowWindow, wt.BOOL, wt.HWND, ctypes.c_int)
_sig(_u32.SendMessageW, ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
_sig(_u32.SetWindowPos, wt.BOOL, wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT)
_sig(_u32.SetForegroundWindow, wt.BOOL, wt.HWND)
_sig(_u32.BringWindowToTop, wt.BOOL, wt.HWND)
_sig(_u32.IsWindow, wt.BOOL, wt.HWND)
_sig(_u32.GetWindowThreadProcessId, wt.DWORD, wt.HWND, ctypes.c_void_p)
_sig(_u32.AttachThreadInput, wt.BOOL, wt.DWORD, wt.DWORD, wt.BOOL)
_sig(_u32.SetWindowDisplayAffinity, wt.BOOL, wt.HWND, wt.DWORD)
_sig(_u32.MonitorFromPoint, wt.HMONITOR, wt.POINT, wt.DWORD)
_sig(_u32.GetMonitorInfoW, wt.BOOL, wt.HMONITOR, ctypes.POINTER(_MI))
_sig(_u32.GetCursorPos, wt.BOOL, ctypes.POINTER(wt.POINT))
_sig(_u32.GetAsyncKeyState, ctypes.c_short, ctypes.c_int)
_sig(_u32.GetLastInputInfo, wt.BOOL, ctypes.POINTER(_LII))
_sig(_u32.RegisterHotKey, wt.BOOL, wt.HWND, ctypes.c_int, wt.UINT, wt.UINT)
_sig(_u32.GetMessageW, wt.BOOL, ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT)
_sig(_k32.GetCurrentThreadId, wt.DWORD)
_sig(_u32.GetWindowRect, wt.BOOL, wt.HWND, ctypes.POINTER(wt.RECT))
_sig(_u32.MonitorFromWindow, wt.HMONITOR, wt.HWND, wt.DWORD)
_sig(_u32.GetClassNameW, ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)
_sig(_u32.WindowFromPoint, wt.HWND, wt.POINT)
_sig(_u32.GetAncestor, wt.HWND, wt.HWND, wt.UINT)
_sig(_u32.IsWindowVisible, wt.BOOL, wt.HWND)
_sig(_u32.IsIconic, wt.BOOL, wt.HWND)

HWND_TOPMOST = wt.HWND(-1)
VK_F20 = 0x83
F20_HOLD_S = 0.35              # holding F20 this long = talk; a shorter tap opens / closes the chat
EDGE_DWELL_S = 0.10            # mouse pressed against the top-center edge this long drops the pill
EDGE_HALF_W = 170              # half-width of that edge zone (scaled)
HOVER_EXPAND_S = 0.15          # hover the pill this long to see the latest messages
RETRACT_S = 0.08               # the dropped pill slides away this soon after the mouse leaves
HANDOFF_S = 0.20               # the pill dissolving as the chat slides down under it
PEEK_CLICK_GUARD_S = 0.25      # ignore clicks right after the pill drops (aimed at a browser tab)

ICON = dict(restart="\ue72c", power="\ue7e8", gear="", close="", send="", mic="", copy="", stop="",
            down="", add="", folder="", check="", cancel="", up="")


class _GUID(ctypes.Structure):
    _fields_ = [("a", wt.DWORD), ("b", wt.WORD), ("c", wt.WORD), ("d", ctypes.c_ubyte * 8)]


class _PROPKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", wt.DWORD)]


class _PROPVAR(ctypes.Structure):
    _fields_ = [("vt", wt.USHORT), ("r1", wt.USHORT), ("r2", wt.USHORT), ("r3", wt.USHORT),
                ("p", ctypes.c_void_p), ("p2", ctypes.c_void_p)]


def _set_app_identity(hwnd):
    """Give the chat window the same taskbar identity as the pinned launcher (launcher/HeyClaude.exe): app ID,
    icon and name, and "relaunch = HeyClaude.exe", so the open chat groups under the pinned Hey Claude icon (not
    Python's) and pinning the open chat pins the launcher."""
    here = Path(__file__).resolve().parent
    props = {5: "HeyClaude.App",                                            # System.AppUserModel.ID
             2: '"' + str(here / "launcher" / "HeyClaude.exe") + '"',       # .RelaunchCommand
             3: str(here / "launcher" / "hey-claude.ico") + ",0",           # .RelaunchIconResource
             4: "Hey Claude"}                                               # .RelaunchDisplayNameResource
    shell32, ole32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
    iid = _GUID(0x886D8EEB, 0x8CF2, 0x4446, (ctypes.c_ubyte * 8)(0x8D, 0x02, 0xCD, 0xBA, 0x1D, 0xBD, 0xCF, 0x99))
    store = ctypes.c_void_p()
    shell32.SHGetPropertyStoreForWindow.argtypes = [wt.HWND, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
    hr = shell32.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(iid), ctypes.byref(store))
    if hr != 0 or not store:
        raise OSError(f"SHGetPropertyStoreForWindow failed ({hr & 0xFFFFFFFF:#x})")
    vtbl = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    set_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_PROPKEY),
                                   ctypes.POINTER(_PROPVAR))(vtbl[6])
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
    fmt = _GUID(0x9F4C2855, 0x9F79, 0x4B39, (ctypes.c_ubyte * 8)(0xA8, 0xD0, 0xE1, 0xD4, 0x2D, 0xE1, 0xD5, 0xF3))
    try:
        for pid in (2, 3, 4, 5):                       # the ID goes last: the others are read when it's set
            buf = ctypes.create_unicode_buffer(props[pid])
            v = _PROPVAR(vt=31, p=ctypes.cast(buf, ctypes.c_void_p))   # VT_LPWSTR (the store copies it)
            hr = set_value(store, ctypes.byref(_PROPKEY(fmt, pid)), ctypes.byref(v))
            if hr != 0:
                raise OSError(f"SetValue({pid}) failed ({hr & 0xFFFFFFFF:#x})")
    finally:
        release(store)


def _primary():
    mi = _MI(); mi.cbSize = ctypes.sizeof(_MI)
    _u32.GetMonitorInfoW(_u32.MonitorFromPoint(wt.POINT(0, 0), 1), ctypes.byref(mi))
    return mi.rcMonitor, mi.rcWork


def _cursor():
    pt = wt.POINT(); _u32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def _work_area_at(x, y):
    """Work area of the monitor at this point (or the nearest one)."""
    mi = _MI(); mi.cbSize = ctypes.sizeof(_MI)
    _u32.GetMonitorInfoW(_u32.MonitorFromPoint(wt.POINT(int(x), int(y)), 2), ctypes.byref(mi))
    return mi.rcWork


def _is_fullscreen(hwnd) -> bool:
    """A full-screen app (video, game, F11 browser): no title bar and it covers its whole monitor. Maximized
    windows keep their title bar, and the desktop / taskbar don't count."""
    if not hwnd:
        return False
    buf = ctypes.create_unicode_buffer(64)
    _u32.GetClassNameW(hwnd, buf, 64)
    if buf.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
        return False
    if _u32.GetWindowLongW(hwnd, -16) & 0x00C00000 == 0x00C00000:      # WS_CAPTION
        return False
    r, mi = wt.RECT(), _MI()
    mi.cbSize = ctypes.sizeof(_MI)
    if not _u32.GetWindowRect(hwnd, ctypes.byref(r)):
        return False
    _u32.GetMonitorInfoW(_u32.MonitorFromWindow(hwnd, 2), ctypes.byref(mi))
    m = mi.rcMonitor
    return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom


def _seen_fraction(hwnd, n=7) -> float:
    """How much of a window you can actually see, 0-1: a grid of points over it, each checked for which window is
    on top there. 0 = hidden, minimized, off every screen or completely covered by other windows."""
    if not hwnd:
        return 0.0
    hwnd = wt.HWND(int(hwnd))
    if not _u32.IsWindow(hwnd) or not _u32.IsWindowVisible(hwnd) or _u32.IsIconic(hwnd):
        return 0.0
    r = wt.RECT()
    if not _u32.GetWindowRect(hwnd, ctypes.byref(r)) or r.right - r.left < 40 or r.bottom - r.top < 40:
        return 0.0
    root = _u32.GetAncestor(hwnd, 2) or hwnd                          # GA_ROOT
    w, h, seen = r.right - r.left, r.bottom - r.top, 0
    for i in range(n):
        for j in range(n):
            pt = wt.POINT(int(r.left + w * (i + 0.5) / n), int(r.top + h * (j + 0.5) / n))
            if not _u32.MonitorFromPoint(pt, 0):                       # MONITOR_DEFAULTTONULL: off every screen
                continue
            top = _u32.WindowFromPoint(pt)
            if top and _u32.GetAncestor(top, 2) == root:
                seen += 1
    return seen / (n * n)


CHAT_SEEN_MIN = 0.12           # this much of the web chat showing = "you can see the chat" (6 of 49 grid points)


def _last_input():
    li = _LII(ctypes.sizeof(_LII), 0); _u32.GetLastInputInfo(ctypes.byref(li))
    return li.dwTime


class NoticeTimer:
    """When a notice on the pill goes away: never by itself while you aren't touching anything, so
    it's still there when you come back; a click outside it closes it; otherwise it goes after `secs` of you using
    the PC. Being away (locked, screen off, or AWAY_S without input) starts that time over, and the click or key
    that brings you back doesn't count as closing it."""
    AWAY_S, TOUCH_S, GRACE_S = 30.0, 2.0, 0.8

    def __init__(self, secs, now, tick, idle_s):
        self.secs = self.left = float(secs)
        self.t = self.back = now
        self.tick, self.touched = tick, now - idle_s

    def step(self, now, tick, locked, click, inside) -> bool:
        """Once per frame -> True = close it. tick = last input time, click = a mouse button just went down."""
        dt, self.t = min(0.25, max(0.0, now - self.t)), now
        if locked:
            self.tick, self.touched = tick, now - self.AWAY_S - 1
            return False
        if tick != self.tick:
            if now - self.touched > self.AWAY_S:       # you're back: the full time again
                self.left, self.back = self.secs, now
            self.tick, self.touched = tick, now
        if inside:
            self.left = self.secs                      # reading it: never closes, and the full time again after
            return False
        if click and now - self.back >= self.GRACE_S:
            return True
        if now - self.touched <= self.TOUCH_S:
            self.left -= dt
        return self.left <= 0


def _down(vk) -> bool:
    return bool(_u32.GetAsyncKeyState(vk) & 0x8000)


def _ease_out(t):
    return 1 - (1 - t) ** 3


def _ease_in(t):
    return t * t * t


def _hex(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def _mix(a, b, t):
    a, b = _hex(a), _hex(b)
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * max(0.0, min(1.0, t))) for x, y in zip(a, b))


def _rrect_pts(x0, y0, x1, y1, r):
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    return [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
            x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]


def _rrect(cv, x0, y0, x1, y1, r, **kw):
    kw.setdefault("outline", "")
    return cv.create_polygon(_rrect_pts(x0, y0, x1, y1, r), smooth=True, splinesteps=10, **kw)


def _clock(t):
    return time.strftime("%I:%M %p", time.localtime(t)).lstrip("0")


# ---------------------------------------------------------------- tiny markdown (bold, code, bullets)

_INLINE = re.compile(r"(\*\*[^*\n]+?\*\*|__[^_\n]+?__|`[^`\n]+?`)")


def _inline(s, base="n"):
    runs = []
    for part in _INLINE.split(s):
        if not part:
            continue
        if len(part) > 4 and part[:2] in ("**", "__") and part[-2:] == part[:2]:
            runs.append((part[2:-2], "b" if base == "n" else base))
        elif len(part) > 2 and part[0] == "`" and part[-1] == "`":
            runs.append((part[1:-1], "c"))
        else:
            runs.append((part, base))
    return runs


def parse_md(text):
    """-> blocks: (kind, bullet, runs, level). kind: p, li, h, code, gap. Run styles: n b c m h."""
    blocks, code = [], False
    for line in (text or "").replace("\r", "").split("\n"):
        if line.strip().startswith("```"):
            code = not code
            continue
        if code:
            blocks.append(("code", None, [(line.expandtabs(4) or " ", "m")], 0))
            continue
        if not line.strip():
            if blocks and blocks[-1][0] != "gap":
                blocks.append(("gap", None, [], 0))
            continue
        m = re.match(r"^(\s*)([-*•]|\d{1,3}[.)])\s+(.*)$", line)
        if m:
            bullet = "•" if m.group(2) in ("-", "*", "•") else m.group(2)
            blocks.append(("li", bullet, _inline(m.group(3)), min(3, len(m.group(1).expandtabs(4)) // 2)))
            continue
        m = re.match(r"^#{1,6}\s+(.*)$", line)
        if m:
            blocks.append(("h", None, _inline(m.group(1), "h"), 0))
            continue
        blocks.append(("p", None, _inline(line.strip()), 0))
    while blocks and blocks[-1][0] == "gap":
        blocks.pop()
    return blocks


def plain(text):
    """Markdown-free one-liner (pill preview)."""
    t = re.sub(r"\*\*|__|`+|^#+\s*", "", text or "", flags=re.M)
    t = re.sub(r"(?m)^\s*[-*•]\s+", "", t)
    return re.sub(r"\s+", " ", t).strip()


class _Block:
    __slots__ = ("kind", "tag", "y", "h", "off", "t0", "fades", "msg", "extra")

    def __init__(self, kind, tag, h, msg=None):
        self.kind, self.tag, self.h, self.msg = kind, tag, h, msg
        self.y, self.off, self.t0, self.fades, self.extra = 0, 0.0, None, [], {}


# ================================================================= the HUD

class Hud:
    BG, FG, SUB, MUTED = "#18181b", "#fafafa", "#a1a1aa", "#71717a"
    BORDER, PANEL, HOVER, FOCUS = "#2c2c33", "#222226", "#303038", "#4a4a55"
    USER_BG, BOT_BG, INPUT_BG = "#2b3650", "#232327", "#232327"
    ACCENT, BLUE, RED, GREEN = "#d97757", "#5b8cff", "#f87171", "#34d399"
    CODE_FG, CODE_BG = "#f2b880", "#121215"
    LISTEN_BG, LISTEN_EDGE = "#1a2238", "#2f4580"
    COLORS = {"listen": "#5b8cff", "think": "#f5a524", "act": "#a78bfa", "done": "#34d399",
              "error": "#f87171", "ask": "#5b8cff", "idle": "#d97757",
              "notice": "#f5a524", "ring": "#d97757", "mute": "#f5a524"}
    PULSING = {"listen", "think", "act", "ring"}
    STATUS_PULSING = {"listen", "think", "act"}     # listener states that take the pill over from a ring card
    ALPHA = 1.0                                       # solid: anything showing through looks blurry

    def __init__(self, log=print, chatlog=None):
        self.log, self.chatlog = log, chatlog
        self.on_action = lambda action: None
        self.on_mute = lambda which: None              # "unmute" / "dismiss" from the muted-audio card
        self.q: "queue.Queue" = queue.Queue()
        self.mic_level, self.prev_fg, self.chat_open, self.visible = 0.0, None, False, False

        self.root = tk.Tk(); self.root.withdraw()
        self.S = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
        fams = set(tkfont.families(self.root))
        icons = "Segoe Fluent Icons" if "Segoe Fluent Icons" in fams else "Segoe MDL2 Assets"
        F = lambda fam, size: tkfont.Font(self.root, family=fam, size=size)
        self.f_msg, self.f_bold = F("Segoe UI", 11), F("Segoe UI Semibold", 11)
        self.f_mono, self.f_h = F("Consolas", 10), F("Segoe UI Semibold", 12)
        self.f_meta, self.f_small, self.f_small_b = F("Segoe UI", 8), F("Segoe UI", 9), F("Segoe UI Semibold", 9)
        self.f_head, self.f_empty = F("Segoe UI Semibold", 12), F("Segoe UI Semibold", 15)
        self.f_icon, self.f_icon_s, self.f_icon_m = F(icons, 11), F(icons, 8), F(icons, 10)
        self.lh = self.f_msg.metrics("linespace")
        self.shapes = Shapes(self.root, self.BG)       # smooth dot, icons and buttons for the pill
        self.f_btn = F("Segoe UI Semibold", 10)

        w = self.win = tk.Toplevel(self.root)
        w.overrideredirect(True); w.attributes("-topmost", True); w.attributes("-alpha", 0.0)
        w.configure(bg=self.BG)
        w.geometry("10x10+-20000+-20000")
        self.CW, self.CH = self._chat_size()
        self._build_pill(); self._build_preview(); self._build_chat()
        w.update_idletasks(); w.update()
        self.hwnd = _u32.GetParent(w.winfo_id())
        ex = _u32.GetWindowLongW(self.hwnd, -20)
        _u32.SetWindowLongW(self.hwnd, -20, ex | 0x08000000 | 0x80 | 0x8)   # NOACTIVATE|TOOLWINDOW|TOPMOST
        try:
            pref = ctypes.c_int(2)                                           # Windows 11 rounded corners
            ctypes.windll.dwmapi.DwmSetWindowAttribute(wt.HWND(self.hwnd), 33, ctypes.byref(pref), 4)
        except Exception:
            pass
        try:                                                             # the app icon (taskbar, Alt+Tab)
            from tray import load_icon
            ico = Path(__file__).resolve().parent / "launcher" / "hey-claude.ico"
            for which, size in ((0, 16), (1, 32)):                       # ICON_SMALL, ICON_BIG
                h = load_icon(ico, size)
                if h:
                    _u32.SendMessageW(self.hwnd, 0x80, which, h)          # WM_SETICON
        except Exception as e:
            self.log(f"HUD: no app icon ({e!r}).")
        try:
            _set_app_identity(self.hwnd)
        except Exception as e:
            self.log(f"HUD: couldn't set the taskbar identity ({e!r}).")
        _u32.ShowWindow(self.hwnd, 0)
        # Never in any screenshot: not the program's own (screen context, `hey_claude.py --screens`, which runs
        # as a separate process) and not other capture tools. It stays fully visible on the monitor.
        if not _u32.SetWindowDisplayAffinity(self.hwnd, 0x11):           # WDA_EXCLUDEFROMCAPTURE
            self.log(f"HUD: couldn't exclude it from screenshots (error {ctypes.get_last_error()}).")

        self.mode = "hidden"                    # hidden | pill | chat
        self.geo, self.alpha, self.anim = (-20000, -20000, 10, 10), 0.0, None
        self.status = None                      # latest (state, title, detail, kind) from the listener
        self.peek, self.peek_t0, self.expanded = False, 0.0, False
        self.hover_t0 = self.out_t0 = self.edge_t0 = self.leave_t0 = None
        self.edge_armed = True                         # off after a mouse button is held at the edge (window drags)
        self.civ_t, self.civ = 0.0, False              # cache for _chat_in_view
        self.civ_check_t = 0.0
        self.hide_at, self.lingering, self.linger_start = None, False, 0.0
        self.notice, self.btn_was_down = None, False   # NoticeTimer while a notice is on the pill
        self.set_clipboard = None                      # set by the listener: text -> bool
        self.is_away = lambda: False                   # set by the listener: locked or the screen is off
        self.esc_was_down, self.f20_poll, self.f20_was = False, False, (False, 0.0)
        self.listening, self.listen_text, self.chip_kind = False, "", None
        self.speaking_now, self.mic_reason, self.menu_open = False, None, False
        self.net_ok, self.net_queued = True, 0           # offline status, shown on the pill (E3)
        self.clock, self.ring_shown, self.ring_sig, self.ring_toasted = None, False, None, False   # clock_engine
        self.chip_sig, self.clock_view, self.clock_t = None, None, 0.0
        self.notices_open = False                      # the notifications panel is showing in the chat window
        self.indicator, self.toast_until, self.inp_focused = None, 0.0, False
        self.msgs, self.blocks, self.content_h, self.view_h = [], [], 0, max(1, self.CH // 2)
        self.sy = self.sy_target = 0.0
        self.sb_seen, self.sb_drag = 0.0, None
        self.prev_loaded, self.sent, self.sent_i = None, [], None
        self.err_t = 0.0
        self.drag, self.pill_pos, self.chat_pos = None, None, None   # dragged positions (reset on close / hide)
        self.web = None                         # webchat.WebChat: the Claude-app-style chat window (start_web)
        self._activity_baseline()
        if chatlog is not None:
            try:
                self.msgs = list(chatlog.messages())
            except Exception as e:
                self.log(f"HUD: couldn't load the conversation: {e!r}")
        self._render_all()
        threading.Thread(target=self._hotkey_loop, daemon=True).start()
        self.root.after(30, self._tick)

    def px(self, v):
        return int(round(v * self.S))

    def _chat_size(self):
        mon, work = _primary()
        ww, wh = work.right - work.left, work.bottom - work.top
        return int(min(self.px(520), ww * 0.92)), int(min(self.px(640), wh * 0.82))

    # ============================================================ thread-safe API
    def show(self, state, title, detail="", hide_after=None, kind=None):
        self.q.put(("show", state, title, detail, hide_after, kind))

    def hide(self):
        self.q.put(("hide",))

    def notice_card(self, title, detail, seconds):
        """A notification: see NoticeTimer for when it goes away."""
        self.q.put(("notice_card", title, detail, seconds))

    @property
    def notice_up(self) -> bool:
        return self.mode == "pill" and self.visible and self.notice is not None

    def hide_after(self, seconds):
        self.q.put(("hide_after", seconds))

    def linger(self, seconds):
        """After a reply: stay until `seconds` pass (None = no limit) or the user moves on."""
        self.q.put(("linger", seconds))

    def chat_add(self, msg: dict):
        self.q.put(("add", dict(msg)))

    def chat_reset(self, manual=False):
        self.q.put(("reset", manual))

    def chat_load(self, msgs, current):
        """An older conversation was picked back up ("Continue this chat"): show it."""
        self.q.put(("load", [dict(m) for m in msgs], current))

    def speaking(self, on: bool):
        self.q.put(("speaking", bool(on)))

    def mic_state(self, reason):
        self.q.put(("mic", reason))

    def toast(self, text, seconds=2.4):
        self.q.put(("toast", text, seconds))

    def mute_card(self, on: bool, title="", detail=""):
        """From any thread (mute_watch.py): show / take away the "Device is muted" card with Unmute / Dismiss."""
        if on:
            try:
                import notices
                notices.add(title, detail.replace(" Unmute?", ""), "muted")
                self.notice_logged()
            except Exception as e:
                self.log(f"Notification history: {e!r}")
        self.q.put(("mute_card", bool(on), title, detail))

    def quit(self):
        self.q.put(("quit",))

    def open_chat_async(self):
        """From any thread (tray icon, taskbar launcher): open the chat window."""
        self.q.put(("open_chat",))

    # ---- for the web chat window only (the classic chat ignores these)
    def chat_event(self, ev: dict):
        """A live step while a model works: tool call, tool result, thinking."""
        self.q.put(("event", dict(ev)))

    def usage(self, u: dict):
        self.q.put(("usage", dict(u or {})))

    def net(self, ok: bool, queued: int = 0):
        self.q.put(("net", bool(ok), int(queued)))

    def theme(self, t: dict):
        self.q.put(("theme", dict(t or {})))

    def pick(self, p: dict):
        self.q.put(("pick", dict(p or {})))

    def labels(self, d: dict):
        """Exact model names ("Opus 5.5") changed."""
        self.q.put(("labels", dict(d or {})))

    def attach_clock(self, engine):
        """clock_engine.ClockEngine (Tk thread): the ring card and the running-timer chips come from it."""
        self.clock = engine

    def notice_logged(self):
        """From any thread: the notification history changed (the bell's unread dot, the open panel)."""
        self.q.put(("notices", False))

    def open_notices_async(self):
        """From any thread: open the notifications panel in the chat window."""
        self.q.put(("notices", True))

    def open_clock_async(self, tab="timers"):
        """From any thread: open the timers / alarms / stopwatch panel."""
        self.q.put(("open_clock", tab))

    def start_web(self, init_fn):
        """Use the Claude-app-style chat window (chat_window.py). Falls back to the classic chat on failure."""
        try:
            from webchat import WebChat
            self.web = WebChat(self, self.log, init_fn)
        except Exception as e:
            self.log(f"Chat window unavailable ({e!r}); using the classic chat.")
            self.web = None

    @property
    def web_ok(self) -> bool:
        return self.web is not None and self.web.ok

    def web_action(self, a):
        """From the web chat (its link thread): typed messages are mirrored here too (pill preview)."""
        if a and a[0] == "clock_view":                 # the timers panel opened / closed (state awareness)
            self.clock_view = (a[1] if len(a) > 1 else None) or None
            return
        if a and a[0] == "notices_view":
            self.notices_open = bool(len(a) > 1 and a[1])
            return
        if a and a[0] == "send" and len(a) > 1:
            self.q.put(("add_local", {"role": "user", "text": a[1], "source": "typed", "t": time.time()}))
        self._act(a[0] if len(a) == 1 else a)          # one-word actions as plain strings (stop/restart fast paths)

    @contextlib.contextmanager
    def capture_hidden(self):
        """Screenshots never include the HUD (it is always excluded from capture, see __init__)."""
        yield

    # ============================================================ building: pill + preview
    def _build_pill(self):
        px = self.px
        fr = self.pill_fr = tk.Frame(self.win, bg=self.BG, padx=px(16), pady=px(12))
        self.dot_size = px(12)
        self.dot = tk.Label(fr, bg=self.BG, bd=0, padx=0, pady=0, highlightthickness=0)
        self.dot.grid(row=0, column=0, padx=(0, px(10)), pady=(px(3), 0))   # level with the middle of the title's letters
        self.dot_color = self.COLORS["listen"]
        self._dot_draw()
        self.title = tk.Label(fr, font=("Segoe UI Semibold", 12), fg=self.FG, bg=self.BG, anchor="w", bd=0, padx=0, pady=0)
        self.title.grid(row=0, column=1, sticky="w")
        self.detail = tk.Label(fr, font=("Segoe UI", 11), fg=self.SUB, bg=self.BG, anchor="w", bd=0, padx=0, pady=0,
                               justify="left", wraplength=px(360))
        self.detail.grid(row=1, column=1, columnspan=2, sticky="w", pady=(px(3), 0))
        fr.grid_columnconfigure(1, minsize=px(190), weight=1)
        self.btns = tk.Frame(fr, bg=self.BG)
        self.btns.grid(row=0, column=2, rowspan=2, sticky="e", padx=(px(12), 0))
        for strokes, color, action in ((CHECK, "#34d399", "finish"), (CROSS, "#f87171", "cancel")):
            self._pill_icon(self.btns, px(28), strokes, color, "#27272a", "#3f3f46",
                           "<Button-1>", lambda a=action: self._act(a)).pack(side="left", padx=(0 if action == "finish" else px(6), 0))
        self.btns.grid_remove()
        # copy and x on a notice (their place is kept; they only show while the mouse is on the pill)
        self.notice_btns = tk.Frame(fr, bg=self.BG)
        self.notice_btns.grid(row=0, column=2, sticky="e", padx=(px(12), 0), pady=(px(2), 0))
        self.notice_copy, self.notice_x = (tk.Label(self.notice_btns, bg=self.BG, bd=0, padx=0, pady=0,
                                                    highlightthickness=0, cursor="hand2") for _ in range(2))
        self.notice_copy.pack(side="left", padx=(0, px(4)))
        self.notice_x.pack(side="left")
        self.copied_until, self.nb_shown = 0.0, False
        for b, fn in ((self.notice_copy, self._notice_copy), (self.notice_x, lambda: self._pill_hide(force=True))):
            b.hot = False
            b.bind("<Enter>", lambda e, b=b: (setattr(b, "hot", True), self._nb_draw()))
            b.bind("<Leave>", lambda e, b=b: (setattr(b, "hot", False), self._nb_draw()))
            b.bind("<ButtonRelease-1>", lambda e, fn=fn: (fn(), "break")[1])
        self._nb_draw(False)
        self.notice_btns.grid_remove()
        # the ring card's buttons (rounded, drawn at the screen's real size)
        self.f_title_n, self.f_ring = ("Segoe UI Semibold", 12), ("Segoe UI Semibold", 22)
        self.ring_row = tk.Frame(fr, bg=self.BG)
        self.ring_row.grid(row=2, column=1, columnspan=2, sticky="w", pady=(px(12), 0))
        self.ring_main = self._flat_btn(self.ring_row, "Dismiss", lambda: self._ring_btn("dismiss"), primary=True)
        self.ring_main.pack(side="left")
        self.ring_more = self._flat_btn(self.ring_row, "", lambda: self._ring_btn("more"))
        self.ring_more.pack(side="left", padx=(px(8), 0))
        self.ring_row.grid_remove()
        # the muted-audio card's buttons (mute_watch.py: sound is playing while the device is muted)
        self.mute_row = tk.Frame(fr, bg=self.BG)
        self.mute_row.grid(row=2, column=1, columnspan=2, sticky="w", pady=(px(12), 0))
        self._flat_btn(self.mute_row, "Unmute", lambda: self._mute_btn("unmute"), primary=True).pack(side="left")
        self._flat_btn(self.mute_row, "Dismiss", lambda: self._mute_btn("dismiss")).pack(side="left", padx=(px(8), 0))
        self.mute_row.grid_remove()
        self.mute_toasted = False
        # running timers / alarms / stopwatch on the dropped idle pill
        self.chip_row = tk.Frame(fr, bg=self.BG)
        self.chip_row.grid(row=3, column=1, columnspan=2, sticky="w", pady=(px(10), 0))
        self.chip_row.grid_remove()
        self.chip_lbls = []
        for widget in (fr, self.title, self.detail, self.dot):
            self._bind_pill(widget)
            widget.configure(cursor="hand2")

    def _dot_draw(self, r=3.9):
        """The status dot, r in unscaled pixels (in quarter steps: _tick pulses it, and each size is kept)."""
        self.dot_r = r
        self.dot.config(image=self.shapes.dot(self.dot_size, round(r * self.S * 4) / 4, self.dot_color))

    def _nb_draw(self, shown=None):
        """Copy and x on a notice: empty until the mouse is on the pill, lit while it's on the button itself; copy
        is a green check for a moment after it worked."""
        self.nb_shown = self.nb_shown if shown is None else shown
        for b, strokes in ((self.notice_copy, COPY), (self.notice_x, CROSS)):
            color = (self.FG if b.hot else self.SUB) if self.nb_shown else None
            if b is self.notice_copy and self.copied_until:
                strokes, color = CHECK, self.nb_shown and "#34d399" or None
            b.config(image=self.shapes.icon(self.px(20), strokes, color, 1.3 * self.S,
                                            "#34343b" if self.nb_shown and b.hot else None))

    def _notice_copy(self):
        text = "\n".join(t for t in (self.title.cget("text"), self.detail.cget("text")) if t)
        try:
            if not (self.set_clipboard and self.set_clipboard(text)):
                self.root.clipboard_clear(); self.root.clipboard_append(text)
        except Exception as e:
            self.log(f"HUD: couldn't copy the notice ({e!r}).")
            return
        self.copied_until = time.time() + 1.2
        self._nb_draw()

    def _pill_icon(self, parent, size, strokes, color, bg, hover, event, fn):
        img = lambda c: self.shapes.icon(size, strokes, color, 1.9 * self.S, c)
        b = tk.Label(parent, image=img(bg), bg=self.BG, bd=0, padx=0, pady=0, highlightthickness=0, cursor="hand2")
        b.bind("<Enter>", lambda e: b.config(image=img(hover)))
        b.bind("<Leave>", lambda e: b.config(image=img(bg)))
        b.bind(event, lambda e: (fn(), "break")[1])
        return b

    def _round_btn(self, parent, text, fn, font, bg, hover, fg, padx, pady):
        """A rounded button: the box is an image under the label's text. _btn_text changes the text."""
        b = tk.Label(parent, font=font, fg=fg, bg=self.BG, compound="center", bd=0, padx=0, pady=0,
                     highlightthickness=0, cursor="hand2")
        b.look = [bg, font, padx, pady]

        def paint(c):
            b.look[0] = c
            self._btn_text(b, b.cget("text"))
        b.bind("<Enter>", lambda e: paint(hover))
        b.bind("<Leave>", lambda e: paint(bg))
        b.bind("<ButtonRelease-1>", lambda e: (fn(), "break")[1])
        self._btn_text(b, text)
        return b

    def _btn_text(self, b, text):
        bg, font, padx, pady = b.look
        h = font.metrics("linespace") + 2 * pady
        b.config(text=text, image=self.shapes.box(max(h, font.measure(text) + 2 * padx), h, self.px(8), bg))

    def _flat_btn(self, parent, text, fn, primary=False):
        bg, hv = ("#d97757", "#e48a6c") if primary else ("#2f2f35", "#3f3f46")
        return self._round_btn(parent, text, fn, self.f_btn, bg, hv, "#1b1209" if primary else self.FG,
                               self.px(14), self.px(5))

    def _bind_pill(self, widget):
        """Click = open the chat; press and drag = move the pill."""
        widget.bind("<ButtonPress-1>", lambda e: self._drag_start("pill"))
        widget.bind("<B1-Motion>", lambda e: self._drag_move())
        widget.bind("<ButtonRelease-1>", lambda e: self._drag_end())

    def _build_preview(self):
        p = self.prev_fr = tk.Frame(self.win, bg=self.BG, cursor="hand2")
        tk.Frame(p, bg=self.BORDER, height=1).pack(fill="x", padx=self.px(16))
        self.prev_rows = tk.Frame(p, bg=self.BG, cursor="hand2")
        self.prev_rows.pack(fill="x", padx=self.px(16), pady=(self.px(10), self.px(2)))
        self.prev_foot = tk.Label(p, text="Click to open the chat  ·  F20", font=self.f_meta, fg=self.MUTED,
                                  bg=self.BG, cursor="hand2")
        self.prev_foot.pack(pady=(self.px(2), self.px(10)))
        for wdg in (p, self.prev_rows, self.prev_foot):
            self._bind_pill(wdg)

    def _fill_preview(self, width):
        for c in self.prev_rows.winfo_children():
            c.destroy()
        self.prev_foot.config(text=self._peek_sub(), fg=self.MUTED if self.net_ok else self.COLORS["notice"])
        last = [m for m in self.msgs if m.get("role") in ("user", "assistant")][-3:]
        wrap = max(120, width - 2 * self.px(16) - self.px(56))
        avg = max(1.0, self.f_small.measure("abcdefghijklmnopqrstuvwxyz ") / 27)
        limit = max(20, int(2 * wrap / avg) - 4)
        if not last:
            lbl = tk.Label(self.prev_rows, text="No messages yet. Click to start a chat.", font=self.f_small,
                           fg=self.SUB, bg=self.BG, cursor="hand2")
            lbl.pack(anchor="w"); self._bind_pill(lbl)
            return
        for m in last:
            row = tk.Frame(self.prev_rows, bg=self.BG, cursor="hand2")
            row.pack(fill="x", pady=(0, self.px(5)))
            you = m.get("role") == "user"
            who = tk.Label(row, text="You" if you else "Claude", font=self.f_small_b, width=6, anchor="nw",
                           fg=self.BLUE if you else self.ACCENT, bg=self.BG, cursor="hand2")
            who.pack(side="left", anchor="n")
            s = plain(m.get("text", ""))
            if len(s) > limit:
                s = s[:limit].rsplit(" ", 1)[0] + "…"
            txt = tk.Label(row, text=s, font=self.f_small, fg=self.FG if you else self.SUB, bg=self.BG,
                           justify="left", anchor="w", wraplength=wrap, cursor="hand2")
            txt.pack(side="left", fill="x")
            for wdg in (row, who, txt):
                self._bind_pill(wdg)

    # ============================================================ building: chat window
    def _icon_btn(self, parent, glyph, fn, fg=None, font=None):
        b = tk.Label(parent, text=glyph, font=font or self.f_icon, fg=fg or self.SUB, bg=self.BG, cursor="hand2",
                     padx=self.px(8), pady=self.px(5))
        b.bind("<Enter>", lambda e: b.config(bg=self.HOVER, fg=self.FG))
        b.bind("<Leave>", lambda e: b.config(bg=self.BG, fg=fg or self.SUB))
        b.bind("<Button-1>", lambda e: (fn(), "break")[1])
        return b

    def _build_chat(self):
        px = self.px
        c = self.chat_fr = tk.Frame(self.win, bg=self.BG)
        # header: dot, title, status · stop-speaking, settings, close
        h = self.header = tk.Frame(c, bg=self.BG, height=px(50))
        h.pack(side="top", fill="x"); h.pack_propagate(False)
        self.hdot = tk.Canvas(h, width=px(12), height=px(12), bg=self.BG, highlightthickness=0)
        self.hdot.pack(side="left", padx=(px(18), px(10)))
        self.hdot_id = self.hdot.create_oval(px(1), px(1), px(11), px(11), fill=self.ACCENT, outline="")
        self.htitle = tk.Label(h, text="Hey Claude", font=self.f_head, fg=self.FG, bg=self.BG)
        self.htitle.pack(side="left")
        self.hstatus = tk.Label(h, text="Ready", font=self.f_small, fg=self.SUB, bg=self.BG)
        self.hstatus.pack(side="left", padx=(px(10), 0), pady=(px(2), 0))
        self.b_close = self._icon_btn(h, ICON["close"], self.close_chat)
        self.b_close.pack(side="right", padx=(px(2), px(10)))
        self.b_gear = self._icon_btn(h, ICON["gear"], self._toggle_menu)
        self.b_gear.pack(side="right")
        self.b_hush = self._icon_btn(h, ICON["stop"], lambda: self._act("hush"), font=self.f_icon_m)
        tk.Frame(c, bg=self.BORDER, height=1).pack(side="top", fill="x")

        # composer (bottom): follow-up chip, text box / listening panel
        co = self.comp_outer = tk.Frame(c, bg=self.BG)
        co.pack(side="bottom", fill="x", padx=px(14), pady=(px(6), px(14)))
        self.chip = tk.Frame(co, bg=self.BG)
        self.chip_dot = tk.Canvas(self.chip, width=px(8), height=px(8), bg=self.BG, highlightthickness=0)
        self.chip_dot.create_oval(0, 0, px(8), px(8), fill=self.BLUE, outline="")
        self.chip_dot.pack(side="left", padx=(px(4), px(8)))
        self.chip_lbl = tk.Label(self.chip, font=self.f_small, fg=self.BLUE, bg=self.BG)
        self.chip_lbl.pack(side="left")
        self.chip_x = tk.Label(self.chip, text="Cancel", font=self.f_small, fg=self.MUTED, bg=self.BG, cursor="hand2")
        self.chip_x.pack(side="left", padx=(px(12), 0))
        self.chip_x.bind("<Button-1>", lambda e: self._act("cancel"))
        self.chip_x.bind("<Enter>", lambda e: self.chip_x.config(fg=self.FG))
        self.chip_x.bind("<Leave>", lambda e: self.chip_x.config(fg=self.MUTED))

        self.comp = tk.Canvas(co, bg=self.BG, highlightthickness=0, height=px(48))
        self.comp.pack(fill="x")
        self.inp = tk.Text(self.comp, font=self.f_msg, bg=self.INPUT_BG, fg=self.FG, insertbackground=self.FG,
                           insertwidth=max(1, px(1)), relief="flat", bd=0, highlightthickness=0, wrap="word",
                           height=1, undo=True, maxundo=-1, padx=0, pady=0, selectbackground="#3d4f7a",
                           selectforeground=self.FG, exportselection=True)
        self.comp_win = self.comp.create_window(0, 0, anchor="nw", window=self.inp)
        self.ph = tk.Label(self.comp, text="Message Claude…", font=self.f_msg, fg=self.MUTED, bg=self.INPUT_BG,
                           cursor="xterm", padx=0, pady=0, bd=0)
        self.ph.bind("<Button-1>", lambda e: self.inp.focus_set())
        self.ph_win = self.comp.create_window(0, 0, anchor="nw", window=self.ph)
        self.comp.bind("<Configure>", lambda e: self._comp_layout())
        self.comp.tag_bind("send", "<Button-1>", lambda e: self._send())
        self.comp.tag_bind("mic", "<Button-1>", lambda e: self._act("mic"))
        for t in ("send", "mic"):
            self.comp.tag_bind(t, "<Enter>", lambda e, t=t: self._comp_hover(t, True))
            self.comp.tag_bind(t, "<Leave>", lambda e, t=t: self._comp_hover(t, False))
        self.comp_hover = None
        i = self.inp
        i.bind("<Return>", lambda e: (self._send(), "break")[1])
        i.bind("<Shift-Return>", lambda e: None)
        i.bind("<KP_Enter>", lambda e: (self._send(), "break")[1])
        i.bind("<Escape>", lambda e: (self._escape(), "break")[1])
        i.bind("<Up>", self._recall_up)
        i.bind("<Down>", self._recall_down)
        i.bind("<KeyRelease>", lambda e: self._inp_changed())
        i.bind("<<Paste>>", lambda e: self.root.after(1, self._inp_changed))
        i.bind("<<Cut>>", lambda e: self.root.after(1, self._inp_changed))
        i.bind("<FocusIn>", lambda e: self._set_inp_focus(True))
        i.bind("<FocusOut>", lambda e: self._set_inp_focus(False))
        self.inp_lines = 1

        self.lpan = tk.Canvas(co, bg=self.BG, highlightthickness=0, height=px(64))
        self.lpan.bind("<Configure>", lambda e: self._lpan_build())
        self.lpan.tag_bind("ok", "<Button-1>", lambda e: self._act("finish"))
        self.lpan.tag_bind("no", "<Button-1>", lambda e: self._act("cancel"))
        for t in ("ok", "no"):
            self.lpan.tag_bind(t, "<Enter>", lambda e: self.lpan.config(cursor="hand2"))
            self.lpan.tag_bind(t, "<Leave>", lambda e: self.lpan.config(cursor=""))
        self.bars, self.bar_lvl = [], 0.0

        # transcript (fills the middle)
        b = self.body = tk.Frame(c, bg=self.BG)
        b.pack(side="top", fill="both", expand=True)
        self.tcv = tk.Canvas(b, bg=self.BG, highlightthickness=0, bd=0, yscrollincrement=1)
        self.tcv.pack(fill="both", expand=True)
        self.tcv.bind("<Configure>", self._tcv_configure)
        self.tcv.bind("<Button-1>", lambda e: self._close_menu())
        self.sb = tk.Canvas(b, width=px(6), bg=self.BG, highlightthickness=0, bd=0)
        self.sb.place(relx=1.0, x=-px(5), y=px(6), relheight=1.0, height=-px(12), anchor="ne")
        self.sb_thumb = _rrect(self.sb, 0, 0, px(6), px(30), px(3), fill=self.BG)
        self.sb.bind("<Button-1>", self._sb_press)
        self.sb.bind("<B1-Motion>", self._sb_drag)
        self.sb.bind("<ButtonRelease-1>", lambda e: setattr(self, "sb_drag", None))
        self.jump = tk.Label(b, text=ICON["down"], font=self.f_icon_m, fg=self.FG, bg=self.HOVER,
                             padx=px(9), pady=px(6), cursor="hand2")
        self.jump.bind("<Button-1>", lambda e: self._scroll_bottom())
        self.jump_shown = False
        self.toast_lbl = tk.Label(b, font=self.f_small, fg=self.FG, bg="#2a2a31", padx=px(14), pady=px(6))
        self.root.bind_all("<MouseWheel>", self._wheel, add="+")

        # settings menu (gear)
        m = self.menu = tk.Frame(c, bg=self.PANEL, highlightthickness=1, highlightbackground=self.BORDER,
                                 highlightcolor=self.BORDER)
        self.confirms, self.confirm_job = {}, None     # action -> (label, normal text); needs a second click
        for item in ((ICON["add"], "New conversation", lambda: (self._close_menu(), self._act("new"))),
                     (ICON["mic"], "Set up voice match", lambda: (self._close_menu(), self._act("enroll"))),
                     (ICON["folder"], "Open conversation logs", self._open_logs),
                     None,                             # divider
                     (ICON["restart"], "Restart Hey Claude", "restart"),
                     (ICON["power"], "Shut down Hey Claude", "shutdown")):
            if item is None:
                tk.Frame(m, bg=self.BORDER, height=1).pack(fill="x", pady=px(3))
                continue
            icon, text, fn = item
            row = tk.Frame(m, bg=self.PANEL, cursor="hand2")
            row.pack(fill="x")
            a = tk.Label(row, text=icon, font=self.f_icon_m, fg=self.SUB, bg=self.PANEL, padx=px(12), pady=px(9))
            a.pack(side="left")
            t = tk.Label(row, text=text, font=self.f_small, fg=self.FG, bg=self.PANEL, padx=0, pady=px(9))
            t.pack(side="left", padx=(0, px(18)))
            if isinstance(fn, str):
                self.confirms[fn] = (t, text)
                fn = lambda action=fn: self._menu_confirm(action)
            parts = (row, a, t)
            for wdg in parts:
                wdg.bind("<Enter>", lambda e, ps=parts: [p.config(bg=self.HOVER) for p in ps])
                wdg.bind("<Leave>", lambda e, ps=parts: [p.config(bg=self.PANEL) for p in ps])
                wdg.bind("<Button-1>", lambda e, fn=fn: (fn(), "break")[1])
        # the header is the title bar: press and drag it to move the chat window (like any app)
        for wdg in (self.header, self.hstatus, self.htitle, self.hdot):
            wdg.bind("<ButtonPress-1>", lambda e: (self._close_menu(), self._drag_start("chat")))
            wdg.bind("<B1-Motion>", lambda e: self._drag_move())
            wdg.bind("<ButtonRelease-1>", lambda e: self._drag_end())

    # ============================================================ composer
    def _inp_text(self):
        return self.inp.get("1.0", "end-1c")

    def _inp_changed(self):
        try:
            n = self.inp.count("1.0", "end", "displaylines")
            n = n[0] if isinstance(n, tuple) else (n or 1)
        except Exception:
            n = int(self.inp.index("end-1c").split(".")[0])
        empty = not self._inp_text()
        if empty:
            self.comp.itemconfigure(self.ph_win, state="normal"); self.ph.lift()
        else:
            self.comp.itemconfigure(self.ph_win, state="hidden")
        n = max(1, min(6, n))
        if n != self.inp_lines:
            self.inp_lines = n
            self._comp_layout()
        else:
            self._comp_paint()

    def _set_inp_focus(self, on):
        self.inp_focused = on
        self._comp_paint()

    def _comp_hover(self, tag, on):
        # only recolor here: recreating the item under the mouse would fire Leave/Enter forever
        self.comp_hover = tag if on else None
        self.comp.config(cursor="hand2" if on else "")
        self._comp_paint()

    def _comp_paint(self):
        ids = getattr(self, "comp_ids", None)
        if not ids:
            return
        cv = self.comp
        has = bool(self._inp_text().strip())
        off = self.mic_reason not in (None, "on battery")
        cv.itemconfigure(ids["box"], outline=self.FOCUS if self.inp_focused else self.BORDER)
        fill = self.ACCENT if has else self.HOVER
        if has and self.comp_hover == "send":
            fill = "#e08a6c"
        cv.itemconfigure(ids["send_bg"], fill=fill)
        cv.itemconfigure(ids["send"], fill=self.FG if has else self.MUTED)
        hov = self.comp_hover == "mic" and not off
        cv.itemconfigure(ids["mic_bg"], fill=self.HOVER if hov else self.INPUT_BG)
        cv.itemconfigure(ids["mic"], fill=self.MUTED if off else (self.FG if hov else self.SUB))

    def _comp_layout(self):
        px, cv = self.px, self.comp
        cw = cv.winfo_width()
        if cw < 50:
            cw = self.CW - 2 * px(14)
        th = self.inp_lines * self.lh
        pad_y, pad_x, btn = px(11), px(16), px(32)
        h = th + 2 * pad_y
        if int(float(cv.cget("height"))) != h:
            cv.configure(height=h)
        cv.delete("deco")
        text_w = max(50, cw - pad_x - 2 * btn - px(22))
        cv.coords(self.comp_win, pad_x, pad_y)
        cv.itemconfigure(self.comp_win, width=text_w, height=th)
        cv.coords(self.ph_win, pad_x + px(2), pad_y)
        cy = h / 2 if self.inp_lines == 1 else h - pad_y - self.lh / 2
        sx = cw - px(8) - btn / 2
        mx = sx - btn - px(2)
        r = btn / 2
        self.comp_ids = {
            "box": _rrect(cv, 1, 1, cw - 1, h - 1, px(18), fill=self.INPUT_BG, outline=self.BORDER, width=1,
                          tags="deco"),
            "send_bg": cv.create_oval(sx - r, cy - r, sx + r, cy + r, outline="", tags=("deco", "send")),
            "send": cv.create_text(sx, cy, text=ICON["send"], font=self.f_icon_m, tags=("deco", "send")),
            "mic_bg": cv.create_oval(mx - r, cy - r, mx + r, cy + r, outline="", tags=("deco", "mic")),
            "mic": cv.create_text(mx, cy, text=ICON["mic"], font=self.f_icon_m, tags=("deco", "mic")),
        }
        self._comp_paint()

    def _send(self):
        text = self._inp_text().strip()
        if not text:
            return
        self.inp.delete("1.0", "end"); self.inp.edit_reset()
        self.sent.append(text); self.sent = self.sent[-50:]; self.sent_i = None
        self._inp_changed()
        self._add_msg({"role": "user", "text": text, "source": "typed", "t": time.time()}, mine=True)
        self._act(("send", text))

    def _recall_up(self, e):
        if not self.sent or (self._inp_text() and self.sent_i is None):
            return None
        if self.inp.compare("insert", ">", "1.end"):
            return None                                # moving up inside a multi-line draft
        self.sent_i = len(self.sent) - 1 if self.sent_i is None else max(0, self.sent_i - 1)
        self.inp.delete("1.0", "end"); self.inp.insert("1.0", self.sent[self.sent_i])
        self._inp_changed()
        return "break"

    def _recall_down(self, e):
        if self.sent_i is None:
            return None
        self.sent_i += 1
        self.inp.delete("1.0", "end")
        if self.sent_i < len(self.sent):
            self.inp.insert("1.0", self.sent[self.sent_i])
        else:
            self.sent_i = None
        self._inp_changed()
        return "break"

    def _escape(self):
        if self.menu_open:
            self._close_menu()
        else:
            self.close_chat()

    # ============================================================ listening panel / chip
    def _set_listening(self, on, text=""):
        text = (text or "").strip()
        if on:
            changed = text != self.listen_text or not self.listening
            self.listen_text = text
            if not self.listening:
                self.listening = True
                self.comp.pack_forget(); self.chip.pack_forget()
                self.lpan.pack(fill="x")
            if changed:
                self._lpan_build()
        elif self.listening:
            self.listening = False
            self.lpan.pack_forget()
            self.comp.pack(fill="x")
            self._comp_layout()
            if self.chat_open and _u32.GetForegroundWindow() == self.hwnd:
                self.inp.focus_set()

    def _set_chip(self, kind):
        if kind == self.chip_kind:
            return
        self.chip_kind = kind
        if kind and not self.listening:
            self.chip_lbl.config(text="Listening for your answer…" if kind == "answer" else "Listening for a follow-up…")
            self.chip.pack(side="top", fill="x", pady=(0, self.px(8)), before=self.comp)
        else:
            self.chip.pack_forget()

    def _lpan_build(self):
        if not self.listening:
            return
        px, cv = self.px, self.lpan
        cw = cv.winfo_width()
        if cw < 50:
            cw = self.CW - 2 * px(14)
        btn = px(30)
        text_x = px(70)
        wrap = max(80, cw - text_x - 2 * btn - px(34))
        body = self.listen_text or "Go ahead, I'm listening."
        lines = max(1, min(3, math.ceil(self.f_msg.measure(body) / wrap + 0.15)))
        h = max(px(64), px(30) + px(16) + lines * self.lh)
        cv.configure(height=h)
        cv.delete("all")
        _rrect(cv, 1, 1, cw - 1, h - 1, px(18), fill=self.LISTEN_BG, outline=self.LISTEN_EDGE, width=1)
        cv.create_text(text_x, px(12), text="Listening…", font=self.f_small_b, fill=self.BLUE, anchor="nw")
        cv.create_text(text_x, px(12) + self.f_small_b.metrics("linespace") + px(2), text=body, width=wrap,
                       font=self.f_msg, fill=self.FG if self.listen_text else self.SUB, anchor="nw")
        cy = h / 2
        ox, nx = cw - px(14) - btn * 1.5 - px(6), cw - px(14) - btn / 2
        r = btn / 2
        cv.create_oval(ox - r, cy - r, ox + r, cy + r, fill="#203528", outline="", tags="ok")
        cv.create_text(ox, cy, text=ICON["check"], font=self.f_icon_m, fill=self.GREEN, tags="ok")
        cv.create_oval(nx - r, cy - r, nx + r, cy + r, fill="#3a2024", outline="", tags="no")
        cv.create_text(nx, cy, text=ICON["cancel"], font=self.f_icon_s, fill=self.RED, tags="no")
        self.bars = []
        for k in range(5):
            x = px(22) + k * px(7)
            self.bars.append(cv.create_line(x, cy - 2, x, cy + 2, width=px(4), capstyle="round", fill=self.BLUE))
        self.bar_cy = cy

    def _animate_bars(self, now):
        if not self.bars:
            return
        rms = max(1e-5, float(self.mic_level or 0.0))
        target = max(0.0, min(1.0, (20 * math.log10(rms) + 52) / 34))
        self.bar_lvl += (target - self.bar_lvl) * 0.35
        px = self.px
        for k, item in enumerate(self.bars):
            shape = (0.55, 0.85, 1.0, 0.8, 0.6)[k]
            wob = 0.55 + 0.45 * math.sin(now * 9.0 + k * 1.3)
            hh = px(3) + px(17) * shape * (0.18 + 0.82 * self.bar_lvl) * wob
            x = px(22) + k * px(7)
            self.lpan.coords(item, x, self.bar_cy - hh / 2, x, self.bar_cy + hh / 2)

    # ============================================================ transcript: layout
    def _fonts(self, style):
        return {"n": self.f_msg, "b": self.f_bold, "c": self.f_mono, "m": self.f_mono, "h": self.f_h}[style]

    def _layout(self, text, maxw, md=True):
        """Word-wrap tiny-markdown text (md=False: exactly as typed).
        -> (runs [(x, y, text, style)], used width, height, code rows)."""
        out, codes = [], []
        y, used, first = 0.0, 0, True
        sp = self.f_msg.measure(" ")
        if md:
            blocks = parse_md(text)
        else:
            blocks = [("p", None, [(ln, "n")], 0) if ln.strip() else ("gap", None, [], 0)
                      for ln in (text or "").replace("\r", "").split("\n")]
        for kind, bullet, runs, level in blocks:
            if kind == "gap":
                y += self.lh * 0.5
                continue
            line_h = self.f_h.metrics("linespace") if kind == "h" else self.lh
            if kind == "code":
                line_h = self.f_mono.metrics("linespace")
            if kind == "h" and not first:
                y += self.lh * 0.2
            first = False
            x0 = 0
            if kind == "li":
                x0 = level * self.px(14)
                out.append((x0, y, bullet, "n"))
                x0 += max(self.f_msg.measure(bullet) + sp * 2, self.px(16))
            x, cur, top = x0, None, y

            def flush():
                nonlocal cur, used
                if cur and cur[2].strip():
                    t = cur[2].rstrip() if kind != "code" else cur[2]
                    out.append((cur[0], cur[1], t, cur[3]))
                    used = max(used, cur[0] + self._fonts(cur[3]).measure(t))
                cur = None

            for text_run, style in runs:
                f = self._fonts(style)
                for tok in re.findall(r"\S+|\s+", text_run):
                    if tok.isspace():
                        if x == x0 and kind != "code":
                            continue
                        tok = tok.replace("\t", "    ")
                        wdt = f.measure(tok)
                        if cur and cur[3] == style:
                            cur[2] += tok
                        else:
                            flush(); cur = [x, y, tok, style]
                        x += wdt
                        continue
                    wdt = f.measure(tok)
                    if x + wdt > maxw and x > x0:
                        flush(); y += line_h; x = x0
                    while wdt > maxw - x0 and len(tok) > 1:    # one very long word: break it
                        n = len(tok)
                        while n > 1 and f.measure(tok[:n]) > maxw - x:
                            n -= 1
                        flush(); out.append((x, y, tok[:n], style))
                        used = max(used, x + f.measure(tok[:n]))
                        tok = tok[n:]; wdt = f.measure(tok); y += line_h; x = x0
                    if cur and cur[3] == style:
                        cur[2] += tok
                    else:
                        flush(); cur = [x, y, tok, style]
                    x += wdt
            flush()
            y += line_h
            if kind == "code":
                codes.append((top, y))
        return out, max(used, 1), max(y, self.lh), codes

    def _tag(self):
        self._tagn = getattr(self, "_tagn", 0) + 1
        return f"b{self._tagn}"

    def _side(self):
        return self.px(18)

    def _draw_msg(self, m, y):
        """Draw one message at y. -> _Block."""
        px, cv, role = self.px, self.tcv, m.get("role")
        tag = self._tag()
        if role in ("note", "divider"):
            text = m.get("text", "")
            if role == "divider":
                fh = self.f_small.metrics("linespace")
                cy = y + fh / 2 + px(6)
                tw = self.f_small.measure(text) + px(24)
                mid = self.CW / 2
                b = _Block("divider", tag, fh + px(12), m)
                ids = [cv.create_line(self._side() + px(8), cy, mid - tw / 2, cy, fill=self.BORDER, tags=tag),
                       cv.create_line(mid + tw / 2, cy, self.CW - self._side() - px(8), cy, fill=self.BORDER, tags=tag)]
                t = cv.create_text(mid, cy, text=text, font=self.f_small, fill=self.MUTED, tags=tag)
                b.fades = [(ids[0], "fill", self.BORDER), (ids[1], "fill", self.BORDER), (t, "fill", self.MUTED)]
                return b
            fh = self.f_small.metrics("linespace")
            t = cv.create_text(self.CW / 2, y + px(2), text=text, font=self.f_small, fill=self.MUTED, anchor="n",
                               width=self.CW - 4 * self._side(), justify="center", tags=tag)
            bb = cv.bbox(t) or (0, y, 0, y + fh)
            b = _Block("note", tag, (bb[3] - bb[1]) + px(4), m)
            b.fades = [(t, "fill", self.MUTED)]
            return b

        you = role == "user"
        side, padx, pady = self._side(), px(14), px(9)
        maxw = int(min(self.CW * 0.76, self.CW - 2 * side - px(40))) - 2 * padx
        runs, used, th, codes = self._layout(m.get("text", ""), maxw, md=not you)
        bw, bh = used + 2 * padx + 2, th + 2 * pady
        if you:
            x1 = self.CW - side; x0 = x1 - bw
        else:
            x0 = side; x1 = x0 + bw
        bg = self.USER_BG if you else self.BOT_BG
        b = _Block("msg", tag, 0, m)
        bub = _rrect(cv, x0, y, x1, y + bh, min(px(16), bh / 2), fill=bg, tags=(tag, tag + "bub"))
        b.fades.append((bub, "fill", bg))
        for top, bot in codes:
            r = _rrect(cv, x0 + padx - px(6), y + pady + top - px(2), x1 - padx + px(6), y + pady + bot + px(2),
                       px(6), fill=self.CODE_BG, tags=tag)
            b.fades.append((r, "fill", self.CODE_BG))
        code_dy = (self.lh - self.f_mono.metrics("linespace")) * 0.6     # inline code sits on the text's baseline
        for rx, ry, text, style in runs:
            color = self.CODE_FG if style in ("c", "m") else self.FG
            dy = code_dy if style == "c" else 0
            t = cv.create_text(x0 + padx + rx, y + pady + ry + dy, text=text, font=self._fonts(style), fill=color,
                               anchor="nw", tags=(tag, tag + "txt"))
            b.fades.append((t, "fill", color))
        # meta line: who · model · time  [mic]  [copy]
        my = y + bh + px(4)
        who = "You" if you else "Claude"
        label = m.get("label") or MODEL_LABEL.get(m.get("handler", ""), "")
        if m.get("handler") == "skill":
            sk = str(m.get("skill") or "")
            label = "Skill" + (f": {sk[:28]}" if sk else "")
        bits = [who] + ([label] if label else []) + [_clock(m.get("t", time.time()))]
        meta = "  ·  ".join(bits)
        anchor = "ne" if you else "nw"
        mx = x1 - px(4) if you else x0 + px(4)
        t = cv.create_text(mx, my, text=meta, font=self.f_meta, fill=self.MUTED, anchor=anchor, tags=tag)
        b.fades.append((t, "fill", self.MUTED))
        mw = self.f_meta.measure(meta)
        icons_x = (mx - mw - px(8)) if you else (mx + mw + px(8))
        if m.get("source") == "voice":
            ic = cv.create_text(icons_x, my, text=ICON["mic"], font=self.f_icon_s, fill=self.MUTED,
                                anchor=anchor, tags=tag)
            b.fades.append((ic, "fill", self.MUTED))
            icons_x += (-1 if you else 1) * px(16)
        ctag = tag + "copy"
        cp = cv.create_text(icons_x, my, text=ICON["copy"], font=self.f_icon_s, fill=self.MUTED, anchor=anchor,
                            tags=(tag, ctag))
        b.fades.append((cp, "fill", self.MUTED))
        b.extra = {"copy": cp, "meta": t, "meta_text": meta}
        cv.tag_bind(ctag, "<Button-1>", lambda e, blk=b: self._copy(blk))
        cv.tag_bind(ctag, "<Enter>", lambda e, i=cp: (cv.itemconfigure(i, fill=self.FG), cv.config(cursor="hand2")))
        cv.tag_bind(ctag, "<Leave>", lambda e, i=cp: (cv.itemconfigure(i, fill=self.MUTED), cv.config(cursor="")))
        cv.tag_bind(tag + "bub", "<Button-3>", lambda e, blk=b: self._copy(blk))
        cv.tag_bind(tag + "txt", "<Button-3>", lambda e, blk=b: self._copy(blk))
        b.h = bh + px(4) + self.f_meta.metrics("linespace")
        return b

    def _copy(self, blk):
        try:
            self.root.clipboard_clear(); self.root.clipboard_append(blk.msg.get("text", ""))
            self.tcv.itemconfigure(blk.extra["meta"], text="Copied")
            self.root.after(1300, lambda: self.tcv.itemconfigure(blk.extra["meta"], text=blk.extra["meta_text"]))
        except Exception:
            pass

    def _draw_indicator(self, y):
        px, cv = self.px, self.tcv
        title, detail = self.indicator
        tag = self._tag()
        side, padx, pady = self._side(), px(14), px(10)
        maxw = int(self.CW * 0.76) - 2 * padx
        dots_w = px(34)
        detail = (detail or "").strip()
        if detail and self.f_small.measure(detail) > maxw - dots_w:
            while detail and self.f_small.measure(detail + "…") > maxw - dots_w:
                detail = detail[:-1]
            detail += "…"
        tw = max(self.f_small_b.measure(title), self.f_small.measure(detail) if detail else 0)
        lh1 = self.f_small_b.metrics("linespace")
        th = lh1 + (self.f_small.metrics("linespace") if detail else 0)
        bw, bh = dots_w + tw + 2 * padx, th + 2 * pady
        x0 = side
        b = _Block("indicator", tag, 0)
        bub = _rrect(cv, x0, y, x0 + bw, y + bh, min(px(16), bh / 2), fill=self.BOT_BG, tags=tag)
        cy = y + pady + lh1 / 2
        dots = [cv.create_oval(0, 0, 1, 1, fill=self.MUTED, outline="", tags=tag) for _ in range(3)]
        for k, d in enumerate(dots):
            cx = x0 + padx + px(4) + k * px(9)
            cv.coords(d, cx - px(3), cy - px(3), cx + px(3), cy + px(3))
        t1 = cv.create_text(x0 + padx + dots_w, y + pady, text=title, font=self.f_small_b, fill=self.SUB,
                            anchor="nw", tags=tag)
        b.fades = [(bub, "fill", self.BOT_BG), (t1, "fill", self.SUB)]
        if detail:
            t2 = cv.create_text(x0 + padx + dots_w, y + pady + lh1, text=detail, font=self.f_small,
                                fill=self.MUTED, anchor="nw", tags=tag)
            b.fades.append((t2, "fill", self.MUTED))
        # Stop
        sy = y + bh + px(5)
        stag = tag + "stop"
        si = cv.create_text(x0 + px(4), sy, text=ICON["stop"], font=self.f_icon_s, fill=self.MUTED, anchor="nw",
                            tags=(tag, stag))
        st = cv.create_text(x0 + px(20), sy - px(1), text="Stop", font=self.f_meta, fill=self.MUTED, anchor="nw",
                            tags=(tag, stag))
        b.fades += [(si, "fill", self.MUTED), (st, "fill", self.MUTED)]
        cv.tag_bind(stag, "<Button-1>", lambda e: self._act("stop"))
        cv.tag_bind(stag, "<Enter>", lambda e: ([cv.itemconfigure(i, fill=self.FG) for i in (si, st)],
                                                cv.config(cursor="hand2")))
        cv.tag_bind(stag, "<Leave>", lambda e: ([cv.itemconfigure(i, fill=self.MUTED) for i in (si, st)],
                                                cv.config(cursor="")))
        b.extra = {"dots": dots}
        b.h = bh + px(5) + self.f_meta.metrics("linespace")
        return b

    def _draw_empty(self):
        cv, px = self.tcv, self.px
        tag = self._tag()
        mid = self.CW / 2
        cy = max(px(120), self.view_h / 2 - px(30))
        b = _Block("empty", tag, 0)
        ids = [cv.create_text(mid, cy, text="How can I help?", font=self.f_empty, fill=self.FG, tags=tag),
               cv.create_text(mid, cy + px(34), text="Type a message, or say “Hey Claude”.", font=self.f_small,
                              fill=self.SUB, tags=tag),
               cv.create_text(mid, cy + px(56), text="Tap F20 to open this anytime  ·  hold F20 to talk",
                              font=self.f_small, fill=self.MUTED, tags=tag)]
        b.fades = [(ids[0], "fill", self.FG), (ids[1], "fill", self.SUB), (ids[2], "fill", self.MUTED)]
        b.h = 0                                        # doesn't take part in the layout
        return b

    def _draw_prevlink(self, y, path):
        cv, px = self.tcv, self.px
        tag = self._tag()
        when = ""
        try:
            when = time.strftime("%b %d, %I:%M %p", time.strptime(path.stem[:19], "%Y-%m-%d_%H-%M-%S"))
            when = re.sub(r" 0(\d)", r" \1", when)
        except Exception:
            pass
        label = "Show previous conversation" + (f"  ·  {when}" if when else "")
        iw, gap = self.f_icon_s.measure(ICON["up"]), px(8)
        x = (self.CW - (iw + gap + self.f_small.measure(label))) / 2
        b = _Block("prevlink", tag, 0)
        ic = cv.create_text(x, y + px(5), text=ICON["up"], font=self.f_icon_s, fill=self.MUTED,
                            anchor="nw", tags=tag)
        t = cv.create_text(x + iw + gap, y + px(2), text=label, font=self.f_small, fill=self.MUTED,
                           anchor="nw", tags=tag)
        cv.tag_bind(tag, "<Button-1>", lambda e, p=path: self._load_previous(p))
        cv.tag_bind(tag, "<Enter>", lambda e: ([cv.itemconfigure(i, fill=self.FG) for i in (ic, t)],
                                               cv.config(cursor="hand2")))
        cv.tag_bind(tag, "<Leave>", lambda e: ([cv.itemconfigure(i, fill=self.MUTED) for i in (ic, t)],
                                               cv.config(cursor="")))
        b.fades = [(ic, "fill", self.MUTED), (t, "fill", self.MUTED)]
        b.h = self.f_small.metrics("linespace") + px(8)
        return b

    # ============================================================ transcript: model
    def _gap(self, a, b):
        if a is None:
            return self.px(16)
        if a.kind == "msg" and b.kind == "msg" and a.msg.get("role") == b.msg.get("role"):
            return self.px(8)
        return self.px(14)

    def _prev_path(self):
        if self.chatlog is None:
            return None
        try:
            return self.chatlog.previous(before=self.prev_loaded or self.chatlog.path)
        except Exception:
            return None

    def _render_all(self, keep_anchor=False):
        old_h, old_sy = self.content_h, self.sy
        self.tcv.delete("all")
        self.blocks = []
        y = self.px(12)
        prev = self._prev_path()
        if prev is not None:
            b = self._draw_prevlink(y, prev); b.y = y
            self.blocks.append(b); y += b.h
        last = None
        for m in self.msgs:
            g = self._gap(last, _Block("msg", "", 0, m)) if m.get("role") in ("user", "assistant") else self.px(12)
            y += g if last is not None else self.px(4)
            b = self._draw_msg(m, y); b.y = y
            self.blocks.append(b); y += b.h; last = b
        if self.indicator:
            y += self.px(14)
            b = self._draw_indicator(y); b.y = y
            self.blocks.append(b); y += b.h
        if not self.msgs and not self.indicator:
            self.blocks.append(self._draw_empty())
        self.content_h = int(y + self.px(16))
        self._update_region()
        if keep_anchor:                                 # content added above: keep the view where it was
            self.sy = self.sy_target = old_sy + (self.content_h - old_h)
            self._apply_scroll()
        else:
            self._scroll_bottom(instant=True)

    def _drop_empty(self):
        for b in [b for b in self.blocks if b.kind == "empty"]:
            self.tcv.delete(b.tag)
        self.blocks = [b for b in self.blocks if b.kind != "empty"]

    def _append_msg_block(self, m, animate=True):
        """Add a message at the end (the 'working' indicator, if any, always stays last)."""
        ind = None
        if self.blocks and self.blocks[-1].kind == "indicator":
            ind = self.blocks.pop(); self.tcv.delete(ind.tag)
        self._drop_empty()
        last = self.blocks[-1] if self.blocks else None
        y = (last.y + last.h) if last else self.px(12)
        role = m.get("role")
        probe = _Block("msg" if role in ("user", "assistant") else role, "", 0, m)
        y += self._gap(last, probe) if last is not None and last.kind != "prevlink" else self.px(4)
        new = self._draw_msg(m, y); new.y = y
        self.blocks.append(new)
        y += new.h
        if animate:
            self._start_fade(new)
        if self.indicator:
            y += self.px(14)
            b = self._draw_indicator(y); b.y = y
            if ind is None and animate:
                self._start_fade(b)
            self.blocks.append(b); y += b.h
        self.content_h = int(y + self.px(16))
        self._update_region()

    def _start_fade(self, b):
        b.t0 = time.time()
        b.off = self.px(12)
        self.tcv.move(b.tag, 0, b.off)
        for item, opt, target in b.fades:
            self.tcv.itemconfigure(item, **{opt: self.BG})

    def _step_fades(self, now):
        busy = False
        for b in self.blocks:
            if b.t0 is None:
                continue
            t = min(1.0, (now - b.t0) / 0.24)
            e = _ease_out(t)
            off = (1 - e) * self.px(12)
            self.tcv.move(b.tag, 0, off - b.off); b.off = off
            for item, opt, target in b.fades:
                self.tcv.itemconfigure(item, **{opt: _mix(self.BG, target, e)})
            if t >= 1:
                b.t0, b.off = None, 0.0
            else:
                busy = True
        return busy

    def _add_msg(self, m, mine=False):
        if m.get("role") == "assistant" or m.get("role") == "note":
            self.indicator = None
        was_bottom = self._at_bottom()
        self.msgs.append(m)
        self._append_msg_block(m)
        if mine or was_bottom:
            self._scroll_bottom()
        if self.mode == "pill" and self.expanded:
            self._pill_refresh()

    def _set_indicator(self, title, detail):
        new = (title, detail) if title else None
        if new == self.indicator:
            return
        had = self.blocks and self.blocks[-1].kind == "indicator"
        was_bottom = self._at_bottom()
        if had:
            ind = self.blocks.pop(); self.tcv.delete(ind.tag)
        self.indicator = new
        real = [b for b in self.blocks if b.kind != "empty"]
        y = (real[-1].y + real[-1].h) if real else self.px(12)
        if new:
            for b in [b for b in self.blocks if b.kind == "empty"]:
                self.tcv.delete(b.tag)
            self.blocks = [b for b in self.blocks if b.kind != "empty"]
            y += self.px(14)
            b = self._draw_indicator(y); b.y = y
            if not had:
                self._start_fade(b)
            self.blocks.append(b); y += b.h
        elif not self.msgs:
            self.blocks.append(self._draw_empty())
        self.content_h = int(y + self.px(16))
        self._update_region()
        if was_bottom:
            self._scroll_bottom(instant=had)

    def _load_previous(self, path):
        if self.chatlog is None:
            return
        try:
            older = [m for m in self.chatlog.read(path) if m.get("role") in ("user", "assistant", "note")]
        except Exception as e:
            self.log(f"HUD: couldn't read {path}: {e!r}")
            return
        try:
            when = time.strftime("%b %d, %I:%M %p", time.strptime(path.stem[:19], "%Y-%m-%d_%H-%M-%S"))
            when = re.sub(r" 0(\d)", r" \1", when)
        except Exception:
            when = "earlier"
        head = [{"role": "divider", "text": f"Conversation from {when}"}]
        tail = [{"role": "divider", "text": "Later conversation" if self.prev_loaded else "This conversation"}]
        if not older:
            older = [{"role": "note", "text": "(nothing was said in it)"}]
        self.msgs = head + older + tail + self.msgs
        self.prev_loaded = path
        self._render_all(keep_anchor=True)

    # ============================================================ transcript: scrolling
    def _tcv_configure(self, e):
        bottom = self._at_bottom()
        self.view_h = max(1, e.height)
        if any(b.kind == "empty" for b in self.blocks):
            self._render_all()
            return
        self._update_region()
        if bottom:
            self._scroll_bottom(instant=True)

    def _max_scroll(self):
        return max(0, self.content_h - self.view_h)

    def _at_bottom(self):
        return self.sy_target >= self._max_scroll() - self.px(6)

    def _update_region(self):
        self.tcv.configure(scrollregion=(0, 0, self.CW, max(self.content_h, self.view_h)))
        self._apply_scroll()

    def _apply_scroll(self):
        self.sy = max(0.0, min(self.sy, self._max_scroll()))
        self.sy_target = max(0.0, min(self.sy_target, self._max_scroll()))
        self.tcv.yview_moveto(self.sy / max(self.content_h, self.view_h))
        self._draw_scrollbar()

    def _scroll_by(self, dy):
        self.sy_target = max(0.0, min(self.sy_target + dy, self._max_scroll()))
        self.sb_seen = time.time()

    def _scroll_bottom(self, instant=False):
        self.sy_target = self._max_scroll()
        if instant:
            self.sy = self.sy_target
            self._apply_scroll()

    def _step_scroll(self):
        d = self.sy_target - self.sy
        if abs(d) < 0.6:
            if d:
                self.sy = self.sy_target; self._apply_scroll()
            return False
        self.sy += d * 0.26 if abs(d) > 2 else d
        self._apply_scroll()
        return True

    def _wheel(self, e):
        if self.mode != "chat":
            return None
        try:
            w = self.root.winfo_containing(*self.root.winfo_pointerxy())
        except Exception:
            w = None
        if w is None or not str(w).startswith(str(self.body)):
            return None                               # the text box scrolls itself
        self._scroll_by(-e.delta / 120 * self.px(72))
        return "break"

    def _draw_scrollbar(self):
        vh, ch = self.view_h, self.content_h
        track = max(1, self.sb.winfo_height() or vh - self.px(12))
        if ch <= vh + 1:
            self.sb.itemconfigure(self.sb_thumb, fill=self.BG)
            return
        th = max(self.px(30), track * vh / ch)
        top = (track - th) * (self.sy / max(1, ch - vh))
        self.sb.coords(self.sb_thumb, _rrect_pts(0, top, self.px(6), top + th, self.px(3)))
        recent = time.time() - self.sb_seen < 1.2 or self.sb_drag is not None
        self.sb.itemconfigure(self.sb_thumb, fill="#4a4a55" if recent else "#2e2e35")

    def _sb_press(self, e):
        vh, ch = self.view_h, self.content_h
        if ch <= vh:
            return
        track = max(1, self.sb.winfo_height())
        th = max(self.px(30), track * vh / ch)
        top = (track - th) * (self.sy / max(1, ch - vh))
        if top <= e.y <= top + th:
            self.sb_drag = e.y - top
        else:                                          # click on the track: page up / down
            self._scroll_by((vh * 0.9) * (1 if e.y > top else -1))
            self.sb_drag = None

    def _sb_drag(self, e):
        if self.sb_drag is None:
            return
        vh, ch = self.view_h, self.content_h
        track = max(1, self.sb.winfo_height())
        th = max(self.px(30), track * vh / ch)
        frac = (e.y - self.sb_drag) / max(1, track - th)
        self.sy = self.sy_target = max(0.0, min(1.0, frac)) * self._max_scroll()
        self.sb_seen = time.time()
        self._apply_scroll()

    def _update_jump(self):
        show = self._max_scroll() - self.sy_target > self.px(160)
        if show and not self.jump_shown:
            self.jump.place(relx=0.5, rely=1.0, y=-self.px(12), anchor="s"); self.jump.lift()
        elif not show and self.jump_shown:
            self.jump.place_forget()
        self.jump_shown = show

    # ============================================================ menu / toast / misc
    def _toggle_menu(self):
        if self.menu_open:
            self._close_menu()
        else:
            self.menu_open = True
            self.menu.place(x=self.CW - self.px(12), y=self.px(46), anchor="ne")
            self.menu.lift()

    def _close_menu(self):
        if self.menu_open:
            self.menu_open = False
            self.menu.place_forget()
            self._confirm_reset()

    def _menu_confirm(self, action):
        """Restart / Shut down: the first click only asks, a second one within 4 s does it."""
        label, text = self.confirms[action]
        if self.confirm_job and self.confirm_job[0] == action:
            self._close_menu()
            self._act(action)
            return
        self._confirm_reset()
        label.config(text="Click again to " + ("restart" if action == "restart" else "shut down"),
                     fg=self.COLORS.get("error", self.FG))
        self.confirm_job = (action, self.root.after(4000, self._confirm_reset))

    def _confirm_reset(self):
        if self.confirm_job:
            action, job = self.confirm_job
            self.confirm_job = None
            self.root.after_cancel(job)
            label, text = self.confirms[action]
            label.config(text=text, fg=self.FG)

    def _open_logs(self):
        self._close_menu()
        try:
            if self.chatlog is not None:
                os.startfile(str(self.chatlog.dir))
        except Exception as e:
            self.log(f"HUD: couldn't open the logs folder: {e!r}")

    def _toast(self, text, seconds=2.4):
        self.toast_lbl.config(text=text)
        self.toast_lbl.place(relx=0.5, y=self.px(10), anchor="n"); self.toast_lbl.lift()
        self.toast_until = time.time() + seconds

    def _act(self, action):
        try:
            self.on_action(action)
        except Exception as e:
            self.log(f"HUD action {action!r} failed: {e!r}")

    def _header_status(self):
        st = self.status
        if st and st[0] == "listen":                    # (also while it finishes talking: early listening)
            text, state = "Listening", "listen"
        elif self.speaking_now:
            text, state = "Speaking", "done"
        elif st and st[0] in ("think", "act"):
            text, state = st[1], st[0]
        elif self.mic_reason == "on battery":
            text, state = "Ready  ·  wake word off on battery (hold F20 to talk)", "idle"
        elif self.mic_reason:
            text, state = f"Ready  ·  mic off ({self.mic_reason})", "idle"
        else:
            text, state = "Ready", "idle"
        self.hstatus.config(text=text)
        self.hdot.itemconfigure(self.hdot_id, fill=self.COLORS.get(state, self.ACCENT))
        if self.speaking_now:
            if not self.b_hush.winfo_ismapped():
                self.b_hush.pack(side="right", before=self.b_gear)
        elif self.b_hush.winfo_ismapped():
            self.b_hush.pack_forget()
        self.hdot_state = state

    # ============================================================ geometry + animation
    def _apply_geo(self, g, alpha=None):
        x, y, w, h = (int(round(v)) for v in g)
        self.geo = (x, y, w, h)
        self.win.geometry(f"{max(1, w)}x{max(1, h)}+{x}+{y}")
        if alpha is not None and abs(alpha - self.alpha) > 0.003:
            self.alpha = alpha
            self.win.attributes("-alpha", max(0.0, min(1.0, alpha)))
        self._layout_content()

    def _layout_content(self):
        x, y, w, h = self.geo
        if self.mode == "chat":
            self.chat_fr.place(x=(w - self.CW) // 2, y=0, width=self.CW, height=self.CH)
        else:
            pw, ph, eh = getattr(self, "pill_dims", (w, h, 0))
            self.pill_fr.place(x=(w - pw) // 2, y=0, width=pw, height=ph)
            if self.expanded:
                self.prev_fr.place(x=(w - pw) // 2, y=ph, width=pw, height=eh)

    def _animate(self, to, alpha, dur, ease=_ease_out, done=None):
        self.anim = {"a": self.geo, "aa": self.alpha, "b": to, "ba": alpha, "t0": time.time(), "dur": dur,
                     "ease": ease, "done": done}

    def _step_anim(self, now):
        a = self.anim
        if not a:
            return False
        t = min(1.0, (now - a["t0"]) / a["dur"])
        e = a["ease"](t)
        g = tuple(p + (q - p) * e for p, q in zip(a["a"], a["b"]))
        self._apply_geo(g, a["aa"] + (a["ba"] - a["aa"]) * e)
        if t >= 1.0:
            self.anim = None
            if a["done"]:
                a["done"]()
        return True

    def _taskbar(self, on):
        """The open chat is a normal app window: a taskbar button (grouped under the pinned Hey Claude icon) and
        an Alt+Tab entry. The pill and the hidden HUD are tool windows with neither. Windows only picks up the
        change while the window is hidden, so a visible window is hidden first (_show_window shows it again)."""
        ex = _u32.GetWindowLongW(self.hwnd, -20)
        new = ((ex & ~0x80) | 0x40000) if on else ((ex | 0x80) & ~0x40000)   # TOOLWINDOW / APPWINDOW
        if new != ex:
            if self.visible:
                _u32.ShowWindow(self.hwnd, 0)
                self.visible = False
            _u32.SetWindowLongW(self.hwnd, -20, new)

    def _show_window(self):
        if not self.visible:
            _u32.ShowWindow(self.hwnd, 4)                                  # SW_SHOWNOACTIVATE
            self.visible = True
        _u32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)

    def _hide_window(self):
        _u32.ShowWindow(self.hwnd, 0)
        self.visible = False
        self._taskbar(False)
        self.mode, self.peek, self.expanded = "hidden", False, False
        self.hide_at, self.lingering, self.notice = None, False, None
        self.pill_pos = self.chat_pos = None           # next time: back in the middle
        self.pill_fr.place_forget(); self.prev_fr.place_forget(); self.chat_fr.place_forget()
        self._apply_geo((-20000, -20000, 10, 10), 0.0)

    # ============================================================ pill
    def _pill_config(self, state, title, detail):
        self.dot_color = self.COLORS.get(state, self.SUB)
        self._dot_draw()
        self.title.config(text=title)
        detail = (detail or "").strip()
        self.detail.config(text=detail)               # never shortened: it must match what's spoken
        self.detail.grid_configure(columnspan=1 if state == "listen" else 2)   # this shows it, so before hiding it
        self.detail.grid() if detail else self.detail.grid_remove()
        self.btns.grid() if state == "listen" else self.btns.grid_remove()
        self.title.config(font=self.f_ring if state == "ring" else self.f_title_n)
        self.ring_row.grid() if state == "ring" else self.ring_row.grid_remove()
        self.mute_row.grid() if state == "mute" else self.mute_row.grid_remove()
        self._chips_hide()                             # the dropped idle pill adds them back (_chips_update)
        self.notice = None                             # notice_card sets it again
        self.copied_until = 0.0
        self._nb_draw(False)
        self.notice_btns.grid() if state == "notice" else self.notice_btns.grid_remove()
        self.pill_state = state

    def _pill_target(self):
        self.pill_fr.update_idletasks()
        pw, ph = self.pill_fr.winfo_reqwidth(), self.pill_fr.winfo_reqheight()
        eh = 0
        if self.expanded:
            pw = max(pw, self.px(300))
            self._fill_preview(pw)
            self.prev_fr.update_idletasks()
            eh = self.prev_fr.winfo_reqheight()
        self.pill_dims = (pw, ph, eh)
        mon, work = _primary()
        x, y = work.left + (work.right - work.left - pw) // 2, work.top + self.px(10)
        if self.pill_pos is not None:                  # you dragged it: stay there until it hides
            x, y = self.pill_pos
            mon = _work_area_at(x + pw // 2, y)
        return (x, y, pw, ph + eh), (x, mon.top - ph - eh - 8, pw, ph + eh)

    def _pill_show(self):
        """Show / update the pill (slides down from the top edge when it wasn't visible)."""
        if self.mode == "chat":
            return
        on, off = self._pill_target()
        if self.mode == "hidden" or not self.visible:
            self.mode = "pill"
            self.chat_fr.place_forget()
            self._apply_geo(off, 0.0)
            self._show_window()
            self._animate(on, self.ALPHA, 0.22)
        else:
            self.mode = "pill"
            if not self.expanded:
                self.prev_fr.place_forget()
            self._show_window()
            self._animate(on, self.ALPHA, 0.16)

    def _pill_refresh(self):
        if self.mode == "pill":
            self._pill_show()

    def _pill_hide(self, force=False):
        """Slide up and out. If the mouse is on it, become the idle pill instead (it slides away
        when the mouse leaves), so it never disappears from under the cursor (unless force)."""
        if self.mode != "pill":
            return
        self.hide_at, self.lingering = None, False
        if not force and self._cursor_in(self.geo, self.px(4)):
            self.peek = True; self.peek_t0 = 0.0
            self._pill_config("idle", "Hey Claude", self._peek_sub())
            self._pill_show()
            return
        on, off = self._pill_target()
        cur = self.geo
        self._animate((cur[0], off[1], cur[2], cur[3]), 0.0, 0.18, _ease_in, done=self._hide_window)

    def _pill_handoff(self):
        """The chat is opening (or is already showing): the pill dissolves where it is, drifting a few pixels down
        with the chat that slides in under it. No sliding up against the chat's motion, no turning into the idle
        pill under the cursor first (that swapped its text mid-open and left it on top of the chat)."""
        if self.mode != "pill" or not self.visible:
            return
        self.peek = self.expanded = False
        self.hide_at, self.lingering = None, False
        self.hover_t0 = self.leave_t0 = self.out_t0 = None
        x, y, w, h = self.geo
        self._animate((x, y + self.px(6), w, h), 0.0, HANDOFF_S, _ease_out, done=self._hide_window)

    def _peek_sub(self) -> str:
        """The idle pill's second line: how to open the chat, or that it's offline (and what's waiting)."""
        if not self.net_ok:
            n = self.net_queued
            return "Offline  ·  " + (f"{n} request{'s' if n != 1 else ''} waiting for the internet" if n
                                     else "requests wait until it's back")
        if self.web_ok and self.web.visible:            # open behind other windows: clicking brings it forward
            return "Click to bring the chat forward  ·  F20"
        return "Click to open the chat  ·  F20"

    def _peek_show(self):
        self.peek, self.peek_t0 = True, time.time()
        self._pill_config("idle", "Hey Claude", self._peek_sub())
        self._chips_update(time.time())
        self._pill_show()

    def _pill_click(self, e=None):
        if self.peek and time.time() - self.peek_t0 < PEEK_CLICK_GUARD_S:
            return "break"
        if self.ring_shown and self.clock is not None:
            ring = self.clock.ringing()
            self.open_clock(ring[0][0] + "s" if ring else "timers")
            return "break"
        if self.mode == "pill" and getattr(self, "pill_state", "") == "mute":
            self._mute_btn("unmute")                   # clicking the muted-audio card = Unmute
            return "break"
        self.open_chat()
        return "break"

    # ============================================================ muted-audio card (mute_watch.py)
    def _mute_btn(self, which):
        """Unmute / Dismiss on the card. The listener does the work (on_mute, its own thread: COM)."""
        threading.Thread(target=lambda: self._safe_mute(which), daemon=True).start()
        if self.mode != "pill" or getattr(self, "pill_state", "") != "mute":
            return
        if which == "unmute":
            self._pill_config("done", "Unmuted", "")
            self._pill_show()
            self.hide_at = time.time() + 1.5
        else:
            self._pill_hide(force=True)

    def _safe_mute(self, which):
        try:
            self.on_mute(which)
        except Exception as e:
            self.log(f"Mute card {which} failed: {e!r}")

    def _mute_card(self, on, title, detail):
        web = self.web if self.web_ok else None
        if not on:
            self.mute_toasted = False
            if self.mode == "pill" and getattr(self, "pill_state", "") == "mute":
                self._pill_hide()
            return
        if self.clock is not None and self.clock.ringing():
            return                                     # the ring card wins
        if self.mode == "pill" and getattr(self, "pill_state", "") in self.STATUS_PULSING:
            return                                     # listening / working: don't take that over
        if self.mode == "chat" or (web is not None and self._chat_in_view(fresh=True)):
            if not self.mute_toasted:                  # the chat is showing: a toast in it (no pill on top)
                self.mute_toasted = True
                text = f"{title}. {detail.replace(' Unmute?', '')} Say “unmute” to hear it."
                if web is not None and web.visible:
                    web.send({"t": "toast", "text": text, "seconds": 8})
                else:
                    self._toast(text, 8)
            return
        self.peek = self.expanded = False
        self.lingering, self.hide_at = False, None     # stays until it's answered or mute_watch takes it away
        self.prev_fr.place_forget()
        self._pill_config("mute", title, detail)
        self._pill_show()

    # ============================================================ timers and alarms (clock_engine.py)
    def open_clock(self, tab="timers"):
        """Open the timers / alarms / stopwatch panel in the chat window (Tk thread)."""
        tab = tab if tab in ("timers", "alarms", "stopwatch") else "timers"
        if self.web_ok:
            if self.mode == "pill" and not self.ring_shown:
                self._pill_handoff()
            self.web.show()
            self.web.send({"t": "clock", "tab": tab})
            return
        try:                                           # no chat window: say what's set instead
            import clock
            text = clock.describe()
        except Exception as e:
            text = f"The timers panel needs the chat window ({e!r})."
        self._handle(("toast", text, 6.0))

    def _ring_btn(self, which):
        if self.clock is None:
            return
        try:
            self.clock.dismiss() if which == "dismiss" else self.clock.more()
        except Exception as e:
            self.log(f"Clock button failed: {e!r}")
        self.clock_t = 0.0
        self._clock_logic(time.time())

    def _clock_logic(self, now):
        """The ring card while something rings (unless the listener is listening / working), and the running
        timer chips on the dropped idle pill."""
        if self.clock is None or now - self.clock_t < 0.1:
            return
        self.clock_t = now
        card = self.clock.ring_card()
        st = self.status
        busy = bool(st and st[0] in self.STATUS_PULSING)
        if card and self.mode == "chat":               # the classic chat is open: a note in it instead
            if not self.ring_toasted:
                self.ring_toasted = True
                self._toast(f"{card[0]}  ·  {card[1]}. Say “stop” or “snooze”.", 8)
            return
        self.ring_toasted = bool(card) and self.ring_toasted
        if card and not busy:
            if not self.ring_shown or card != self.ring_sig:
                self.ring_shown, self.ring_sig = True, card
                self.peek = self.expanded = False
                self.hide_at, self.lingering = None, False
                self.prev_fr.place_forget()
                self._pill_config("ring", card[0], card[1])
                self._btn_text(self.ring_more, card[2] or "")
                if card[2]:
                    self.ring_more.pack(side="left", padx=(self.px(8), 0))
                else:
                    self.ring_more.pack_forget()
                self._pill_show()
            return
        if self.ring_shown:
            self.ring_shown, self.ring_sig = False, None
            if busy:
                self._pill_config(st[0], st[1], st[2])
                self._pill_show()
            elif self.mode == "pill":
                self._pill_hide()
            return
        if self.mode == "pill" and self.peek:
            self._chips_update(now)

    def _chips_update(self, now):
        try:
            import clock                               # settings.json "pill_timer_chips" (re-read when it changes)
            on = clock.cfg("pill_timer_chips", True)
        except Exception:
            on = True
        chips = self.clock.chips(now) if (self.clock is not None and on) else []
        if len(chips) > 4:
            chips = chips[:3] + [("timers", f"+{len(chips) - 3} more")]
        sig = tuple(tab for tab, _ in chips)
        if sig != self.chip_sig:
            self.chip_sig = sig
            for lbl in self.chip_lbls:
                lbl.destroy()
            self.chip_lbls = []
            for tab, text in chips:
                lbl = self._round_btn(self.chip_row, text, lambda t=tab: self._chip_click(t), self.f_small,
                                      "#2a2a30", "#3f3f46", self.FG, self.px(9), self.px(3))
                lbl.pack(side="left", padx=(0, self.px(6)))
                self.chip_lbls.append(lbl)
            self.chip_row.grid() if chips else self.chip_row.grid_remove()
            if self.mode == "pill" and self.visible:
                self._pill_show()                      # new size
        else:
            for lbl, (tab, text) in zip(self.chip_lbls, chips):
                if lbl.cget("text") != text:
                    self._btn_text(lbl, text)

    def _chips_hide(self):
        if self.chip_sig:
            for lbl in self.chip_lbls:
                lbl.destroy()
            self.chip_lbls, self.chip_sig = [], None
        self.chip_row.grid_remove()

    def _chip_click(self, tab):
        if self.peek and time.time() - self.peek_t0 < PEEK_CLICK_GUARD_S:
            return
        self.open_clock(tab)

    # ---- dragging (chat header, pill): stays where you put it until the chat closes / the pill hides
    def _drag_start(self, kind):
        if self.anim is not None or (kind == "chat") != (self.mode == "chat"):
            self.drag = {"kind": kind, "skip": True}
            return
        cx, cy = _cursor()
        self.drag = {"kind": kind, "cx": cx, "cy": cy, "x": self.geo[0], "y": self.geo[1], "moved": False}

    def _drag_move(self):
        d = self.drag
        if not d or d.get("skip"):
            return
        cx, cy = _cursor()
        dx, dy = cx - d["cx"], cy - d["cy"]
        if not d["moved"] and abs(dx) + abs(dy) < self.px(4):
            return                                     # a click, not a drag (yet)
        d["moved"] = True
        w, h = self.geo[2], self.geo[3]
        work = _work_area_at(cx, cy)
        x = max(work.left - w + self.px(80), min(d["x"] + dx, work.right - self.px(80)))   # keep it reachable
        y = max(work.top, min(d["y"] + dy, work.bottom - self.px(40)))
        self._apply_geo((x, y, w, h))
        if d["kind"] == "chat":
            self.chat_pos = (x, y)
        else:
            self.pill_pos = (x, y)

    def _drag_end(self):
        d, self.drag = self.drag, None
        if d and d["kind"] == "pill" and not d.get("skip") and not d.get("moved"):
            self._pill_click()                         # it was a click: open the chat
        elif d and d["kind"] == "pill" and d.get("skip") and self.mode == "pill":
            self._pill_click()

    def _cursor_in(self, g, margin=0):
        x, y = _cursor()
        return g[0] - margin <= x < g[0] + g[2] + margin and g[1] - margin <= y < g[1] + g[3] + margin

    # ============================================================ chat open / close
    def open_chat(self):
        if self.web_ok and self.mode != "chat":
            if self.mode == "pill":
                self._pill_handoff()
            self.web.show()
            return
        if self.mode == "chat":
            self._focus_chat()
            return
        size = self._chat_size()
        if size != (self.CW, self.CH):                  # different screen since last time
            self.CW, self.CH = size
            self._render_all()
        mon, work = _primary()
        tx = work.left + (work.right - work.left - self.CW) // 2
        target = (tx, work.top + self.px(10), self.CW, self.CH)
        if self.mode == "pill" and self.visible and self.pill_pos is not None:
            # the pill was dragged somewhere: open the chat right there (until it's closed)
            g = self.geo
            wa = _work_area_at(g[0] + g[2] // 2, g[1])
            x = max(wa.left, min(g[0] + g[2] // 2 - self.CW // 2, wa.right - self.CW))
            y = max(wa.top, min(g[1], wa.bottom - self.CH))
            target = (x, y, self.CW, self.CH)
            self.chat_pos = (x, y)
        if self.mode == "pill" and self.visible:
            start = self.geo
        else:
            pw, ph = self.px(360), self.px(56)
            start = (work.left + (work.right - work.left - pw) // 2, mon.top - ph, pw, ph)
            self._apply_geo(start, 0.0)
        self.peek = self.expanded = False
        self.hide_at, self.lingering = None, False
        self.pill_fr.place_forget(); self.prev_fr.place_forget()
        self.mode, self.chat_open = "chat", True
        self._layout_content()
        self._header_status()
        st = self.status
        self._chat_status(*(st if st else ("done", "", "", None)))
        self._taskbar(True)
        self._show_window()
        self._scroll_bottom(instant=True)
        self._animate(target, 1.0, 0.26, done=lambda: (self._scroll_bottom(instant=True), self._comp_layout()))
        self._focus_chat()

    def close_chat(self):
        if self.mode != "chat":
            if self.web_ok:
                self.web.hide()
            return
        self._close_menu()
        self.chat_open = False
        self.drag = None
        self.chat_pos = self.pill_pos = None           # closed: back to the middle next time
        self._release_focus()
        mon, work = _primary()
        pw, ph = self.px(360), self.px(56)
        x = work.left + (work.right - work.left - pw) // 2

        def done():
            self._hide_window()
            st = self.status
            if st and st[0] in self.PULSING:            # still listening / working: back to the pill
                self.peek = False
                self._pill_config(st[0], st[1], st[2])
                self._pill_show()

        self._animate((x, mon.top - ph - 8, pw, ph), 0.0, 0.22, _ease_in, done=done)

    def _focus_chat(self):
        fg = _u32.GetForegroundWindow()
        if fg and fg != self.hwnd:
            self.prev_fg = fg
        ex = _u32.GetWindowLongW(self.hwnd, -20)
        _u32.SetWindowLongW(self.hwnd, -20, ex & ~0x08000000)
        tid = _k32.GetCurrentThreadId()
        ftid = _u32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = bool(ftid and ftid != tid and _u32.AttachThreadInput(tid, ftid, True))
        try:
            _u32.BringWindowToTop(self.hwnd)
            _u32.SetForegroundWindow(self.hwnd)
        finally:
            if attached:
                _u32.AttachThreadInput(tid, ftid, False)
        try:
            self.win.focus_force()
            if not self.listening:
                self.inp.focus_set()
        except Exception:
            pass

    def _release_focus(self):
        ex = _u32.GetWindowLongW(self.hwnd, -20)
        _u32.SetWindowLongW(self.hwnd, -20, ex | 0x08000000)
        if _u32.GetForegroundWindow() == self.hwnd and self.prev_fg and _u32.IsWindow(self.prev_fg):
            _u32.SetForegroundWindow(self.prev_fg)

    def _chat_status(self, state, title, detail, kind):
        """What the listener's pill states mean inside the chat window."""
        if state == "listen":
            if kind in ("open", "answer"):
                self._set_listening(False); self._set_chip(kind)
            else:
                self._set_chip(None); self._set_listening(True, detail)
            if self.indicator:
                self._set_indicator(None, None)
        elif state in ("think", "act"):
            self._set_listening(False); self._set_chip(None)
            d = "" if (detail or "").startswith("“") else detail
            self._set_indicator(title, d)
        else:
            self._set_listening(False); self._set_chip(None)
            if self.indicator:
                self._set_indicator(None, None)
        self._header_status()

    # ============================================================ queue handling
    def _handle(self, msg):
        kind = msg[0]
        web = self.web if self.web_ok else None
        if kind == "show":
            state, title, detail, hide_after, k = msg[1:]
            self.status = (state, title, detail, k)
            if web:
                web.send({"t": "status", "state": state, "title": title, "detail": detail, "kind": k})
            # You can see the chat (active or not): it shows this status itself, so no pill on top of it.
            in_view = web is not None and self.mode != "chat" and self._chat_in_view(fresh=True)
            if self.clock is not None and self.clock.ringing() and self.mode != "chat":
                if state in self.STATUS_PULSING and not in_view:   # listening / working: the pill, then the card
                    self.ring_shown, self.ring_sig = False, None
                    self.peek = False
                    self._pill_config(state, title, detail)
                    self._pill_show()
                return                                 # anything else: the ring card stays
            if in_view:
                self._pill_handoff()
                return
            if self.mode == "chat":
                self._chat_status(state, title, detail, k)
                return
            self.peek = False
            self.lingering = False
            self._pill_config(state, title, detail)
            self._pill_show()
            self.hide_at = time.time() + hide_after if hide_after else None
        elif kind == "hide":
            self.status = None
            if web:
                web.send({"t": "status", "state": "done", "title": "", "detail": "", "kind": None})
            if self.mode == "chat":
                self._chat_status("done", "", "", None)
            elif self.clock is not None and self.clock.ringing():
                self.clock_t = 0.0                     # still ringing: back to the ring card, not away
            elif self.mode == "pill" and not self.peek:
                self._pill_hide()
        elif kind == "notice_card":
            title, detail, secs = msg[1:]
            self._handle(("show", "notice", title, detail, None, None))
            self.status = None
            if self.mode == "pill" and self.pill_state == "notice" and self.title.cget("text") == title:
                self.expanded = False
                now, tick = time.time(), _last_input()
                idle = ((ctypes.windll.kernel32.GetTickCount() - tick) & 0xFFFFFFFF) / 1000
                self.notice, self.btn_was_down = NoticeTimer(secs, now, tick, idle), _down(0x01) or _down(0x02)
        elif kind == "hide_after":
            if self.mode == "pill" and not self.peek:
                self.hide_at = time.time() + msg[1]
        elif kind == "linger":
            if self.mode == "pill" and not self.peek:
                self.hide_at = time.time() + msg[1] if msg[1] else None
                self.lingering, self.linger_start = True, time.time()
                self._activity_baseline()
            if self.status and self.status[0] not in self.PULSING:
                self.status = None
        elif kind == "add":
            if web:
                web.send({"t": "add", "msg": msg[1]})
            self._add_msg(msg[1])
        elif kind == "add_local":
            self._add_msg(msg[1])
        elif kind == "reset":
            if web:
                cur = getattr(self.chatlog, "path", None)
                web.send({"t": "reset", "manual": bool(msg[1]), "current": cur.name if cur else None})
            self._reset(msg[1])
        elif kind in ("event", "usage", "theme", "pick", "labels"):
            if web:
                key = {"event": "ev", "usage": "usage", "theme": "theme", "pick": "pick", "labels": "labels"}[kind]
                web.send({"t": kind, key: msg[1]})
        elif kind == "net":
            if web:
                web.send({"t": "net", "ok": msg[1], "queued": msg[2]})
            self.net_ok, self.net_queued = msg[1], msg[2]
            if self.peek and self.mode != "chat":
                self.detail.config(text=self._peek_sub())
        elif kind == "load":
            if web:
                web.send({"t": "load", "msgs": msg[1], "current": msg[2]})
            self.prev_loaded = None
            self.msgs = list(msg[1])
            self._render_all()
        elif kind == "web_visible":
            if self.mode != "chat":
                self.chat_open = bool(msg[1])
        elif kind == "speaking":
            if web:
                web.send({"t": "speaking", "on": msg[1]})
            self.speaking_now = msg[1]
            if self.mode == "chat":
                self._header_status()
        elif kind == "mic":
            if web:
                web.send({"t": "mic", "reason": msg[1]})
            self.mic_reason = msg[1]
            if self.mode == "chat":
                self._header_status(); self._comp_layout()
        elif kind == "toast":
            if web and web.visible:
                web.send({"t": "toast", "text": msg[1], "seconds": msg[2]})
                return
            if self.mode == "chat":
                self._toast(msg[1], msg[2])
            elif self.ring_shown:
                self.log(f"(toast while ringing) {msg[1]}")
            else:
                self._pill_config("idle", "Hey Claude", msg[1])
                self._pill_show()
                self.hide_at = time.time() + msg[2]
        elif kind == "affinity":
            try:
                _u32.SetWindowDisplayAffinity(self.hwnd, msg[1])
            finally:
                if msg[2] is not None:
                    msg[2].set()
        elif kind == "f20":
            self._f20(msg[1])
        elif kind == "open_chat":
            self.open_chat()
        elif kind == "open_clock":
            self.open_clock(msg[1])
        elif kind == "notices":
            if self.web_ok:
                if msg[1]:
                    if self.mode == "pill" and not self.ring_shown:
                        self._pill_handoff()
                    self.web.show()
                self.web.send({"t": "notices", "open": bool(msg[1])})
            elif msg[1]:
                self._handle(("toast", "The notifications panel needs the chat window.", 6.0))
        elif kind == "mute_card":
            self._mute_card(msg[1], msg[2], msg[3])
        elif kind == "quit":
            if self.web is not None:
                self.web.quit()
            self.root.quit()
            return "quit"

    def _reset(self, manual):
        self.prev_loaded = None
        if manual or self.mode != "chat":
            self.msgs = []
            self._render_all()
            if manual:
                self._toast("New conversation started. The old one is saved.")
        else:                                          # 15 quiet minutes while you're reading: keep it visible
            self._add_msg({"role": "divider", "text": f"New conversation  ·  {_clock(time.time())}"})

    def _f20(self, how):
        if how == "hold":
            self._act("mic")
            return
        if self.web_ok and self.mode != "chat":
            if self.mode == "pill":
                self._pill_hide()
            self.web.toggle()
            return
        if self.mode != "chat":
            self.open_chat()
        elif _u32.GetForegroundWindow() == self.hwnd:
            self.close_chat()
        else:
            self._focus_chat()

    # ============================================================ the Tk loop
    def _activity_baseline(self):
        self.base_fg = _u32.GetForegroundWindow()
        self.base_input = _last_input()
        self.base_cursor = _cursor()

    def _user_moved_on(self) -> bool:
        if self._cursor_in(self.geo, self.px(6)):
            return False                                             # reading / about to click it
        if _down(0x01) or _down(0x02):
            return True                                              # mouse click anywhere else
        if _u32.GetForegroundWindow() != self.base_fg:
            return True                                              # switched windows
        cur, tick = _cursor(), _last_input()
        if cur != self.base_cursor:                                  # mouse moved: not "moving on" by itself
            self.base_cursor, self.base_input = cur, tick
            return False
        return tick != self.base_input                               # input without mouse movement = typing

    def _tick(self):
        now = time.time()
        busy = False
        try:
            while True:
                try:
                    msg = self.q.get_nowait()
                except queue.Empty:
                    break
                if self._handle(msg) == "quit":
                    return
            busy |= self._step_anim(now)
            dragging = self.drag is not None and not self.drag.get("skip")
            if dragging:
                busy = True                            # smooth while you drag; no hover / hide logic meanwhile
            elif self.anim is None:
                if self.mode == "hidden":
                    self._edge_logic(now)
                elif self.mode == "pill":
                    self._pill_logic(now)
            if not dragging:
                self._clock_logic(now)
            if self.mode == "chat":
                busy |= self._chat_logic(now)
            # Esc = ✕ while the pill is listening (the pill never has focus, so watch the key directly)
            esc = _down(0x1B)
            if esc and not self.esc_was_down and self.mode == "pill" and getattr(self, "pill_state", "") == "listen":
                self._act("cancel")
            self.esc_was_down = esc
            if self.f20_poll:
                self._poll_f20(now)
            if self.mode == "pill" and getattr(self, "pill_state", "") in self.PULSING:
                self._dot_draw(3.9 + 1.1 * math.sin(now * 8.3))
                busy = True
        except Exception as e:
            if now - self.err_t > 5:
                self.err_t = now
                self.log(f"HUD error: {e!r}")
        self.root.after(15 if busy else 33, self._tick)

    def _chat_in_view(self, fresh=False) -> bool:
        """The web chat is open and you can see it: it's the active window, or enough of it is showing (not
        minimized, not hidden behind other windows). Then the pill stays up: the chat shows everything itself.
        Cached for 0.25 s (the edge / pill checks run every frame)."""
        if not (self.web_ok and self.web.ok and self.web.hwnd):
            return False
        now = time.time()
        if fresh or now - self.civ_t >= 0.25:
            self.civ_t = now
            try:
                self.civ = self.web.focused() or _seen_fraction(self.web.hwnd) >= CHAT_SEEN_MIN
            except Exception:
                self.civ = False
        return self.civ

    def _edge_blocked(self) -> bool:
        """settings.json "pill_edge_block": when the mouse at the top edge does NOT drop the pill. chat = while you
        can see the chat window (active or not; it's up there and shows everything the pill would); fullscreen =
        while a full-screen app is in front; both; off. A chat fully covered by other windows doesn't count, so
        the pill can drop and bring it forward. A ringing alarm still shows its card."""
        try:
            import clock
            mode = clock.cfg("pill_edge_block", "chat")
        except Exception:
            mode = "chat"
        if mode in ("chat", "both") and self._chat_in_view():
            return True
        return mode in ("fullscreen", "both") and _is_fullscreen(_u32.GetForegroundWindow())

    def _edge_logic(self, now):
        mon, work = _primary()
        x, y = _cursor()
        cx = (mon.left + mon.right) / 2
        at_edge = y <= mon.top + 1 and abs(x - cx) <= self.px(EDGE_HALF_W) and mon.left <= x < mon.right
        if not at_edge:
            self.edge_armed = True
        elif _down(0x01) or _down(0x02) or _down(0x04):
            self.edge_armed = False                    # dragging a window up (snap) or selecting: not for the pill,
            #                                            even after the button is let go, until the mouse leaves
        if at_edge and self.edge_armed:
            if self.edge_t0 is None:
                self.edge_t0 = now
            elif now - self.edge_t0 >= EDGE_DWELL_S and self._edge_blocked():
                self.edge_t0 = None
            elif now - self.edge_t0 >= EDGE_DWELL_S:
                self.edge_t0 = None
                self._peek_show()
        else:
            self.edge_t0 = None

    def _pill_logic(self, now):
        if self.ring_shown:
            return                                     # the ring card stays until Dismiss / Snooze / "stop"
        if now - self.civ_check_t >= 0.3:
            self.civ_check_t = now
            if self._chat_in_view():                   # the chat is showing (brought forward): it has all this
                self._pill_handoff()
                return
        g = self.geo
        inside = self._cursor_in(g, self.px(2))
        mon, _ = _primary()
        # the dropped pill: stay while the mouse is on it or on the way down to it, else slide away
        if self.peek:
            x, y = _cursor()
            corridor = (g[0] - self.px(14) <= x < g[0] + g[2] + self.px(14) and mon.top - 2 <= y < g[1] + g[3] + self.px(10))
            if corridor:
                self.out_t0 = None
            else:
                self.out_t0 = self.out_t0 or now
                if now - self.out_t0 >= RETRACT_S:
                    self.out_t0 = None
                    self._pill_hide()
                    return
        if self.notice is not None and not self.peek:  # a notice: its own rules (NoticeTimer)
            down = _down(0x01) or _down(0x02)
            click, self.btn_was_down = down and not self.btn_was_down, down
            if inside != self.nb_shown or (self.copied_until and now >= self.copied_until):
                if now >= self.copied_until:
                    self.copied_until = 0.0
                self._nb_draw(inside)
            if self.notice.step(now, _last_input(), self.is_away(), click, inside):
                self._pill_hide()
            return
        # hover: show the latest messages under the pill
        if inside:
            self.leave_t0 = None
            self.hover_t0 = self.hover_t0 or now
            if not self.expanded and now - self.hover_t0 >= HOVER_EXPAND_S:
                self.expanded = True
                self._pill_show()
                return
        else:
            self.hover_t0 = None
            if self.expanded and not self._cursor_in(g, self.px(8)):
                self.leave_t0 = self.leave_t0 or now
                if now - self.leave_t0 >= 0.12:
                    self.leave_t0 = None
                    self.expanded = False
                    self.prev_fr.place_forget()
                    self._pill_show()
                    return
        if self.peek:
            return
        if inside:
            return                                     # never time out from under the cursor
        if self.hide_at and now >= self.hide_at:
            self._pill_hide()
        elif self.lingering and now - self.linger_start > 0.8 and self._user_moved_on():
            self._pill_hide()

    def _chat_logic(self, now):
        busy = self._step_scroll()
        busy |= self._step_fades(now)
        self._update_jump()
        if now - self.sb_seen < 1.4 or self.sb_drag is not None:
            self._draw_scrollbar()
        if self.listening:
            self._animate_bars(now); busy = True
        if self.indicator and self.blocks and self.blocks[-1].kind == "indicator":
            for k, d in enumerate(self.blocks[-1].extra.get("dots", [])):
                v = 0.5 + 0.5 * math.sin(now * 6.0 - k * 0.9)
                self.tcv.itemconfigure(d, fill=_mix("#4a4a52", "#c4c4cc", v))
            busy = True
        st = getattr(self, "hdot_state", "idle")
        if st in self.PULSING:
            r = self.px(3.2) + self.px(1.6) * (0.5 + 0.5 * math.sin(now * 8.3))
            c = self.px(6)
            self.hdot.coords(self.hdot_id, c - r, c - r, c + r, c + r)
            busy = True
        else:
            self.hdot.coords(self.hdot_id, self.px(1), self.px(1), self.px(11), self.px(11))
        if self.toast_until and now > self.toast_until:
            self.toast_until = 0.0
            self.toast_lbl.place_forget()
        # docked / undocked while open: keep it centered on the primary screen
        if (int(now) != getattr(self, "_geo_check", 0) and self.anim is None and self.chat_pos is None
                and self.drag is None):
            self._geo_check = int(now)
            mon, work = _primary()
            tx = work.left + (work.right - work.left - self.CW) // 2
            if (tx, work.top + self.px(10)) != self.geo[:2]:
                self._apply_geo((tx, work.top + self.px(10), self.CW, self.CH))
        return busy

    # ============================================================ F20
    def _hotkey_loop(self):
        if not _u32.RegisterHotKey(None, 0x4843, 0x4000, VK_F20):      # MOD_NOREPEAT
            self.log(f"F20 hotkey unavailable (error {ctypes.get_last_error()}); watching the key instead.")
            self.f20_poll = True
            return
        msg = wt.MSG()
        while _u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message != 0x0312:                                  # WM_HOTKEY
                continue
            t0 = time.time()
            held = False
            while _down(VK_F20):
                if time.time() - t0 >= F20_HOLD_S:
                    held = True
                    break
                time.sleep(0.012)
            self.q.put(("f20", "hold" if held else "tap"))

    def _poll_f20(self, now):
        down = _down(VK_F20)
        was, t0 = self.f20_was
        if down and not was:
            self.f20_was = (True, now)
        elif down and was and t0 and now - t0 >= F20_HOLD_S:
            self.f20_was = (True, 0.0)
            self._f20("hold")
        elif not down and was:
            if t0:
                self._f20("tap")
            self.f20_was = (False, 0.0)


MODEL_LABEL = {"haiku": "Haiku", "sonnet": "Sonnet", "opus": "Opus"}
