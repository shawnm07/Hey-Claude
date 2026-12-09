"""Muted-audio heads-up (added 2026-12-07, the user's wish).

When sound starts playing on this laptop while the default output is muted (or at 0 %), the pill drops a card:
"Device is muted" with Unmute / Dismiss buttons. Polls Core Audio twice a second on its own thread:
- the default output's mute flag and volume (IAudioEndpointVolume),
- every audio session's peak meter (IAudioSessionManager2 -> IAudioMeterInformation). Session meters read
  the signal BEFORE the endpoint mute, so they still move while the device is muted.
Hey Claude's own sessions (its voice, chimes, the Bluetooth keep-alive tone) are ignored. A sound has to keep
going for about 1.5 s, so notification dings don't trigger it. One card per stretch of playing: it comes back
only after 20 s of quiet, or after the device was unmuted and muted again.

Run `python mute_watch.py` to print what it sees (a test).
"""
import ctypes
import ctypes.wintypes as wt
import os
import threading
import time
import uuid

POLL_S = 0.5
PEAK_MIN = 0.01          # about -40 dB: anything quieter doesn't count as "playing"
SUSTAIN_S = 1.5          # sound must keep going this long (dings and clicks don't count)
GAP_S = 1.0              # short gaps inside one stretch of playing (between songs, pauses in speech)
CARD_S = 20.0            # the card goes away by itself after this long
REARM_QUIET_S = 20.0     # after this much quiet, a new stretch of playing may show the card again


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8)]


def _guid(s):
    u = uuid.UUID(s)
    g = _GUID(u.fields[0], u.fields[1], u.fields[2])
    g.Data4[:] = list(u.bytes[8:])
    return g


CLSID_MMDeviceEnumerator = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDeviceEnumerator = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_IAudioEndpointVolume = _guid("5CDF2C82-841E-4546-9722-0CF74078229A")
IID_IAudioSessionManager2 = _guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
IID_IAudioSessionControl2 = _guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
IID_IAudioMeterInformation = _guid("C02216F6-8C67-4B5B-9D00-D008E73E0064")
PPV = ctypes.POINTER(ctypes.c_void_p)


def _com(obj, index, restype, *argtypes):
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])


def _release(obj):
    if obj:
        try:
            _com(obj, 2, ctypes.c_ulong)(obj)
        except Exception:
            pass


def _qi(obj, iid):
    out = ctypes.c_void_p()
    hr = _com(obj, 0, ctypes.HRESULT, ctypes.POINTER(_GUID), PPV)(obj, ctypes.byref(iid), ctypes.byref(out))
    return out if hr == 0 and out else None


def _default_device():
    """IMMDevice* of the default output (caller releases)."""
    ole32 = ctypes.windll.ole32
    enum, dev = ctypes.c_void_p(), ctypes.c_void_p()
    hr = ole32.CoCreateInstance(ctypes.byref(CLSID_MMDeviceEnumerator), None, 23,
                                ctypes.byref(IID_IMMDeviceEnumerator), ctypes.byref(enum))
    if hr != 0:
        raise OSError(f"CoCreateInstance failed 0x{hr & 0xFFFFFFFF:08X}")
    try:
        hr = _com(enum, 4, ctypes.HRESULT, ctypes.c_int, ctypes.c_int, PPV)(enum, 0, 0, ctypes.byref(dev))
        if hr != 0 or not dev:
            raise OSError("no default output device")
        return dev
    finally:
        _release(enum)


def _activate(dev, iid):
    out = ctypes.c_void_p()
    hr = _com(dev, 3, ctypes.HRESULT, ctypes.POINTER(_GUID), wt.DWORD, ctypes.c_void_p, PPV)(
        dev, ctypes.byref(iid), 23, None, ctypes.byref(out))
    if hr != 0 or not out:
        raise OSError(f"Activate failed 0x{hr & 0xFFFFFFFF:08X}")
    return out


def snapshot(skip_pids=()):
    """(muted, volume 0-100, [(pid, peak)] of sessions playing right now, skipping skip_pids)."""
    dev = _default_device()
    vol = mgr = senum = None
    try:
        vol = _activate(dev, IID_IAudioEndpointVolume)
        m, lvl = wt.BOOL(), ctypes.c_float()
        _com(vol, 15, ctypes.HRESULT, ctypes.POINTER(wt.BOOL))(vol, ctypes.byref(m))               # GetMute
        _com(vol, 9, ctypes.HRESULT, ctypes.POINTER(ctypes.c_float))(vol, ctypes.byref(lvl))      # GetMasterVolumeLevelScalar
        playing = []
        mgr = _activate(dev, IID_IAudioSessionManager2)
        senum = ctypes.c_void_p()
        if _com(mgr, 5, ctypes.HRESULT, PPV)(mgr, ctypes.byref(senum)) == 0 and senum:          # GetSessionEnumerator
            n = ctypes.c_int()
            _com(senum, 3, ctypes.HRESULT, ctypes.POINTER(ctypes.c_int))(senum, ctypes.byref(n))   # GetCount
            for i in range(n.value):
                ctl = ctypes.c_void_p()
                if _com(senum, 4, ctypes.HRESULT, ctypes.c_int, PPV)(senum, i, ctypes.byref(ctl)) != 0 or not ctl:
                    continue
                c2 = meter = None
                try:
                    st = ctypes.c_int()
                    _com(ctl, 3, ctypes.HRESULT, ctypes.POINTER(ctypes.c_int))(ctl, ctypes.byref(st))  # GetState
                    if st.value != 1:                  # AudioSessionStateActive
                        continue
                    c2 = _qi(ctl, IID_IAudioSessionControl2)
                    pid = wt.DWORD(0)
                    if c2:
                        _com(c2, 14, ctypes.HRESULT, ctypes.POINTER(wt.DWORD))(c2, ctypes.byref(pid))  # GetProcessId
                    if pid.value in skip_pids:
                        continue
                    meter = _qi(ctl, IID_IAudioMeterInformation)
                    if not meter:
                        continue
                    peak = ctypes.c_float()
                    _com(meter, 3, ctypes.HRESULT, ctypes.POINTER(ctypes.c_float))(meter, ctypes.byref(peak))
                    if peak.value >= PEAK_MIN:
                        playing.append((pid.value, round(peak.value, 3)))
                finally:
                    _release(meter); _release(c2); _release(ctl)
        return bool(m.value), round(lvl.value * 100), playing
    finally:
        _release(senum); _release(mgr); _release(vol); _release(dev)


