"""Execution cost report (A 2.1s, programme S-OPT). Read only: GET orders and quotes, never an order.

For every filled order of one account (the bot's and the server's alike: it reads the orders at Alpaca, so it needs
nothing from the server), it compares the fill with the market at two moments:

    submit: the last quote at or before the order's submitted_at (5 s window; never a later quote: no look-ahead)
    fill:   the last quote at or before its filled_at

    half_spread_submit_bp   (ask - bid) / 2 / mid at submit                 the quoted cost of crossing the spread
    exec_vs_mid_fill_bp     sign * (fill price - mid at fill) / mid         what the fill itself paid
    drift_bp                sign * (mid at fill - mid at submit) / mid      how the market moved while we waited
    slip_arrival_bp         exec_vs_mid_fill_bp + drift_bp, i.e. fill price against the mid at submit
    slip_decision_bp        fill price against the price the program decided with (data/decisions.csv, A 2.1s PR 1;
                            empty until that file exists)
    sign: +1 buy, -1 sell, so a positive number is always a cost.

Auction orders (time_in_force cls / opg, IBS) are measured against the day's close / open from the SIP daily bar
(its "c" is the last consolidated trade, nearly always the official close): ref_type close / open. Options have no quotes here (no OPRA feed): ref_type none.

PAPER: every number here comes from paper fills, which Alpaca simulates. They are a bound and a bug detector, NOT the
cost a live account would pay. The useful cost for the Dec 16 review is the quoted half spread (SIP = national best
bid/offer; IEX only an upper bound, labelled in `feed`) plus the measured drift.

Only orders filled more than 16 minutes ago are measured (the free plan's SIP limit); newer ones wait for the next
run. Newest first, within a time budget; with a previous report (account 1, data/) only new orders are fetched.

Paced: at most one request a second. Account 1's keys are also the server's (alpaca-day sends orders with them) and
Alpaca's 200 requests/minute limit is per key, so a burst here must never earn a server order a 429.

    python scripts/slippage.py <out_dir> [--since YYYY-MM-DD] [--no-ids] [--budget SECONDS] [--decisions CSV]

--decisions: the decision log to read (default <out_dir>/decisions.csv; account 2: logs/decisions_server.csv).

Writes <out_dir>/slippage.csv (one row per order) and <out_dir>/slippage_summary.csv (per strategy and reference),
both derived and rewritten whole (atomically). --no-ids leaves out order ids: account 2's artifact is public.
"""

import argparse
import csv
import os
import statistics
import sys
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from alpaca_api import Alpaca, AlpacaError, parse_time  # noqa: E402
from day2_export import all_orders  # noqa: E402

# No price columns (fill_price, mid_submit, mid_fill, est_price; DECISIONS #36): quotes are Alpaca market data, which
# may not be redistributed, and data/ is committed to a public repo. Only the derived costs in basis points are kept.
# measure() still computes them in memory; the writer drops every key not listed here.
COLS = ["order_id", "submitted_utc", "filled_utc", "strategy", "symbol", "asset_class", "side", "type",
        "time_in_force", "filled_qty", "ref_type", "feed", "half_spread_submit_bp", "exec_vs_mid_fill_bp",
        "drift_bp", "slip_arrival_bp", "fill_latency_s", "slip_decision_bp", "label"]
SUMMARY_COLS = ["strategy", "ref_type", "feed", "n", "median_half_spread_submit_bp", "median_exec_vs_mid_fill_bp",
                "median_drift_bp", "median_slip_arrival_bp", "mean_slip_arrival_bp", "p90_slip_arrival_bp",
                "median_slip_decision_bp", "median_fill_latency_s", "label"]
SIP_DELAY = timedelta(minutes=16)
WINDOW_S = 5
MIN_GAP_S = 1.0                    # seconds between two requests


class Paced:
    """Wraps the API so two calls are always at least MIN_GAP_S apart."""

    def __init__(self, api, clock=time.monotonic, sleep=time.sleep, gap=MIN_GAP_S):
        self._api, self._clock, self._sleep, self._gap, self._last = api, clock, sleep, gap, None

    def __getattr__(self, name):
        f = getattr(self._api, name)
        if not callable(f):
            return f

        def paced(*a, **kw):
            if self._last is not None:
                wait = self._gap - (self._clock() - self._last)
                if wait > 0:
                    self._sleep(wait)
            try:
                return f(*a, **kw)
            finally:
                self._last = self._clock()
        return paced


