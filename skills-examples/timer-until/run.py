"""'Timer for 4' = a countdown TIMER (not an alarm) that ends at the next 4:00 (AM or PM, whichever comes first).
A bare number that isn't a clock time (e.g. 'timer for 90') falls back to that many minutes."""
import re
import sys
import time
from datetime import datetime, timedelta

from pathlib import Path  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))   # the Hey Claude folder (workspace\skills\<id>\run.py)
import clock  # noqa: E402


def main():
    text = (sys.argv[1] if len(sys.argv) > 1 else "").strip().lower()
    dry = "--dry" in sys.argv[2:]
    text = re.sub(r"^(?:the |about |around )", "", text)
    text = re.sub(r"(\d)([ap]\.?\s?m\b)", r"\1 \2", text)         # 4pm -> 4 pm
    hm = clock.parse_time(text)
    if hm is None:
        n = clock.parse_number(text) if re.fullmatch(r"[\w ]+", text) else None
        if not n or n <= 0:
            print(f"I couldn't tell what time '{text}' means.")
            sys.exit(1)
        seconds, until = n * 60, None
    else:
        now = datetime.now()
        end = datetime.fromtimestamp(clock._next_at(hm[0], hm[1], "once", now))
        seconds, until = (end - now).total_seconds(), clock.fmt_clock(*hm)
    if seconds < 1:
        print("That time is right now.")
        sys.exit(1)
    if not dry:
        clock.add_timer(seconds, f"Until {until}" if until else "")
    left = clock.fmt_duration(seconds)
    spoken = until
    if until:
        spoken = re.sub(r":00(?=\s*[AP]M)", "", until)  # "5:00 PM" -> "5 PM"
        spoken = re.sub(r":0(\d)", r" oh \1", spoken)  # "5:05 PM" -> "5 oh 5 PM"
    print(f"Timer set for {left}, until {spoken}." if until else f"Timer set for {left}.")


if __name__ == "__main__":
    main()