def unmute(min_volume=20):
    """Unmute the default output; if it was at 0 %, bring it to min_volume. Returns the new volume."""
    ctypes.windll.ole32.CoInitializeEx(None, 0)
    dev = _default_device()
    vol = None
    try:
        vol = _activate(dev, IID_IAudioEndpointVolume)
        lvl = ctypes.c_float()
        _com(vol, 9, ctypes.HRESULT, ctypes.POINTER(ctypes.c_float))(vol, ctypes.byref(lvl))
        if lvl.value < 0.01:
            _com(vol, 7, ctypes.HRESULT, ctypes.c_float, ctypes.c_void_p)(vol, min_volume / 100.0, None)
            lvl.value = min_volume / 100.0
        _com(vol, 14, ctypes.HRESULT, wt.BOOL, ctypes.c_void_p)(vol, False, None)                  # SetMute(FALSE)
        return round(lvl.value * 100)
    finally:
        _release(vol); _release(dev)


def _process_name(pid):
    if not pid:
        return "System sounds"
    try:
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf, n = ctypes.create_unicode_buffer(520), wt.DWORD(520)
            if ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                name = os.path.basename(buf.value).rsplit(".", 1)[0]
                return {"msedge": "Edge", "chrome": "Chrome", "firefox": "Firefox", "spotify": "Spotify",
                        "vlc": "VLC"}.get(name.lower(), name)
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    except Exception:
        pass
    return ""


class MuteWatch(threading.Thread):
    """card(on, title, detail): show / take away the pill card. enabled(): settings "mute_alert".
    awake(): the screen is on and unlocked (no point otherwise)."""

    def __init__(self, card, enabled=lambda: True, awake=lambda: True, log=print, skip_pids=None):
        super().__init__(daemon=True, name="mute-watch")
        self.card, self.enabled, self.awake, self.log = card, enabled, awake, log
        self.skip_pids = set(skip_pids or ()) | {os.getpid()}
        self.run_start = self.last_sound = 0.0         # the current stretch of playing
        self.shown_at = 0.0                            # when the card went up (0 = not up)
        self.spent = False                             # this stretch already had its card (shown or dismissed)
        self.was_muted = False
        self.lock = threading.Lock()

    def dismiss(self):
        """Dismiss / Unmute was clicked: no more card for this stretch of playing."""
        with self.lock:
            self.spent, self.shown_at = True, 0.0

    def _off(self):
        if self.shown_at:
            self.shown_at = 0.0
            self.card(False, "", "")

    def run(self):
        ctypes.windll.ole32.CoInitializeEx(None, 0)
        errors = 0
        while True:
            time.sleep(POLL_S)
            try:
                if not self.enabled() or not self.awake():
                    with self.lock:
                        self._off()
                    continue
                muted, level, playing = snapshot(self.skip_pids)
                errors = 0
            except Exception as e:
                errors += 1
                if errors in (1, 20) or errors % 600 == 0:
                    self.log(f"Mute watch: {e!r}")
                time.sleep(min(10, errors))
                continue
            now = time.time()
            silenced = muted or level == 0
            with self.lock:
                if playing:
                    if now - self.last_sound > GAP_S:
                        self.run_start = now                  # a new stretch of playing starts
                    self.last_sound = now
                quiet = now - self.last_sound
                if not silenced:
                    self.spent = False                        # unmuted: a later mute can show it again
                    self._off()
                elif not self.was_muted:
                    self.spent = False                        # just muted: re-armed
                if quiet >= REARM_QUIET_S:
                    self.spent = False
                self.was_muted = silenced
                if self.shown_at and (quiet > 3 or now - self.shown_at > CARD_S):
                    self.spent = True
                    self._off()
                    continue
                going = bool(playing) and now - self.run_start >= SUSTAIN_S
                if silenced and going and not self.spent and not self.shown_at:
                    self.shown_at = now
                    who = ", ".join(sorted({n for n in (_process_name(p) for p, _ in playing) if n}))
                    title = "Device is muted" if muted else "Volume is at 0"
                    detail = (f"{who} is playing sound you can't hear." if who
                              else "Something is playing sound you can't hear.") + " Unmute?"
                    self.log(f"Mute watch: sound while {'muted' if muted else 'at 0 %'} ({playing}).")
                    self.card(True, title, detail)


if __name__ == "__main__":
    ctypes.windll.ole32.CoInitializeEx(None, 0)
    for _ in range(6):
        print(snapshot(), flush=True)
        time.sleep(0.5)
