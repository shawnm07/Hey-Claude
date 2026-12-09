"""Say which timers are running, or how much time is left on one (by its label)."""
import re
import sys
from datetime import datetime

from pathlib import Path  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))   # the Hey Claude folder (workspace\skills\<id>\run.py)
import clock  # noqa: E402


def spoken(hour, minute):
    """'4:00 PM' -> '4 PM', '5:05 PM' -> '5 oh 5 PM' so the voice reads it as a time."""
    s = clock.fmt_clock(hour, minute)
    s = re.sub(r":00(?=\s*[AP]M)", "", s)
    return re.sub(r":0(\d)", r" oh \1", s)


def clean(label):
    label = (label or "").strip().lower()
    if label.startswith("{"):          # trigger without a label
        return ""
    label = re.sub(r"^(?:my|the|a|your|this|that)\b ?", "", label)
    label = re.sub(r"\b(?:timer|timers|countdown)$", "", label).strip()
    return "" if label in ("my", "the", "a", "current", "") else label


def say(t):
    name = f"The {t['label'].lower()} timer" if t["label"] else "Your timer"
    if t.get("ringing"):
        return f"{name} is going off right now."
    left = clock.timer_left(t)
    if t["ends"] is None:
        return f"{name} is paused with {clock.fmt_duration(left)} left."
    end = datetime.fromtimestamp(t["ends"])
    return f"{name} has {clock.fmt_duration(left)} left, done at {spoken(end.hour, end.minute)}."


def main():
    label = clean(sys.argv[1] if len(sys.argv) > 1 else "")
    timers = sorted(clock.load()["timers"], key=clock.timer_left)
    if not timers:
        print("You don't have any timers running.")
        return
    if label:
        hits = [t for t in timers if label in t["label"].lower()
                or any(w in t["label"].lower().split() for w in label.split())]
        if not hits:
            names = ", ".join(t["label"].lower() or "unnamed" for t in timers)
            print(f"You don't have {'an' if label[0] in 'aeiou' else 'a'} {label} timer. Running: {names}.")
            return
        print(" ".join(say(t) for t in hits))
        return
    if len(timers) == 1:
        print(say(timers[0]))
        return
    parts = [say(t).rstrip(".").replace("Your timer", "An unnamed timer") for t in timers]
    print(f"You have {len(timers)} timers. " + ". ".join(parts) + ".")


if __name__ == "__main__":
    main()
