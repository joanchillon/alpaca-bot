"""The pause switch for the server: data/PAUSED.flag in the GitHub repo (set by the Pause switch workflow).
Paused = no new entries; exits and closing sells still happen. Checked at most every 5 minutes."""

import time

import requests

URL = "https://raw.githubusercontent.com/joanchillon/alpaca-bot/main/data/PAUSED.flag"
_cache = {"t": 0.0, "paused": False}


def paused():
    if time.time() - _cache["t"] > 300:
        try:
            r = requests.get(URL, timeout=10)
            _cache["paused"] = r.status_code == 200
        except Exception:
            pass                                # network trouble: keep the last answer
        _cache["t"] = time.time()
    return _cache["paused"]
