"""Momentum (QQQ/PSQ) cost capture, for the Dec 16 review. Research only: no Alpaca keys, never places orders.

1. Saves Yahoo 1 minute bars of QQQ and PSQ for each finished weekday of the last 7 days (Yahoo keeps them only a
   few days). Raw files are written once and never overwritten: <store>/momo_costs/raw/yahoo_1m/<SYM>_<date>.json.
2. Rebuilds the derived table: each momentum order of paper account 1 (data/fills.csv, strategy momo) against the
   price the strategy decided on, with a manifest. The derived files are regenerated on every run.

Decision price: close of the 5 minute bar that ends at the check (server/momentum.py check()), approximated by the
close of the 1 minute Yahoo bar that ends at the same time (consolidated tape; the bot used Alpaca IEX bars).
Sign: cost_bp > 0 = worse than the decision price (paid more on a buy, got less on a sell). Paper fills only.

Usage: python scripts/momo_costs.py <fills.csv> <store dir> [--today YYYY-MM-DD]
"""

import csv
import json
import os
import subprocess
import sys
import time
import urllib.request
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
SYMBOLS = ["QQQ", "PSQ"]
LOOKBACK_DAYS = 7
MIN_BARS = 300                 # a full session has ~390 one minute bars; fewer = holiday, half day or a bad answer
URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1m&period1={p1}&period2={p2}"
HEADER = ["order_id", "symbol", "side", "qty", "n_fills", "first_fill_utc", "last_fill_utc", "kind",
          "decision_bar_end_utc", "decision_price_ref", "fill_vwap", "cost_bp", "cost_usd"]


def raw_dir(store):
    return os.path.join(store, "momo_costs", "raw", "yahoo_1m")


def days_to_capture(today):
    """Finished weekdays in the last LOOKBACK_DAYS days, oldest first (today is never final yet)."""
    return [today - timedelta(days=k) for k in range(LOOKBACK_DAYS, 0, -1) if (today - timedelta(days=k)).weekday() < 5]


def fetch(sym, day, tries=3):
    p1 = int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())
    req = urllib.request.Request(URL.format(sym=sym, p1=p1, p2=p1 + 86400), headers={"User-Agent": "research-client"})
    for i in range(tries):
        try:
            return urllib.request.urlopen(req, timeout=30).read()
        except Exception as e:
            print(f"  {sym} {day}: try {i + 1} failed: {e}")
            time.sleep(10 * (i + 1))
    return None


def n_bars(raw):
    try:
        res = json.loads(raw)["chart"]["result"][0]
        return sum(c is not None for c in res["indicators"]["quote"][0]["close"])
    except Exception:
        return 0