def bp(x, ref):
    return round(x / ref * 1e4, 3)


def mid_and_half(q):
    bid, ask = float(q.get("bp") or 0), float(q.get("ap") or 0)
    if bid <= 0 or ask <= 0 or ask < bid:
        return None, None
    mid = (bid + ask) / 2
    return mid, bp((ask - bid) / 2, mid)


def read_decisions(path):
    """client_order_id -> est_price from the decision log (A 2.1s PR 1). Empty when the file is not there yet."""
    out = {}
    if os.path.exists(path):
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                try:
                    if r.get("client_order_id") and float(r.get("est_price") or 0) > 0:
                        out[r["client_order_id"]] = float(r["est_price"])
                except ValueError:
                    pass
    return out


def quotes(api, symbol, crypto, t):
    """(quote, feed): SIP first for stocks, IEX only if SIP is refused (403). Any other error (429, 5xx) skips the
    order, which is measured again next run."""
    if crypto:
        return api.quote_before(symbol, True, t, WINDOW_S), "crypto"
    try:
        return api.quote_before(symbol, False, t, WINDOW_S, feed="sip"), "sip"
    except AlpacaError as e:
        if e.status != 403:
            raise
        return api.quote_before(symbol, False, t, WINDOW_S, feed="iex"), "iex"


def auction_ref(api, symbol, day, which):
    """The day's official close or open from the SIP daily bar (IEX if SIP is refused). (price, feed)."""
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    for feed in ("sip", "iex"):
        try:
            bars = api.stock_bars([symbol], "1Day", start, start + timedelta(days=1), feed=feed).get(symbol) or []
            if bars:
                return float(bars[0]["c" if which == "close" else "o"]), feed
            return None, feed
        except AlpacaError as e:
            if e.status != 403 or feed == "iex":
                raise
    return None, ""


def measure(api, o, decisions):
    """One report row for a filled order."""
    sign = 1 if o["side"] == "buy" else -1
    fill = float(o["filled_avg_price"])
    sub, filled = parse_time(o["submitted_at"]), parse_time(o["filled_at"])
    cid = str(o.get("client_order_id") or "")
    row = {"order_id": o["id"], "submitted_utc": sub.strftime("%Y-%m-%d %H:%M:%S.%f")[:23],
           "filled_utc": filled.strftime("%Y-%m-%d %H:%M:%S.%f")[:23], "strategy": cid.split("-")[0] or "manual",
           "symbol": o["symbol"], "asset_class": o.get("asset_class", ""), "side": o["side"], "type": o.get("type", ""),
           "time_in_force": o.get("time_in_force", ""), "filled_qty": o.get("filled_qty", ""), "fill_price": fill,
           "fill_latency_s": round((filled - sub).total_seconds(), 3), "label": "paper"}
    est = decisions.get(cid)
    if est:
        row.update(est_price=est, slip_decision_bp=bp(sign * (fill - est), est))
    tif = o.get("time_in_force")
    if row["asset_class"] == "us_option":
        row["ref_type"] = "none"
    elif tif in ("cls", "opg"):
        which = "close" if tif == "cls" else "open"
        ref, feed = auction_ref(api, o["symbol"], filled, which)
        row.update(ref_type=which, feed=feed)
        if ref:
            row["slip_arrival_bp"] = bp(sign * (fill - ref), ref)
    else:
        crypto = row["asset_class"] == "crypto"
        q0, feed = quotes(api, o["symbol"], crypto, sub)
        q1, feed1 = quotes(api, o["symbol"], crypto, filled)
        row.update(ref_type="arrival", feed=feed if feed == feed1 else f"{feed}/{feed1}")
        m0, half = mid_and_half(q0) if q0 else (None, None)
        m1, _ = mid_and_half(q1) if q1 else (None, None)
        if m0:
            row.update(mid_submit=round(m0, 6), half_spread_submit_bp=half, slip_arrival_bp=bp(sign * (fill - m0), m0))
        if m1:
            row.update(mid_fill=round(m1, 6), exec_vs_mid_fill_bp=bp(sign * (fill - m1), m1))
        if m0 and m1:
            row["drift_bp"] = bp(sign * (m1 - m0), m0)
    return row


