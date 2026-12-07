"""The one door for orders: the GitHub bot (A 2.1a, submit/close) and the server programs (A 2.1b,
server_submit/server_close; account 1 on Oracle and account 2 in day2.yml). Only this module (and alpaca_api.py
itself) may call submit_order or close_position; tests/test_risk.py checks that in the code.

ENFORCE = False (this PR): every order goes out exactly as before; an order the gate would have blocked is written to
data/risk_log.csv as "would_risk_block" with the reasons, and so is an error of the gate itself. Turning ENFORCE on
is A 2.1c, after the Dec 16 review and at least 3 market days without unexpected rows, with Joan's approval.

The server writes its rows to logs/risk_log_server.csv (git-ignored: a file in data/ on the server would stop the
git pull that loads new code) and to its own log (journal on Oracle, the run log in day2.yml).
"""

import csv
import os
import time
from datetime import datetime, timezone

import risk

ENFORCE = False
SERVER_LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
LOG_HEADER = ["time_utc", "mode", "strategy", "symbol", "side", "qty", "cost", "reasons"]


class RiskBlocked(Exception):
    pass


RUN_ROWS = []          # (strategy, symbol, reasons) logged by the bot in this run; bot.py reads it at the end


def _log(ctx, mode, strategy, order, cost, why):
    RUN_ROWS.append((strategy, order.get("symbol"), list(why)))
    _write(getattr(ctx, "data_dir", None), "risk_log.csv", getattr(ctx, "now", None), mode, strategy, order, cost, why)


def _write(data_dir, name, now, mode, strategy, order, cost, why):
    """Never raises: in log mode, a failure to write the log must not stop the order."""
    print(f"RISK {mode}: [{strategy}] {order.get('side')} {order.get('symbol')}: {'; '.join(why)}", flush=True)
    if not data_dir:
        return
    try:
        now = now or datetime.now(timezone.utc)
        os.makedirs(data_dir, exist_ok=True)
        path = os.path.join(data_dir, name)
        new = not os.path.exists(path)
        with open(path, "a", newline="") as f:                     # append only
            w = csv.writer(f)
            if new:
                w.writerow(LOG_HEADER)
            w.writerow([now.strftime("%Y-%m-%d %H:%M:%S"), mode, strategy, order.get("symbol"), order.get("side"),
                        order.get("qty") or order.get("notional") or "", round(cost, 2), "; ".join(why)])
    except Exception as e:
        print(f"RISK log write failed: {e}")


def _context(ctx):
    started = getattr(ctx, "risk_started", None)
    if started is None:
        return None
    return {"equity": ctx.equity, "cash_left": ctx.cash, "paused": ctx.paused,
            "live": os.environ.get("LIVE", "").lower() == "true", "age": time.monotonic() - started}


def _check(ctx, strategy, order, est_price=0.0, collateral=0.0):
    """Runs the gate. Log mode: never stops an order, whatever fails in here. Enforce mode: raises RiskBlocked
    (fails closed)."""
    cost = 0.0
    try:
        cost = risk.cost_of(order, est_price, collateral)
        sym = order["symbol"].replace("/", "")
        held = float(((getattr(ctx, "positions", None) or {}).get(sym) or {}).get("qty") or 0)
        why = risk.reasons(order, _context(ctx), strategy, cost, held)
    except Exception as e:                                         # the gate itself failed
        why = [f"risk gate error: {e}"]
    if why:
        _log(ctx, "blocked" if ENFORCE else "would_risk_block", strategy, order, cost, why)
        if ENFORCE:
            raise RiskBlocked("; ".join(why))


def submit(ctx, strategy, order, est_price=0.0, collateral=0.0):
    _check(ctx, strategy, order, est_price, collateral)
    return ctx.api.submit_order(**order)


def close(ctx, strategy, symbol):
    """close_position only reduces, so it is never blocked; it goes through here so every order path is one."""
    return ctx.api.close_position(symbol)


# ---------------------------------------------------------------- server programs (A 2.1b)

def _profile():
    return os.environ.get("BOT_PROFILE") or "main"


def _check_server(api, strategy, order, est_price=0.0, collateral=0.0):
    """Same rules as the bot, with a context read from the broker at the moment of the order (so it is never stale):
    positions first (an exit needs nothing else), then the account and the pause. Money left = buying power, which
    is what the server programs already size against (account 2 trades up to 2x during the day)."""
    cost = 0.0
    try:
        cost = risk.cost_of(order, est_price, collateral)
        sym = order["symbol"].replace("/", "")
        held = sum(float(p.get("qty") or 0) for p in api.positions() if p.get("symbol") == sym)
        if risk.reduces(order, held):
            return
        import switch                          # server/switch.py: the server programs have server/ on sys.path
        acct = api.account()
        ctx = {"equity": float(acct["equity"]), "cash_left": float(acct.get("buying_power") or acct["cash"]),
               "paused": switch.paused(), "live": os.environ.get("LIVE", "").lower() == "true", "age": 0.0}
        why = risk.reasons(order, ctx, strategy, cost, held)
    except Exception as e:                                         # the gate itself failed
        why = [f"risk gate error: {e}"]
    if why:
        _write(SERVER_LOG_DIR, "risk_log_server.csv", None, "blocked" if ENFORCE else "would_risk_block",
               f"{_profile()}/{strategy}", order, cost, why)
        if ENFORCE:
            raise RiskBlocked("; ".join(why))


def server_submit(api, strategy, order, est_price=0.0):
    """The server programs' door. order: the submit_order keyword arguments (oto legs included). est_price: the
    price the program sized with."""
    _check_server(api, strategy, order, est_price)
    return api.submit_order(**order)


def server_close(api, strategy, symbol):
    """close_position only reduces, so it is never blocked."""
    return api.close_position(symbol)


def server_blocks_today(today_et=None):
    """Rows the server's gate wrote today (New York date): would-be blocks and gate errors. The heartbeat carries
    the number (" RB<n>") so the GitHub bot can see it without keys on the server. Never raises: -1 if unreadable."""
    try:
        from zoneinfo import ZoneInfo
        et = ZoneInfo("America/New_York")
        today_et = today_et or datetime.now(et).date()
        path = os.path.join(SERVER_LOG_DIR, "risk_log_server.csv")
        if not os.path.exists(path):
            return 0
        n = 0
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                t = datetime.strptime(r["time_utc"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                n += t.astimezone(et).date() == today_et
        return n
    except Exception:
        return -1
