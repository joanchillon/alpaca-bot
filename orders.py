"""The one door for orders from the GitHub bot (A 2.1a). Only this module (and alpaca_api.py itself) may call
submit_order or close_position; tests/test_risk.py checks that in the code.

ENFORCE = False (this PR): every order goes out exactly as before; an order the gate would have blocked is written to
data/risk_log.csv as "would_risk_block" with the reasons, and so is an error of the gate itself. Turning ENFORCE on
is A 2.1c, after the Dec 16 review and at least 3 market days without unexpected rows, with Joan's approval.
"""

import csv
import os
import time

import risk

ENFORCE = False
LOG_HEADER = ["time_utc", "mode", "strategy", "symbol", "side", "qty", "cost", "reasons"]


class RiskBlocked(Exception):
    pass


def _log(ctx, mode, strategy, order, cost, why):
    """Never raises: in log mode, a failure to write the log must not stop the order."""
    print(f"RISK {mode}: [{strategy}] {order.get('side')} {order.get('symbol')}: {'; '.join(why)}")
    data_dir = getattr(ctx, "data_dir", None)
    if not data_dir:
        return
    try:
        path = os.path.join(data_dir, "risk_log.csv")
        new = not os.path.exists(path)
        with open(path, "a", newline="") as f:                     # append only
            w = csv.writer(f)
            if new:
                w.writerow(LOG_HEADER)
            w.writerow([ctx.now.strftime("%Y-%m-%d %H:%M:%S"), mode, strategy, order.get("symbol"), order.get("side"),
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
