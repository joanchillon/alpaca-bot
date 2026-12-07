"""
Entry point on the Oracle server (run by systemd, restarted automatically).

- runs the day trader all day, every day
- keeps the machine busy for a few minutes each hour so Oracle doesn't mark it idle
- exits once a night so systemd restarts it and picks up new code from GitHub
"""

import os
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

from daytrader import DayTrader, log  # noqa: E402
from momentum import Momentum  # noqa: E402
from overnight import Overnight  # noqa: E402
from ibs import IBS  # noqa: E402
from extra import GapFade, LunchDip, PMBreakout, TrendDay  # noqa: E402
import orders  # noqa: E402
import settings as S  # noqa: E402
import switch  # noqa: E402
import lease  # noqa: E402

ET = ZoneInfo("America/New_York")


def keep_busy():
    """About 5 minutes of CPU work every hour (Oracle reclaims Always Free machines that look idle)."""
    while True:
        end = time.time() + 300
        x = 0
        while time.time() < end:
            x = (x * 1103515245 + 12345) % 2147483648
        time.sleep(3300)


NAME_MAX = 64          # watchlist name: Alpaca does not document a limit; kept short on purpose


def heartbeat_name(utc, ver, errs, rb, flags="", who=""):
    """'server 2026-12-07 15:10 UTC v1a2b3c4 RB2 L! @1a2b3c4d.f0e1 ERR momo'. RB<n>: rows the risk gate logged
    today (A 2.1b), only when there are any (RB-1: the log could not be read). flags: L?, L!, D! from the lease
    (A 2.3, log mode). who: '@install.process', dropped first if the name would be too long, so ERR keeps its room.
    Cut at the end, so RB and the flags are never lost."""
    head = f"server {utc:%Y-%m-%d %H:%M} UTC v{ver}"
    if rb:
        head += f" RB{rb}"
    if flags:
        head += f" {flags}"
    err = f" ERR {','.join(errs)}" if errs else ""
    if who and len(f"{head} {who}{err}") <= NAME_MAX:
        head += f" {who}"
    return (head + err)[:NAME_MAX]


def lease_flags(api, my_id, my_tag):
    """A 2.3 log mode: 'L?' / 'L!' from data/LEASE and 'D!' if another copy wrote the heartbeat. Never blocks."""
    text, age = switch.lease()
    flags = [lease.status(text, age, lease.role(), my_id)]
    try:
        current = next((w["name"] for w in api.watchlists() if w["name"].startswith("server ")), "")
        if lease.check_copy(current, my_tag):
            flags.append("D!")
    except Exception as e:
        log(f"lease copy check failed: {e}")
    flags = " ".join(f for f in flags if f)
    if flags:
        log(f"[lease] {flags} (log mode, nothing blocked)")
    return flags


def version():
    try:
        return subprocess.run(["git", "-C", os.path.dirname(HERE), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, timeout=30).stdout.strip()
    except Exception:
        return "?"


def code_changed():
    """True when GitHub has newer code than what's running (systemd restarts us and pulls it)."""
    try:
        root = os.path.dirname(HERE)
        run = lambda *a: subprocess.run(["git", "-C", root, *a], capture_output=True, text=True, timeout=60)
        if run("fetch", "-q", "origin").returncode != 0:
            return False
        diff = run("diff", "--name-only", "HEAD", "FETCH_HEAD").stdout.split()
        return any(not f.startswith(("data/", "results/")) for f in diff)
    except Exception:
        return False


def main():
    log("server started")
    if not os.environ.get("NO_KEEP_BUSY"):          # Oracle needs it (idle machines get reclaimed); GitHub does not
        threading.Thread(target=keep_busy, daemon=True).start()
    my_id = lease.install_id()
    my_tag = lease.tag(my_id)
    log(f"[lease] role {lease.role()}, installation {my_id or 'none'}, process tag {my_tag} (log mode)")
    trader = DayTrader()
    momo = Momentum(api=trader.api)
    night = Overnight(api=trader.api, busy=lambda: set(trader.plan))
    ibs = IBS(api=trader.api)
    extras = [("spym", Momentum(api=trader.api, symbol="SPY", inverse="SH", key="spym")),
              ("gap", GapFade(api=trader.api)), ("lunch", LunchDip(api=trader.api)), ("pmbo", PMBreakout(api=trader.api)),
              ("trend", TrendDay(api=trader.api))]
    extras = [(n, p) for n, p in extras if S.ALLOC.get(n, 0) > 0]      # only in the day trading account
    started = datetime.now(ET)
    last_beat = 0
    failed = {}                                   # part name -> last time it raised an error
    while True:
        now = datetime.now(ET)
        try:            # keep the pause read fresh (one git fetch per 5 min at most): a single failed fetch at
            switch.paused()     # the moment of an entry then does not count as paused (A 2.2)
        except Exception as e:
            log(f"pause check failed: {e}")
        if time.time() - last_beat > 600:
            # new code is loaded only in quiet hours: never during the trading day or around the close
            # (closing and opening orders), weekends any time
            quiet = now.weekday() >= 5 or now.time() < dtime(7, 50) or now.time() > dtime(16, 10)
            if quiet:
                if code_changed():
                    log("new code on GitHub, restarting to load it")
                    return 0
            try:
                recent = sorted(k for k, t in failed.items() if time.time() - t < 3600)
                flags = lease_flags(trader.api, my_id, my_tag)
                trader.api.heartbeat(heartbeat_name(datetime.utcnow(), version(), recent,
                                                    orders.server_blocks_today(), flags, my_tag))
                last_beat = time.time()
            except Exception as e:
                log(f"heartbeat failed: {e}")
        if now.hour == 2 and (now - started).total_seconds() > 3 * 3600:
            log("nightly restart to pick up new code")
            return 0
        waits = []
        for name, part in [("day", trader), ("momo", momo), ("overnight", night), ("ibs", ibs)] + extras:
            try:
                waits.append(part.step())
            except Exception:
                traceback.print_exc()
                failed[name] = time.time()
                waits.append(30)
        time.sleep(min(waits))


if __name__ == "__main__":
    sys.exit(main())
