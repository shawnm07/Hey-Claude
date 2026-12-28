"""
The history behind the Notifications panel: everything the pill showed (or held back because the screen was locked),
newest last, in notices-log.jsonl (private, git-ignored). Written by the listener and the HUD (add), read and cleared by
the chat window's panel (chat_window.py), which is its own process, so every change goes through a lock file.
"""
import contextlib
import json
import os
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG_FILE = HERE / "notices-log.jsonl"
SEEN_FILE = HERE / "notices-seen.txt"          # when the panel was last looked at (unread dot)
LOCK_FILE = HERE / "notices-log.lock"
KEEP_MAX = 1000
KINDS = ("notice", "heads-up", "muted")


def keep_days() -> float:
    try:
        v = json.loads((HERE / "workspace" / "settings.json").read_text(encoding="utf-8")).get("notice_history_days", 30)
        return min(365.0, max(1.0, float(v)))
    except Exception:
        return 30.0


@contextlib.contextmanager
def _locked():
    fd, end = None, time.time() + 2.0
    while fd is None:
        try:
            fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):
            with contextlib.suppress(OSError):
                if time.time() - LOCK_FILE.stat().st_mtime > 10:
                    LOCK_FILE.unlink()             # left behind by a crash
            if time.time() > end:
                raise TimeoutError("the notification history is busy")
            time.sleep(0.02)
    try:
        yield
    finally:
        os.close(fd)
        with contextlib.suppress(OSError):
            LOCK_FILE.unlink()


def _read() -> list:
    try:
        lines = LOG_FILE.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    out = []
    for ln in lines:
        with contextlib.suppress(ValueError):
            d = json.loads(ln)
            if isinstance(d, dict) and d.get("id") and isinstance(d.get("t"), (int, float)):
                out.append(d)
    return out


def _write(items):
    tmp = LOG_FILE.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in items), encoding="utf-8")
    os.replace(tmp, LOG_FILE)


def add(title, detail="", kind="notice"):
    d = {"id": uuid.uuid4().hex[:12], "t": time.time(), "title": str(title)[:120], "detail": str(detail)[:600],
         "kind": kind if kind in KINDS else "notice"}
    with _locked():
        cut = time.time() - keep_days() * 86400
        _write([x for x in _read() if x["t"] >= cut][-(KEEP_MAX - 1):] + [d])
    return d


def seen_at() -> float:
    try:
        return float(SEEN_FILE.read_text().strip())
    except (OSError, ValueError):
        return 0.0


def snapshot() -> dict:
    cut = time.time() - keep_days() * 86400
    return {"items": [x for x in _read() if x["t"] >= cut][::-1], "seen": seen_at(), "days": keep_days()}


def op(name, item_id=None) -> dict:
    """The panel's buttons: seen (opened) | remove (one) | clear (all)."""
    if name == "seen":
        SEEN_FILE.write_text(str(time.time()))
    elif name == "remove" and item_id:
        with _locked():
            _write([x for x in _read() if x["id"] != item_id])
    elif name == "clear":
        with _locked():
            _write([])
    else:
        return {"ok": False}
    return {"ok": True}
