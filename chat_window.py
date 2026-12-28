"""
Hey Claude's chat window: a WebView2 page (pywebview) in its own process.

pywebview needs the main thread and Hey Claude's main thread already runs Tk (the pill), so hud.WebChat starts
this as a separate process at launch (hidden, so opening it later is instant). The two talk over
multiprocessing.connection on 127.0.0.1 with a random key (HC_CHAT_PORT / HC_CHAT_KEY).

  Hey Claude -> here: {"t": "init" | "add" | "status" | "event" | "reset" | "speaking" | "mic" | "toast" | "usage"
                       | "net" | "theme" | "pick" | "labels" | "load" | "clock" | "show" | "hide" | "toggle"
                       | "quit", ...}     ("clock": open the timers panel on msg["tab"])

The timers panel reads and changes workspace/clock.json itself (Api.clock_get / clock_op, via clock.py); the
listener's clock engine notices and does the ringing.
  here -> Hey Claude: {"t": "ready"} / {"t": "action", "a": [...]} / {"t": "visible", "on": bool, "fg": bool}

The window has a normal Windows frame, so maximize, minimize, Aero Snap and dragging work like any window. The
X only hides it. Every time it opens it slides down from the top-center of the primary screen at its default
size (like the old chat), whatever size or place it had before; closing slides it back up. Like the pill, it is
excluded from screenshots (WDA_EXCLUDEFROMCAPTURE).
"""
import base64
import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import subprocess
import sys
import threading
import time
from multiprocessing.connection import Client
from pathlib import Path

import webview

HERE = Path(__file__).resolve().parent
UI = HERE / "chatui" / "index.html"
WORKSPACE = HERE / "workspace"
UPLOADS = WORKSPACE / "uploads"
CONV_DIR = WORKSPACE / "conversations"
MAX_UPLOAD = 25 * 1024 * 1024
DEFAULT_W, DEFAULT_H = 560, 720                    # opening size (scaled for the screen's DPI)
OPEN_S, CLOSE_S = 0.26, 0.18                       # slide down / up (same as the old chat and the pill)
u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
u32.GetForegroundWindow.restype = wt.HWND
u32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.c_void_p]
u32.SetForegroundWindow.argtypes = [wt.HWND]
u32.IsWindow.argtypes = [wt.HWND]
u32.IsIconic.argtypes = [wt.HWND]
u32.IsZoomed.argtypes = [wt.HWND]
u32.BringWindowToTop.argtypes = [wt.HWND]
u32.SetWindowDisplayAffinity.argtypes = [wt.HWND, wt.DWORD]
u32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
u32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
u32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
u32.GetWindowLongW.restype = ctypes.c_long
u32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_long]
u32.GetDpiForWindow.argtypes = [wt.HWND]
u32.GetDpiForWindow.restype = wt.UINT
u32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]


class _MI(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


class _WP(ctypes.Structure):
    _fields_ = [("length", wt.UINT), ("flags", wt.UINT), ("showCmd", wt.UINT), ("ptMinPosition", wt.POINT),
                ("ptMaxPosition", wt.POINT), ("rcNormalPosition", wt.RECT)]


def primary_areas():
    mi = _MI(); mi.cbSize = ctypes.sizeof(_MI)
    u32.MonitorFromPoint.restype = wt.HMONITOR
    u32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
    u32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(_MI)]
    u32.GetMonitorInfoW(u32.MonitorFromPoint(wt.POINT(0, 0), 1), ctypes.byref(mi))
    return mi.rcMonitor, mi.rcWork


_dwm = ctypes.WinDLL("dwmapi")


def ease_out(t):
    return 1 - (1 - t) ** 3


def ease_in(t):
    return t * t * t


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def set_clipboard(text: str) -> bool:
    CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002
    k32.GlobalAlloc.restype, k32.GlobalLock.restype = ctypes.c_void_p, ctypes.c_void_p
    k32.GlobalLock.argtypes = k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    u32.SetClipboardData.argtypes = [wt.UINT, ctypes.c_void_p]
    data = (text or "").encode("utf-16-le") + b"\0\0"
    for _ in range(10):
        if u32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        u32.EmptyClipboard()
        h = k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        p = k32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        k32.GlobalUnlock(h)
        return bool(u32.SetClipboardData(CF_UNICODETEXT, h))
    finally:
        u32.CloseClipboard()