def _num(rows, col):
    out = []
    for r in rows:
        try:
            out.append(float(r[col]))
        except (KeyError, TypeError, ValueError):
            pass
    return out


def _med(xs):
    return round(statistics.median(xs), 3) if xs else ""


def summary(rows):
    groups = {}
    for r in rows:
        groups.setdefault((r["strategy"], r.get("ref_type", ""), r.get("feed", "")), []).append(r)
    out = []
    for (strategy, ref_type, feed), g in sorted(groups.items()):
        slip = sorted(_num(g, "slip_arrival_bp"))
        out.append({"strategy": strategy, "ref_type": ref_type, "feed": feed, "n": len(g),
                    "median_half_spread_submit_bp": _med(_num(g, "half_spread_submit_bp")),
                    "median_exec_vs_mid_fill_bp": _med(_num(g, "exec_vs_mid_fill_bp")),
                    "median_drift_bp": _med(_num(g, "drift_bp")),
                    "median_slip_arrival_bp": _med(slip),
                    "mean_slip_arrival_bp": round(statistics.fmean(slip), 3) if slip else "",
                    "p90_slip_arrival_bp": round(slip[min(len(slip) - 1, int(0.9 * len(slip)))], 3) if slip else "",
                    "median_slip_decision_bp": _med(_num(g, "slip_decision_bp")),
                    "median_fill_latency_s": _med(_num(g, "fill_latency_s")),
                    "label": "paper (simulated fills: a bound, not the live cost; iex spread = upper bound)"})
    return out


def write_atomic(path, cols, rows):
    tmp = path + ".tmp"
    with open(tmp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def read_previous(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        return [r for r in csv.DictReader(f) if r.get("order_id")]


def main(out_dir, since, ids=True, budget=90.0, api=None, now=None, clock=time.monotonic, sleep=time.sleep,
         decisions_path=None):
    api = Paced(api or Alpaca(), clock, sleep)
    now = now or datetime.now(timezone.utc)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "slippage.csv")
    previous = read_previous(path) if ids else []
    done = {r["order_id"] for r in previous}
    decisions = read_decisions(decisions_path or os.path.join(out_dir, "decisions.csv"))
    orders = [o for o in all_orders(api, datetime.fromisoformat(since).replace(tzinfo=timezone.utc))
              if float(o.get("filled_qty") or 0) > 0 and o.get("filled_avg_price") and o.get("filled_at")
              and o.get("submitted_at") and o["id"] not in done
              and parse_time(o["filled_at"]) <= now - SIP_DELAY]
    orders.sort(key=lambda o: o["filled_at"], reverse=True)          # newest first
    start, rows, failed = clock(), [], 0
    for o in orders:
        if clock() - start > budget:
            break
        try:
            rows.append(measure(api, o, decisions))
        except Exception as e:                                       # one bad order never stops the report
            failed += 1
            print(f"slippage: {o.get('symbol')} skipped: {e}")
    rows = sorted(previous + rows, key=lambda r: r["submitted_utc"])
    cols = COLS if ids else [c for c in COLS if c != "order_id"]
    write_atomic(path, cols, rows)
    write_atomic(os.path.join(out_dir, "slippage_summary.csv"), SUMMARY_COLS, summary(rows))
    left = len(orders) - (len(rows) - len(previous)) - failed
    print(f"slippage report: {len(rows)} orders ({len(rows) - len(previous)} new, {failed} failed, {left} left for "
          f"the next run) -> {out_dir}")
    return rows


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("out_dir")
    a.add_argument("--since", default="2026-12-01")
    a.add_argument("--no-ids", action="store_true")
    a.add_argument("--budget", type=float, default=90.0)
    a.add_argument("--decisions", default=None)
    args = a.parse_args()
    main(args.out_dir, args.since, ids=not args.no_ids, budget=args.budget, decisions_path=args.decisions)
