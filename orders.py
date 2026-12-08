"""The one door for orders: the GitHub bot (A 2.1a, submit/close) and the server programs (A 2.1b,
server_submit/server_close; account 1 on Oracle and account 2 in day2.yml). Only this module (and alpaca_api.py
itself) may call submit_order or close_position; tests/test_risk.py checks that in the code.

ENFORCE = False (this PR): every order goes out exactly as before; an order the gate would have blocked is written to
data/risk_log.csv as "would_risk_block" with the reasons, and so is an error of the gate itself. Turning ENFORCE on
is A 2.1c, after the Dec 16 review and at least 3 market days without unexpected rows, with Joan's approval.

The server writes its rows to logs/risk_log_server.csv (git-ignored: a file in data/ on the server would stop the
git pull that loads new code) and to its own log (journal on Oracle, the run log in day2.yml).

Decision log (A 2.1s PR 1): every order that passes the gate gets one row, written in a `finally`, so an order that
timed out or failed has its row too (status timeout / error, for the reconciliation of A 2.3). The row holds the
price the program decided with, how old that price was (est_price_ts) or where it came from (est_src), the
client_order_id (the key: no Alpaca ids, account 2's log goes into a public artifact) and how long the call took.
A 408 or 5xx answer counts as a timeout too (the order may exist). A blocked order (RiskBlocked) has no row: it is in the risk log. Writing never raises and never delays a retry.
Bot: data/decisions.csv (append only, raw). Server: logs/decisions_server.csv (git-ignored, like the risk log).
scripts/slippage.py reads it for slip_decision_bp.
"""

import csv
import os
import time
from datetime import datetime, timezone

import requests

import risk

ENFORCE = False
SERVER_LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
LOG_HEADER = ["time_utc", "mode", "strategy", "symbol", "side", "qty", "cost", "reasons"]
DECISION_HEADER = ["time_utc", "profile", "strategy", "symbol", "side", "type", "time_in_force", "qty", "notional",
                   "limit_price", "stop_price", "est_price", "est_price_ts", "est_src", "client_order_id", "status",
                   "latency_ms", "error"]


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


def _est(api, order, est_price):
    """(est_price_ts, est_src) for the price the program decided with."""
    if not est_price:
        return "", "none"
    for k in ("stop_price", "limit_price"):
        try:
            if order.get(k) and abs(float(order[k]) - est_price) < 1e-9:
                return "", k                        # the order's own trigger / limit, not a market price
        except (TypeError, ValueError):
            pass
    trade = (getattr(api, "last_trades", None) or {}).get(str(order.get("symbol", "")))
    if isinstance(trade, tuple) and trade[0] == est_price:
        return trade[1] or "", "latest_trade"
    return "", "program"                            # e.g. a bar close: its age is not known here


def _decide(data_dir, name, api, strategy, order, est_price, call):
    """Sends the order with `call` and writes its decision row whatever happens (finally). Returns call()'s result
    and re-raises its exception unchanged."""
    t0, status, err, res = time.monotonic(), "error", "", None
    try:
        res = call()
        status = str((res or {}).get("status", "")) or "sent"
        return res
    except (requests.Timeout, requests.ConnectionError) as e:
        status, err = "timeout", str(e)[:200]
        raise
    except Exception as e:
        # 408 or 5xx on a send: Alpaca may have created the order all the same, so it is as doubtful as a timeout
        # (A 2.3 reconciles both). Another 4xx is a plain refusal.
        code = getattr(e, "status", None)
        if isinstance(code, int) and (code == 408 or code >= 500):
            status = "timeout"
        err = str(e)[:200]
        raise
    finally:
        _write_decision(data_dir, name, api, strategy, order, est_price, status, err,
                        round((time.monotonic() - t0) * 1000), res)


def _write_decision(data_dir, name, api, strategy, order, est_price, status, err, latency_ms, res):
    """Never raises."""
    try:
        if not data_dir:
            return
        ts, src = _est(api, order, est_price)
        os.makedirs(data_dir, exist_ok=True)
        path = os.path.join(data_dir, name)
        new = not os.path.exists(path)
        with open(path, "a", newline="") as f:                     # append only
            w = csv.writer(f)
            if new:
                w.writerow(DECISION_HEADER)
            w.writerow([datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:23], _profile(), strategy,
                        order.get("symbol"), order.get("side") or "close", order.get("type", ""),
                        order.get("time_in_force", ""), order.get("qty", ""), order.get("notional", ""),
                        order.get("limit_price", ""), order.get("stop_price", ""), est_price or "", ts, src,
                        order.get("client_order_id") or (res or {}).get("client_order_id", ""), status, latency_ms,
                        err])
    except Exception as e:
        print(f"decision log write failed: {e}")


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
    return _decide(getattr(ctx, "data_dir", None), "decisions.csv", ctx.api, strategy, order, est_price,
                   lambda: ctx.api.submit_order(**order))


def close(ctx, strategy, symbol):
    """close_position only reduces, so it is never blocked; it goes through here so every order path is one."""
    return _decide(getattr(ctx, "data_dir", None), "decisions.csv", ctx.api, strategy, {"symbol": symbol}, 0.0,
                   lambda: ctx.api.close_position(symbol))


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
    return _decide(SERVER_LOG_DIR, "decisions_server.csv", api, strategy,
                   order, est_price, lambda: api.submit_order(**order))


def server_close(api, strategy, symbol):
    """close_position only reduces, so it is never blocked."""
    return _decide(SERVER_LOG_DIR, "decisions_server.csv", api, strategy, {"symbol": symbol}, 0.0,
                   lambda: api.close_position(symbol))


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