def chat_title(msgs) -> str:
    for m in msgs:
        if m.get("role") == "user" and (m.get("text") or "").strip():
            t = re.sub(r"\s+", " ", m["text"]).strip()
            t = re.sub(r"\(Attached files:.*?\)", "", t).strip()
            return (t[:70] + "…") if len(t) > 70 else t
    return "(no messages)"


class Api:
    """Called from the page as window.pywebview.api.<name>(...). Never raise: return plain values."""

    def __init__(self, app):
        self._app = app

    def ready(self):
        self._app.on_page_ready()
        return True

    def action(self, a):
        self._app.send({"t": "action", "a": list(a)})
        return True

    def hide(self):
        threading.Thread(target=self._app.hide, daemon=True).start()
        return True

    def copy(self, text):
        return set_clipboard(text)

    def open_path(self, path):
        try:
            if re.match(r"https?://", path or ""):
                os.startfile(path)                     # the default browser
                return ""
            p = Path(path)
            if not p.exists():
                return f"Not found: {path}"
            os.startfile(str(p))
            return ""
        except Exception as e:
            return str(e)

    def reveal(self, path):
        try:
            p = Path(path)
            if p.exists():
                subprocess.Popen(["explorer", "/select,", str(p)])
            elif p.parent.exists():
                os.startfile(str(p.parent))
            else:
                return f"Not found: {path}"
            return ""
        except Exception as e:
            return str(e)

    def file_info(self, path):
        """For previews: {exists, size, image (data URL if a small image), text (first lines if text)}."""
        try:
            p = Path(path)
            if not p.is_file():
                return {"exists": p.exists(), "dir": p.is_dir()}
            info = {"exists": True, "size": p.stat().st_size, "name": p.name}
            ext = p.suffix.lower()
            if ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp") and info["size"] < 8 * 1024 * 1024:
                mime = "image/jpeg" if ext in (".jpg", ".jpeg") else f"image/{ext[1:]}"
                info["image"] = f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode()
            elif ext in (".txt", ".md", ".py", ".js", ".json", ".ps1", ".css", ".html", ".csv", ".log", ".yml",
                         ".yaml", ".toml", ".ini", ".bat", ".cmd", ".xml", ".ts", ".c", ".cpp", ".h", ".java"):
                with open(p, encoding="utf-8", errors="replace") as f:
                    info["text"] = f.read(4000)
            return info
        except Exception as e:
            return {"exists": False, "error": str(e)}

    def save_upload(self, name, b64):
        try:
            data = base64.b64decode(b64)
            if len(data) > MAX_UPLOAD:
                return {"error": f"{name} is over 25 MB."}
            UPLOADS.mkdir(parents=True, exist_ok=True)
            safe = re.sub(r"[^\w.\- ]+", "_", Path(name).name).strip() or "file"
            path = UPLOADS / f"{time.strftime('%Y%m%d-%H%M%S')}-{safe}"
            path.write_bytes(data)
            return {"path": str(path)}
        except Exception as e:
            return {"error": str(e)}

    def pick_files(self):
        try:
            res = self._app.window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True)
            return [str(p) for p in (res or [])]
        except Exception as e:
            log(f"file dialog failed: {e!r}")
            return []

    def list_chats(self):
        out = []
        try:
            files = sorted(CONV_DIR.glob("*.jsonl"), reverse=True)[:300]
            for f in files:
                msgs = []
                with open(f, encoding="utf-8") as fh:
                    for line in fh:
                        try:
                            r = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if r.get("type") == "msg":
                            msgs.append(r)
                if not msgs:
                    continue
                out.append({"name": f.name, "t": msgs[0].get("t", 0), "title": chat_title(msgs), "n": len(msgs)})
        except Exception as e:
            log(f"list_chats failed: {e!r}")
        return out

    # ---- the timers / alarms / stopwatch panel (state in workspace/clock.json, see clock.py)
    def clock_get(self, mtime=None):
        """-> the panel's state, or None if clock.json hasn't changed since `mtime`."""
        try:
            import clock
            try:
                mt = clock.STATE_FILE.stat().st_mtime
            except OSError:
                mt = 0
            if mtime is not None and mt == mtime:
                return None
            s = clock.snapshot()
            s["mtime"] = mt
            return s
        except Exception as e:
            log(f"clock_get failed: {e!r}")
            return {"error": str(e)}

    def clock_op(self, op, args=None):
        try:
            import clock
            return clock.ui_op(op, args or {})
        except Exception as e:
            log(f"clock_op {op!r} failed: {e!r}")
            return {"ok": False, "error": str(e)}

    # ---- the notifications panel (history in notices-log.jsonl, see notices.py)
    def notices_get(self):
        try:
            import notices
            return notices.snapshot()
        except Exception as e:
            log(f"notices_get failed: {e!r}")
            return {"error": str(e)}

    def notices_op(self, op, item_id=None):
        try:
            import notices
            return notices.op(op, item_id)
        except Exception as e:
            log(f"notices_op {op!r} failed: {e!r}")
            return {"ok": False, "error": str(e)}

    def load_chat(self, name):
        try:
            f = CONV_DIR / Path(name).name
            msgs = []
            with open(f, encoding="utf-8") as fh:
                for line in fh:
                    try:
                        r = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if r.get("type") == "msg":
                        msgs.append(r)
            return msgs
        except Exception as e:
            return {"error": str(e)}


