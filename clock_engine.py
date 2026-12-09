"""
The clock engine: decides when timers and alarms ring, plays the looping chime, and keeps the volume audible.

It has no window. It runs on the HUD's Tk thread (it polls workspace/clock.json every 200 ms, 100 ms while
something rings), and the HUD shows what it knows: the ring card in the pill (Dismiss / Snooze), the running
timers on the dropped pill, and the full timers / alarms / stopwatch panel inside the chat window. Voice
commands, the panel and `python clock.py ...` all change clock.json (see clock.py); this is the one place that
turns "due" into "ringing".

    ClockEngine(root, get_volume, set_volume, log, on_show=fn(tab))
      .state            the latest clock.json state
      .ringing()        [(kind, item)] ringing right now
      .dismiss() / .more()   the ring card's buttons
      .chips(now)       short running items for the pill: [(tab, text)]
"""
import math
import time

import clock


class ClockEngine:
    def __init__(self, root, get_volume=None, set_volume=None, log=print, on_show=None):
        self.root, self.log, self.on_show = root, log, on_show
        self.get_volume, self.set_volume = get_volume, set_volume
        self.state, self.mtime, self.last_show = clock.load(), None, None
        self.sounding, self.vol_saved, self._err_t = None, None, 0.0
        try:
            clock.ensure_sounds()
        except Exception as e:
            log(f"Clock: couldn't make the sounds ({e!r}).")
        self._tick()

    # ---------------------------------------------------------------- what the HUD reads
    def ringing(self):
        return clock.ringing(self.state)

    def reload(self):
        self.state = clock.load()
        try:
            self.mtime = clock.STATE_FILE.stat().st_mtime
        except OSError:
            self.mtime = None

    def dismiss(self):
        clock.dismiss()
        self.reload()
        self._sound(time.time())

    def more(self):
        clock.ring_more()
        self.reload()
        self._sound(time.time())

    def ring_card(self):
        """(big title, detail line, second button text or None) for what's ringing, or None."""
        ring = self.ringing()
        if not ring:
            return None
        kind, item = ring[0]
        if kind == "alarm":
            title = clock.fmt_clock(item["hour"], item["minute"])
            sub = item["label"] or "Alarm"
            more = f"Snooze {clock.snooze_s() // 60} min" if clock.snooze_on() else None
        else:
            title = "Time's up"
            sub = item["label"] or (clock.fmt_duration(item["duration"]) + " timer")
            more = "+1 min"
        if len(ring) > 1:
            sub += f"  ·  and {len(ring) - 1} more"
        return title, sub, more

    def chips(self, now=None):
        """Running timers, the next alarms and the stopwatch, shortest first: [(tab, text)]."""
        now = now or time.time()
        s, out = self.state, []
        for t in sorted(s["timers"], key=lambda t: clock.timer_left(t, now)):
            if t.get("ringing"):
                continue
            sec = math.ceil(clock.timer_left(t, now))
            left = f"{sec // 3600}:{sec // 60 % 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"
            out.append(("timers", f"{t['label'] or 'Timer'}  {left}" + ("  (paused)" if t["ends"] is None else "")))
        for a in sorted((a for a in s["alarms"] if a["enabled"] and not a.get("ringing")), key=clock.alarm_due):
            if clock.alarm_due(a) - now < 24 * 3600:                       # only today's / tomorrow morning's
                out.append(("alarms", f"{a['label'] or 'Alarm'}  {clock.fmt_clock(a['hour'], a['minute'])}"))
        sw = s["stopwatch"]
        if sw.get("start"):
            e = int(clock.stopwatch_elapsed(sw, now))
            out.append(("stopwatch", f"Stopwatch  {e // 3600}:{e // 60 % 60:02d}:{e % 60:02d}" if e >= 3600
                        else f"Stopwatch  {e // 60}:{e % 60:02d}"))
        return out

    # ---------------------------------------------------------------- the clock itself
    def _fire(self, now):
        """Start ringing whatever is due. Alarms missed by a lot (laptop asleep) are skipped, not rung late."""
        due_t = [t["id"] for t in self.state["timers"] if t["ends"] is not None and not t.get("ringing") and t["ends"] <= now]
        due_a = [a["id"] for a in self.state["alarms"]
                 if a["enabled"] and not a.get("ringing") and clock.alarm_due(a) <= now]
        if not (due_t or due_a):
            return
        missed = []

        def fn(s):
            for t in s["timers"]:
                if t["id"] in due_t:
                    t["ringing"] = now
            for a in list(s["alarms"]):
                if a["id"] in due_a:
                    if now - clock.alarm_due(a) > clock.MISSED_AFTER_S:
                        missed.append(clock.fmt_clock(a["hour"], a["minute"]))
                        clock._alarm_done(s, a)
                    else:
                        a["ringing"] = now
        clock.edit(fn)
        for m in missed:
            self.log(f"Clock: the {m} alarm was missed (the laptop was asleep).")
        self.reload()
        self.log(f"Clock: ringing ({len(due_t)} timer(s), {len(due_a) - len(missed)} alarm(s)).")

    def _sound(self, now):
        """The looping chime: alarm sound if any alarm rings, else the timer sound; quiet after
        ring_quiet_after_minutes (the card stays up). Raises the volume to ring_min_volume while it rings."""
        ringing = self.ringing()
        loud = [(k, i) for k, i in ringing if now - (i.get("ringing") or now) < clock.ring_limit_s()]
        want = ("alarm" if any(k == "alarm" for k, _ in loud) else "timer") if loud else None
        if want == self.sounding:
            return
        self.sounding = want
        if want:
            clock.play(want, loop=True)
            if self.get_volume and self.vol_saved is None:
                try:
                    v = self.get_volume()
                    if v < clock.ring_min_volume():
                        self.set_volume(clock.ring_min_volume())
                        self.vol_saved = v
                except Exception as e:
                    self.log(f"Clock: volume check failed ({e!r}).")
        else:
            clock.stop_sound()
            if self.vol_saved is not None:
                try:
                    if self.get_volume() == clock.ring_min_volume():          # you didn't change it meanwhile
                        self.set_volume(self.vol_saved)
                except Exception:
                    pass
                self.vol_saved = None

    def _tick(self):
        now = time.time()
        try:
            try:
                mt = clock.STATE_FILE.stat().st_mtime
            except OSError:
                mt = None
            if mt != self.mtime:
                self.mtime = mt
                self.state = clock.load()
                req = self.state.get("show")
                if req and req.get("t") != self.last_show:
                    if (self.last_show is not None or now - req.get("t", 0) < 10) and self.on_show:
                        self.on_show(req.get("tab") or "timers")
                    self.last_show = req.get("t")
            self._fire(now)
            self._sound(now)
        except Exception as e:
            if now - self._err_t > 10:
                self._err_t = now
                self.log(f"Clock error: {e!r}")
        self.root.after(100 if self.sounding or self.ringing() else 200, self._tick)