def save_raw(store, sym, day, raw):
    """Writes a raw file once. Returns False if it already exists (never overwritten)."""
    path = os.path.join(raw_dir(store), f"{sym}_{day.isoformat()}.json")
    if os.path.exists(path):
        return False
    os.makedirs(raw_dir(store), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(raw)
    os.replace(tmp, path)
    return True


def capture(store, today, fetcher=fetch):
    saved = []
    for day in days_to_capture(today):
        for sym in SYMBOLS:
            if os.path.exists(os.path.join(raw_dir(store), f"{sym}_{day.isoformat()}.json")):
                continue
            raw = fetcher(sym, day)
            n = n_bars(raw) if raw else 0
            if n < MIN_BARS:
                print(f"  {sym} {day}: {n} bars, not saved (holiday, half day or a bad answer)")
                continue
            if save_raw(store, sym, day, raw):
                saved.append(f"{sym}_{day.isoformat()}")
    return saved


def load_bars(store, sym, day):
    path = os.path.join(raw_dir(store), f"{sym}_{day}.json")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        res = json.load(f)["chart"]["result"][0]
    ts, cl = res["timestamp"], res["indicators"]["quote"][0]["close"]
    return {datetime.fromtimestamp(t, timezone.utc): c for t, c in zip(ts, cl) if c is not None}


def read_fills(fills_path):
    """Through fills_io.load_fills (labels from orders.csv next to it) once that module exists on main (A 1.x);
    plain read before. Momentum symbols have a fixed owner, so both give the same rows here."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        import fills_io
        return fills_io.load_fills_file(fills_path)
    except ImportError:
        with open(fills_path) as f:
            return list(csv.DictReader(f))


def orders_from_fills(rows):
    orders = OrderedDict()
    for r in rows:
        if r.get("strategy") != "momo":
            continue
        o = orders.setdefault(r["order_id"], {"symbol": r["symbol"], "side": r["side"], "qty": 0.0, "value": 0.0,
                                             "first": r["time_utc"], "last": r["time_utc"], "n": 0})
        q, p = float(r["qty"]), float(r["price"])
        o["qty"] += q
        o["value"] += q * p
        o["n"] += 1
        o["first"], o["last"] = min(o["first"], r["time_utc"]), max(o["last"], r["time_utc"])
    return orders


def cost_rows(orders, bars_for):
    """bars_for(sym, 'YYYY-MM-DD') -> {utc minute: close} or None. One row per order; blank cost if no bars."""
    out = []
    for oid, o in orders.items():
        t_fill = datetime.fromisoformat(o["first"]).replace(tzinfo=timezone.utc)
        bar_end = t_fill.replace(second=0, microsecond=0)
        bar_end -= timedelta(minutes=bar_end.minute % 5)               # checks run 20 s to 4 min after a bar end
        et = bar_end.astimezone(ET)
        kind = "check" if et.minute in (5, 35) and (10, 5) <= (et.hour, et.minute) <= (15, 35) else "other"
        bars = bars_for(o["symbol"], t_fill.date().isoformat())
        ref = bars.get(bar_end - timedelta(minutes=1)) if bars else None
        avg = o["value"] / o["qty"]
        sign = 1 if o["side"] == "buy" else -1
        out.append([oid, o["symbol"], o["side"], round(o["qty"], 4), o["n"], o["first"], o["last"], kind,
                    bar_end.strftime("%Y-%m-%d %H:%M:%S"), round(ref, 4) if ref else "", round(avg, 4),
                    round(sign * (avg / ref - 1) * 1e4, 2) if ref else "",
                    round(sign * (avg - ref) * o["qty"], 2) if ref else ""])
    return out


def write_derived(store, fills_path, rows, code_sha, fills_sha=None):
    d = os.path.join(store, "momo_costs", "derived")
    os.makedirs(d, exist_ok=True)
    name = "momo_fills_vs_decision_paper1"
    with open(os.path.join(d, name + ".csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows)
    priced = [r for r in rows if r[11] != ""]
    manifest = {
        "type": "paper (paper account 1 fills); research derived file, regenerated each run",
        "repo": "joanchillon/alpaca-bot", "code_sha": code_sha, "fills_sha": fills_sha or code_sha,
        "fills": f"{fills_path}, strategy=momo",
        "orders": len(rows), "orders_with_reference": len(priced),
        "fill_range_utc": [min((r[5] for r in rows), default=None), max((r[6] for r in rows), default=None)],
        "reference": "close of the 1 min Yahoo bar ending at the 5 min decision bar end (proxy for the IEX bar the bot used)",
        "raw_files": sorted(os.listdir(raw_dir(store))) if os.path.isdir(raw_dir(store)) else [],
        "sign": "cost_bp > 0 = worse than the decision price",
        "kind": "check = a 10:05-15:35 ET momentum check; other = e.g. a closing sell, reference less meaningful",
    }
    with open(os.path.join(d, name + ".manifest.json"), "w") as f:
        json.dump(manifest, f, indent=1)
    return len(rows), len(priced)


def main(argv):
    fills_path, store = argv[0], argv[1]
    today = date.fromisoformat(argv[3]) if len(argv) > 3 and argv[2] == "--today" else datetime.now(ET).date()
    saved = capture(store, today)
    print(f"raw saved this run: {saved or 'none'}")
    orders = orders_from_fills(read_fills(fills_path))
    sha = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    n, priced = write_derived(store, fills_path, cost_rows(orders, lambda s, d: load_bars(store, s, d)), sha,
                              os.environ.get("FILLS_SHA"))
    print(f"derived: {n} momentum orders, {priced} with a reference price")


if __name__ == "__main__":
    main(sys.argv[1:])