class App:
    def __init__(self):
        port, key = int(os.environ["HC_CHAT_PORT"]), bytes.fromhex(os.environ["HC_CHAT_KEY"])
        self.conn = Client(("127.0.0.1", port), authkey=key)
        self.slock = threading.Lock()
        self.page_ready, self.backlog = False, []
        self.hwnd, self.prev_fg, self.visible, self.theme = None, None, False, {}
        self.anim_lock, self.anim_gen, self.closing = threading.Lock(), 0, False
        self.window = webview.create_window(
            "Hey Claude", url=str(UI), js_api=Api(self), width=DEFAULT_W, height=DEFAULT_H, x=-32000, y=-32000,
            min_size=(380, 440), hidden=True, background_color="#18181b", text_select=True)
        ev = self.window.events
        ev.closing += self.on_closing
        ev.minimized += lambda: self.report()
        ev.restored += lambda: self.report()
        ev.maximized += lambda: self.report()

    # ---------------------------------------------------------------- link to Hey Claude
    def send(self, msg):
        try:
            with self.slock:
                self.conn.send(msg)
        except Exception as e:
            log(f"send failed: {e!r}")

    def reader(self):
        while True:
            try:
                msg = self.conn.recv()
            except (EOFError, OSError):
                log("Hey Claude went away; closing.")
                os._exit(0)
            try:
                self.dispatch(msg)
            except Exception as e:
                log(f"dispatch {msg.get('t')!r} failed: {e!r}")

    def dispatch(self, msg):
        t = msg.get("t")
        if t == "show":
            self.show()
        elif t == "hide":
            self.hide()
        elif t == "toggle":
            self.toggle()
        elif t == "quit":
            os._exit(0)
        else:
            if t == "theme":
                self.theme = msg.get("theme") or {}
                self.apply_titlebar()
            self.to_page(msg)

    def to_page(self, msg):
        if not self.page_ready:
            self.backlog.append(msg)
            return
        try:
            self.window.evaluate_js(f"window.HC && HC.recv({json.dumps(msg, ensure_ascii=False)})")
        except Exception as e:
            log(f"to_page {msg.get('t')!r} failed: {e!r}")

    def on_page_ready(self):
        self.page_ready = True
        backlog, self.backlog = self.backlog, []
        for m in backlog:
            self.to_page(m)
        self.send({"t": "ready", "hwnd": self.hwnd or 0, "pid": os.getpid()})

    # ---------------------------------------------------------------- the window
    def native_setup(self):
        """Once the form exists: icon, taskbar identity, no screenshots, dark title bar."""
        try:
            self.hwnd = int(self.window.native.Handle.ToInt64())
        except Exception as e:
            log(f"no hwnd: {e!r}")
            return
        h = wt.HWND(self.hwnd)
        if not u32.SetWindowDisplayAffinity(h, 0x11):                 # WDA_EXCLUDEFROMCAPTURE
            log(f"couldn't exclude from screenshots (error {ctypes.get_last_error()})")
        try:
            sys.path.insert(0, str(HERE))
            from tray import load_icon
            from hud import _set_app_identity
            ico = HERE / "launcher" / "hey-claude.ico"
            for which, size in ((0, 16), (1, 32)):
                hi = load_icon(ico, size)
                if hi:
                    u32.SendMessageW(h, 0x80, which, hi)                # WM_SETICON
            _set_app_identity(self.hwnd)
        except Exception as e:
            log(f"icon / identity failed: {e!r}")
        try:
            pref = ctypes.c_int(2)                                      # rounded corners
            ctypes.windll.dwmapi.DwmSetWindowAttribute(h, 33, ctypes.byref(pref), 4)
        except Exception:
            pass
        self.apply_titlebar()

    def apply_titlebar(self):
        if not self.hwnd:
            return
        dark = self.theme.get("dark", True)
        try:
            v = ctypes.c_int(1 if dark else 0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(wt.HWND(self.hwnd), 20, ctypes.byref(v), 4)
            bg = (self.theme.get("bg") or ("#18181b" if dark else "#fafafa")).lstrip("#")
            r, g, b = int(bg[0:2], 16), int(bg[2:4], 16), int(bg[4:6], 16)
            cap = ctypes.c_int(r | (g << 8) | (b << 16))                 # caption color (Windows 11)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(wt.HWND(self.hwnd), 35, ctypes.byref(cap), 4)
        except Exception:
            pass

    def is_fg(self) -> bool:
        return bool(self.hwnd) and u32.GetForegroundWindow() == self.hwnd

    def report(self):
        mini = bool(self.hwnd) and bool(u32.IsIconic(wt.HWND(self.hwnd)))
        self.send({"t": "visible", "on": self.visible and not mini, "fg": self.is_fg(), "hwnd": self.hwnd or 0})

    def focus(self):
        if not self.hwnd:
            return
        h = wt.HWND(self.hwnd)
        fg = u32.GetForegroundWindow()
        tid = k32.GetCurrentThreadId()
        ftid = u32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = bool(ftid and ftid != tid and u32.AttachThreadInput(tid, ftid, True))
        try:
            u32.BringWindowToTop(h)
            u32.SetForegroundWindow(h)
        finally:
            if attached:
                u32.AttachThreadInput(tid, ftid, False)
        self.to_page({"t": "focus"})

    # ---- opening / closing: slide down from the top-center at the default size, every time
    def home_rect(self):
        """(x, y_open, y_hidden, w, h) in screen pixels: top-center of the primary screen's work area."""
        mon, work = primary_areas()
        s = (u32.GetDpiForWindow(wt.HWND(self.hwnd)) or 96) / 96.0 if self.hwnd else 1.0
        ww, wh = work.right - work.left, work.bottom - work.top
        w, h = int(min(DEFAULT_W * s, ww * 0.92)), int(min(DEFAULT_H * s, wh * 0.86))
        x = work.left + (ww - w) // 2
        return x, work.top + int(10 * s), mon.top - h - 12, w, h

    def _slide(self, x, ya, yb, w, h, dur, ease):
        """Move the window from ya to yb (screen pixels). A newer open / close cancels this one. One step per
        screen refresh (DwmFlush waits for the compositor), so the motion is even instead of landing on a
        7 ms timer that beats against the display; the size is set once, so WebView2 never re-lays out mid-slide."""
        with self.anim_lock:
            self.anim_gen += 1
            gen = self.anim_gen
        hw = wt.HWND(self.hwnd)
        u32.SetWindowPos(hw, None, x, int(ya), w, h, 0x0004 | 0x0010)                  # NOZORDER|NOACTIVATE
        t0 = time.perf_counter()
        while gen == self.anim_gen:
            t = min(1.0, (time.perf_counter() - t0) / dur)
            u32.SetWindowPos(hw, None, x, int(round(ya + (yb - ya) * ease(t))), 0, 0,
                             0x0001 | 0x0004 | 0x0010)                                 # NOSIZE|NOZORDER|NOACTIVATE
            if t >= 1.0:
                return True
            f0 = time.perf_counter()
            try:
                _dwm.DwmFlush()
            except Exception:
                pass
            if time.perf_counter() - f0 < 0.002:                                        # no compositor wait: pace it
                time.sleep(0.006)
        return False

    def _normalize_hidden(self, x, y, w, h):
        """While hidden: drop maximized / minimized and put it at (x, y, w, h), so it never opens maximized or
        where it was dragged last time."""
        hw = wt.HWND(self.hwnd)
        if u32.IsZoomed(hw) or u32.IsIconic(hw):
            mon, work = primary_areas()
            wp = _WP(); wp.length = ctypes.sizeof(_WP)
            u32.GetWindowPlacement(hw, ctypes.byref(wp))
            dx, dy = work.left - mon.left, work.top - mon.top                 # placement uses workspace coordinates
            wp.flags, wp.showCmd = 0, 0                                         # SW_HIDE: stays hidden
            wp.rcNormalPosition = wt.RECT(x - dx, y - dy, x - dx + w, y - dy + h)
            u32.SetWindowPlacement(hw, ctypes.byref(wp))
            u32.SetWindowLongW(hw, -16, u32.GetWindowLongW(hw, -16) & ~(0x01000000 | 0x20000000))  # MAXIMIZE|MINIMIZE
            try:
                self.window.restore()                    # WinForms' own state: Normal (only recorded while hidden)
            except Exception as e:
                log(f"restore failed: {e!r}")
        u32.SetWindowPos(hw, None, x, y, w, h, 0x0004 | 0x0010)

    def show(self):
        if not self.hwnd:
            self.native_setup()
        fg = u32.GetForegroundWindow()
        if fg and fg != self.hwnd:
            self.prev_fg = fg
        hw = wt.HWND(self.hwnd) if self.hwnd else None
        if self.visible and self.closing and hw is not None:             # reopened while sliding away: come back
            x, y_open, _, w, h = self.home_rect()
            r = wt.RECT()
            u32.GetWindowRect(hw, ctypes.byref(r))
            self.focus()
            self.report()
            self._slide(x, r.top, y_open, w, h, OPEN_S, ease_out)       # (cancels the close)
            return
        if self.visible and hw is not None and u32.IsIconic(hw):          # minimized: open it fresh, like closed
            self.window.hide()
            self.visible = False
        if not self.visible:
            x, y_open, y_hidden, w, h = self.home_rect()
            if hw is not None:
                self._normalize_hidden(x, y_hidden, w, h)
            self.window.show()
            self.visible = True
            self.focus()
            self.report()
            if hw is not None:
                self._slide(x, y_hidden, y_open, w, h, OPEN_S, ease_out)
            return
        self.focus()
        self.report()

    def hide(self):
        if not self.visible:
            return
        was_fg = self.is_fg()
        hw = wt.HWND(self.hwnd) if self.hwnd else None
        if hw is not None and not u32.IsZoomed(hw) and not u32.IsIconic(hw):
            r = wt.RECT()
            u32.GetWindowRect(hw, ctypes.byref(r))
            mon, _ = primary_areas()
            self.closing = True
            try:
                done = self._slide(r.left, r.top, mon.top - (r.bottom - r.top) - 12, r.right - r.left,
                                   r.bottom - r.top, CLOSE_S, ease_in)
            finally:
                self.closing = False
            if not done:
                return                                 # opened again meanwhile
        self.window.hide()
        self.visible = False
        if was_fg and self.prev_fg and u32.IsWindow(self.prev_fg):
            u32.SetForegroundWindow(self.prev_fg)
        self.report()

    def toggle(self):
        if not self.visible or (self.hwnd and u32.IsIconic(wt.HWND(self.hwnd))):
            self.show()
        elif self.is_fg():
            self.hide()
        else:
            self.focus()
            self.report()

    def on_closing(self):
        threading.Thread(target=self.hide, daemon=True).start()
        return False                                   # the X hides it; Hey Claude keeps running

    def started(self):
        for _ in range(150):                          # the WinForms form exists a moment after start
            if getattr(self.window, "native", None) is not None:
                break
            time.sleep(0.1)
        self.native_setup()
        threading.Thread(target=self.reader, daemon=True, name="hc-link").start()


def main():
    app = App()
    webview.start(app.started, gui="edgechromium", private_mode=True, debug="--debug" in sys.argv)


if __name__ == "__main__":
    main()
