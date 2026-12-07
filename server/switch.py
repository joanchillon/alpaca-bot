"""The pause switch for the server programs (account 1 on Oracle, account 2 in day2.yml). Fails closed (A 2.2).

The Pause switch workflow (pause.yml) writes data/PAUSE_STATE on main: "running" or "paused". This reads it from
GitHub through the local clone (git fetch, at most every 5 minutes), so it also works if the repo goes private
(the clone then needs a read only deploy key). server/main.py calls paused() on every loop, so the read stays
fresh and one failed fetch at entry time does not count as paused.

Not paused only when the file says exactly "running" and the last good read is under 15 minutes old. Anything else
(paused, empty, missing, a fetch error for over 15 minutes, never read) = paused. Paused stops new entries only;
exits and closing sells still happen.

The same fetch also reads data/LEASE (A 2.3, lease.py): lease() gives its last good content and age.
"""

import os
import subprocess
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FETCH_EVERY = 300           # seconds between reads
STALE_AFTER = 900           # a last good read older than this counts as paused
_cache = {"t": 0.0, "good_t": 0.0, "state": None, "paused": True, "why": None}


def _log(msg):
    print(datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), "[pause]", msg, flush=True)


def read_remote():
    """Content of data/PAUSE_STATE on GitHub's main, or None if it cannot be read."""
    run = lambda *a: subprocess.run(["git", "-C", ROOT, *a], capture_output=True, text=True, timeout=60)
    try:
        if run("fetch", "-q", "origin", "main").returncode != 0:      # no --depth: keep the server clone whole
            return None
        if run("cat-file", "-e", "FETCH_HEAD:data/PAUSED.flag").returncode == 0:
            return "PAUSED.flag on main"                               # the old switch still pauses during the move
        r = run("show", "FETCH_HEAD:data/PAUSE_STATE")
        return r.stdout if r.returncode == 0 else ""                   # missing on main = "" = paused
    except Exception:
        return None


def read_lease_remote():
    """Content of data/LEASE in the commit just fetched (no new fetch), or None if it cannot be read."""
    try:
        r = subprocess.run(["git", "-C", ROOT, "show", "FETCH_HEAD:data/LEASE"], capture_output=True, text=True,
                           timeout=60)
        return r.stdout if r.returncode == 0 else None
    except Exception:
        return None


def lease(now=None):
    """(last good data/LEASE content, its age in seconds); (None, None) if never read. Refreshed by paused()."""
    now = time.time() if now is None else now
    t = _cache.get("lease_t")
    return (_cache.get("lease"), now - t) if t else (None, None)


def decide(state, good_age):
    """(paused, reason) from the last good file content and its age in seconds (None = never read)."""
    if good_age is None:
        return True, "pause state never read"
    if good_age > STALE_AFTER:
        return True, f"pause state not read for {int(good_age // 60)} min"
    if (state or "").strip() != "running":
        return True, f"pause state is {(state or '').strip()!r}"
    return False, "running"


def paused(now=None):
    now = time.time() if now is None else now
    if not _cache["t"] or now - _cache["t"] >= FETCH_EVERY:
        _cache["t"] = now
        content = read_remote()
        if content is not None:
            _cache["state"], _cache["good_t"] = content, now
            text = read_lease_remote()                     # A 2.3: same fetch, log only
            if text is not None:
                _cache["lease"], _cache["lease_t"] = text, now
    age = None if not _cache["good_t"] else now - _cache["good_t"]
    p, why = decide(_cache["state"], age)
    key = "stale" if why.startswith("pause state not read for") else why      # log once per change, not per minute
    if key != _cache["why"]:
        _log(("PAUSED: " if p else "not paused: ") + why)
        _cache["why"] = key
    _cache["paused"] = p
    return p
