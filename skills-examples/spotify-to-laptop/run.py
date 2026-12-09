import importlib.util, socket, sys, time
from pathlib import Path

p = Path(__file__).resolve().parent.parent / "spotify-play-by-name" / "run.py"
spec = importlib.util.spec_from_file_location("spb", p)
spb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(spb)

try:
    devs = spb.get("/me/player/devices").get("devices") or []
    host = socket.gethostname().lower()
    here = [d for d in devs if d.get("type") == "Computer" and d.get("name", "").lower() == host] \
        or [d for d in devs if d.get("type") == "Computer"]
    if not here:
        print("This laptop isn't showing up in Spotify. Is the app open?")
        sys.exit(1)
    d = here[0]
    code, data = spb.api("PUT", "/me/player", None, {"device_ids": [d["id"]], "play": True})
    if code == 404:
        time.sleep(1.0)
        code, data = spb.api("PUT", "/me/player", None, {"device_ids": [d["id"]], "play": True})
    if code >= 400:
        print(f"Spotify couldn't switch ({code}).")
        sys.exit(1)
    print("Spotify is now playing on this laptop.")
except spb.Fail as e:
    print(str(e))
    sys.exit(1)
