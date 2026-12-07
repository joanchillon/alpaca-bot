"""Lease: only one copy of each program may trade an account (A 2.3). This is PR 1, LOG MODE: nothing is blocked.

data/LEASE on main names, for each role, the installation allowed to trade:
    server-main=<install id>     the Oracle server of account 1 ("pending" until Joan moves it with lease.yml)
    server-day2=github-actions   account 2's program, run by day2.yml
    bot-main=github-actions      bot.py, run by bot.yml
The server reads it in the same `git fetch` as the pause (switch.py).

Installation id: random, made the first time the server starts and kept outside the repo clone
(~/.alpaca-install-id), so a new VM gets a new id even with the same name. On GitHub Actions the runner is new each
run: its id is "github-actions". Process id: random, new each start.

Detector (D): the heartbeat carries "@<install>.<process>". Before writing it again, the program reads the
heartbeat back: if it holds another process id, another copy wrote it after this one did, so two copies are alive.

Log mode: the heartbeat shows L? (lease unreadable or old), L! (lease names another installation) or D! (second copy
seen); health.py opens an issue for L! and D!. "pending" shows nothing: no holder chosen yet. Blocking is PR 2.
The heartbeat name has room for 64 characters: when RB, the flags and ERR fill it, the tag is left out of that beat
(main.heartbeat_name) and the detector skips it. Account 2 has no health check reading its heartbeat yet.
"""

import os
import secrets

ROLES = ("server-main", "server-day2", "bot-main")
GITHUB = "github-actions"
PENDING = "pending"
ID_FILE = os.path.expanduser(os.environ.get("ALPACA_INSTALL_ID_FILE", "~/.alpaca-install-id"))
STALE_AFTER = 900           # same as the pause: a lease read older than 15 minutes is not trusted

_proc = secrets.token_hex(2)            # this process, new at each start
_seen = {"dup": False, "wrote": None}   # D! stays on until the process restarts (nightly)


def on_github():
    return os.environ.get("GITHUB_ACTIONS") == "true"


def role():
    """server-day2 when the server program runs in day2.yml (GitHub Actions), server-main on Oracle."""
    return "server-day2" if on_github() else "server-main"


def install_id(path=None):
    """This installation's id: "github-actions" on Actions; otherwise read, or made once, outside the repo clone.
    None if it cannot be read or written (PR 2 will not trade then)."""
    if on_github():
        return GITHUB
    path = path or ID_FILE
    try:
        if os.path.exists(path):
            v = open(path, encoding="utf-8").read().strip()
            return v if len(v) == 8 and all(c in "0123456789abcdef" for c in v) else None
        v = secrets.token_hex(4)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(v + "\n")
        os.replace(tmp, path)
        return v
    except Exception:
        return None


def parse(text):
    """'server-main=1a2b3c4d\\n...' -> {role: holder}. Comments (#) and blank lines are ignored."""
    out = {}
    for line in (text or "").splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            k, v = (x.strip() for x in line.split("=", 1))
            if k in ROLES and v:
                out[k] = v
    return out


def status(text, age, my_role, my_id):
    """'' = holder, or no holder chosen yet ("pending"); 'L?' = lease unreadable, missing or old;
    'L!' = the lease names another installation (or this one has no id)."""
    if text is None or age is None or age > STALE_AFTER:
        return "L?"
    holder = parse(text).get(my_role)
    if holder is None:
        return "L?"
    if holder == PENDING:
        return ""
    return "" if my_id and holder == my_id else "L!"


def tag(my_id):
    """'@1a2b3c4d.f0e1' (or '@gh.f0e1' on Actions): who wrote the heartbeat."""
    return f"@{'gh' if my_id == GITHUB else (my_id or 'none')}.{_proc}"


def writer_of(name):
    """The '@install.process' tag in a heartbeat name, or None."""
    for p in (name or "").split():
        if p.startswith("@") and "." in p:
            return p
    return None


def check_copy(current_name, my_tag):
    """Detector D, called just before writing the heartbeat with what is there now. True once another process wrote
    it after this one did (only after this process has written once: at start the old name is from the copy before)."""
    if _seen["wrote"] is not None:
        other = writer_of(current_name)
        if other is not None and other != my_tag:
            _seen["dup"] = True
    _seen["wrote"] = my_tag
    return _seen["dup"]
