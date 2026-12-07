"""Exports account 2's fills and daily equity (paper, BOT_PROFILE=day2) for reporting. Read only.

Account 2 runs in day2.yml on a runner that is thrown away, and it writes nothing to the repo, so its results are
only at Alpaca. This reads them (GET only: FILL activities, closed orders, portfolio history) and writes CSVs into
an output folder that the workflow keeps as an artifact. It never places, changes or cancels anything and never
writes to data/.

    python scripts/day2_export.py export [since YYYY-MM-DD]

Output:
    fills.csv         one row per fill: time_utc, strategy (from the order's client_order_id), symbol, side, qty,
                      price, value. Nothing else: the repo is public and anyone signed in to GitHub can download
                      its artifacts, so no account, order or fill ids (each export holds every fill since START,
                      so the latest one is enough and ids are not needed to join exports)
    equity_daily.csv  date, equity, profit_loss, profit_loss_pct (Alpaca's own daily account history)
"""

import csv
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from alpaca_api import Alpaca  # noqa: E402

START = "2026-12-03"                       # account 2's paper test started on Dec 3
FILL_COLS = ["time_utc", "strategy", "symbol", "side", "qty", "price", "value"]
EQUITY_COLS = ["date", "equity", "profit_loss", "profit_loss_pct"]


def all_orders(api, since):
    """Every closed order since `since`, following the pages (500 a page, oldest first).

    Alpaca's `after` is exclusive and goes to the second, so each next page starts 1 s before the last order seen
    and the repeats are dropped by id: orders that share that second are not lost. The loop ends on a short raw
    page, or on a page with nothing new (more than 500 orders in one second; never expected here)."""
    out, after, seen = [], since, set()
    while True:
        raw = api.orders(status="closed", after=after, limit=500, nested=False)
        page = [o for o in raw if o["id"] not in seen]
        out += page
        seen |= {o["id"] for o in page}
        if len(raw) < 500 or not page:
            return out
        after = datetime.fromisoformat(raw[-1]["submitted_at"].replace("Z", "+00:00")) - timedelta(seconds=1)


def fill_rows(fills, orders):
    strategy = {o["id"]: str(o.get("client_order_id") or "").split("-")[0] or "manual" for o in orders}
    rows = []
    for f in fills:
        qty, price = float(f["qty"]), float(f["price"])
        rows.append({"time_utc": str(f["transaction_time"])[:19].replace("T", " "),
                     "strategy": strategy.get(f.get("order_id"), "unknown"), "symbol": f["symbol"],
                     "side": f["side"], "qty": f["qty"], "price": f["price"], "value": round(qty * price, 2)})
    return rows


def equity_rows(history):
    rows = []
    for t, eq, pl, plp in zip(history.get("timestamp") or [], history.get("equity") or [],
                              history.get("profit_loss") or [], history.get("profit_loss_pct") or []):
        if eq is None:
            continue
        rows.append({"date": datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d"), "equity": eq,
                     "profit_loss": pl, "profit_loss_pct": plp})
    return rows


def write(path, cols, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main(out_dir, since=START, api=None):
    if os.environ.get("BOT_PROFILE") not in (None, "", "day2") and api is None:
        raise SystemExit("this export is for account 2 (BOT_PROFILE=day2)")
    api = api or Alpaca()
    os.makedirs(out_dir, exist_ok=True)
    fills = fill_rows(api.fills(after=since), all_orders(api, datetime.fromisoformat(since).replace(tzinfo=timezone.utc)))
    write(os.path.join(out_dir, "fills.csv"), FILL_COLS, fills)
    equity = equity_rows(api.portfolio_history(period="3M", timeframe="1D"))
    write(os.path.join(out_dir, "equity_daily.csv"), EQUITY_COLS, equity)
    print(f"account 2 export: {len(fills)} fills since {since}, {len(equity)} days of equity -> {out_dir}")
    return fills, equity


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "export", sys.argv[2] if len(sys.argv) > 2 else START)
