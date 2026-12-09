"""Say which alarms are set, or when the user wakes up (next / today / tomorrow / a weekday)."""
import re
import sys
from datetime import datetime, timedelta

from pathlib import Path  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))   # the Hey Claude folder (workspace\skills\<id>\run.py)
import clock  # noqa: E402


def spoken(hour, minute):
    """'4:00 PM' -> '4 PM', '5:05 PM' -> '5 oh 5 PM' so the voice reads it as a time."""
    s = clock.fmt_clock(hour, minute)
    s = re.sub(r":00(?=\s*[AP]M)", "", s)
    return re.sub(r":0(\d)", r" oh \1", s)

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def target_day(word):
    word = (word or "").strip().lower()
    today = datetime.now().date()
    if word.startswith("{"):           # trigger without a day
        return None
    if "tomorrow" in word:
        return today + timedelta(days=1)
    if "today" in word or "this morning" in word:
        return today
    for i, d in enumerate(DAYS):
        if d in word:
            return today + timedelta(days=(i - today.weekday()) % 7 or 7)
    return None                        # "{day}" or anything else: next alarm


def rings_on(a, day):
    """Timestamp the alarm rings on that date, or None."""
    if a["repeat"] == "once" or a.get("snoozed"):
        ts = clock.alarm_due(a)
        return ts if datetime.fromtimestamp(ts).date() == day else None
    if a["repeat"] == "weekdays" and day.weekday() >= 5:
        return None
    t = datetime.combine(day, datetime.min.time()).replace(hour=a["hour"], minute=a["minute"])
    return t.timestamp() if t > datetime.now() else None


def label(a):
    return f" for {a['label'].lower()}" if a["label"] else ""


def main():
    alarms = [a for a in clock.load()["alarms"] if a["enabled"]]
    if not alarms:
        print("You don't have any alarms set.")
        return
    day = target_day(sys.argv[1] if len(sys.argv) > 1 else "")
    if day is None:                    # no day named: list them and say which is next
        a = min(alarms, key=clock.alarm_due)
        ts = clock.alarm_due(a)
        left = clock.fmt_duration(max(60, ts - datetime.now().timestamp()))
        nxt = f"next one is {clock.day_word(ts)} at {spoken(a['hour'], a['minute'])}{label(a)}, in {left}."
        if len(alarms) == 1:
            print(f"You have one alarm, {nxt}")
        else:
            listing = clock.describe({"timers": [], "alarms": alarms,
                                      "stopwatch": {"start": None, "acc": 0, "laps": []}})
            print(f"You have {len(alarms)} alarms. {listing} The {nxt}")
        return
    hits = sorted((ts, a) for a in alarms if (ts := rings_on(a, day)) is not None)
    word = clock.day_word(datetime.combine(day, datetime.min.time()).timestamp() + 43200)
    if not hits:
        print(f"You don't have an alarm set for {word}.")
        return
    ts, a = hits[0]
    t = datetime.fromtimestamp(ts)
    extra = "".join(f", then {spoken(datetime.fromtimestamp(x).hour, datetime.fromtimestamp(x).minute)}{label(b)}" for x, b in hits[1:])
    print(f"You're waking up {word} at {spoken(t.hour, t.minute)}{label(a)}{extra}.")


if __name__ == "__main__":
    main()
