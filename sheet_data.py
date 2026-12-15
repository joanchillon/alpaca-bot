"""
CSV files the "Alpaca" Google Sheet imports (IMPORTDATA from the repo's raw files).

  data/trades_sheet.csv    Trades tab: one row per position, open or closed, newest first
  data/info_summary.csv    Info tab: headline numbers
  data/info_strategies.csv Info tab: per strategy
  data/info_daily.csv      Info tab: day by day

Built from data/fills.csv (every fill), the positions the bot read this run (data/positions.csv when run alone) and
data/equity.csv. Open rows leave "Exit / now price" empty (DECISIONS #36): these files are public and Alpaca market
data may not be redistributed. Their profit is still filled in.
"""

import csv
import os
from collections import defaultdict, deque
from datetime import datetime, timedelta

import fills_io
from indicators import parse_occ

NAMES = {"day": "Day trading (stocks in play)", "momo": "Day trading (QQQ momentum)", "calm": "Calm after the storm", "overnight": "Overnight (every night)", "sweep": "Idle cash: crisis sleeve + T-bills", "ibs": "IBS mean reversion (S&P 500)", "daily": "Daily dips", "swing": "Swing", "crypto": "Crypto",
         "options": "Options wheel", "manual": "Manual"}
COINS = {"BTCUSD": "Bitcoin", "ETHUSD": "Ethereum", "SOLUSD": "Solana"}


def read(data, name):
    p = os.path.join(data, name)
    if not os.path.exists(p):
        return []
    with open(p) as f:
        return list(csv.DictReader(f))


def write(data, name, header, rows):
    with open(os.path.join(data, name), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def is_option(sym):
    return len(sym) > 15 and sym[-9] in "CP" and sym[-8:].isdigit()


def describe(sym):
    sym = sym.replace("/", "")
    if is_option(sym):
        root, exp, kind, strike = parse_occ(sym)
        return f"{root} {kind} ${strike:g}, expires {exp}"
    return COINS.get(sym, f"{sym} shares")


def build_trades(fills, positions, now):
    """FIFO match fills into round trips. Returns list of dict rows."""
    book = defaultdict(deque)          # sym -> lots: dict(qty signed, px, time, strategy)
    done = []
    mult = lambda s: 100 if is_option(s) else 1
    # one row per order: partial fills of the same order are merged at their average price
    merged = {}
    for f in sorted(fills, key=lambda r: r["time_utc"]):
        key = f.get("order_id") or (f["time_utc"], f["symbol"], f["side"])
        m = merged.get(key)
        q, px = float(f["qty"]), float(f["price"])
        if m is None:
            merged[key] = dict(f, qty=q, price=px)
        else:
            tot = m["qty"] + q
            m["price"] = (m["price"] * m["qty"] + px * q) / tot
            m["qty"] = tot
    for f in sorted(merged.values(), key=lambda r: r["time_utc"]):
        sym = f["symbol"].replace("/", "")
        q = float(f["qty"]) * (1 if f["side"] == "buy" else -1)
        px = float(f["price"])
        lots = book[sym]
        while q and lots and (lots[0]["qty"] > 0) != (q > 0):
            lot = lots[0]
            m = min(abs(q), abs(lot["qty"]))
            sign = 1 if lot["qty"] > 0 else -1
            done.append({"open": lot["time"], "close": f["time_utc"], "strategy": lot["strategy"], "symbol": sym,
                         "qty": m * sign, "entry": lot["px"], "exit": px,
                         "profit": (px - lot["px"]) * m * sign * mult(sym), "cost": lot["px"] * m * mult(sym)})
            lot["qty"] -= m * sign
            q += m * sign
            if abs(lot["qty"]) < 1e-9:
                lots.popleft()
        if abs(q) > 1e-9:
            lots.append({"qty": q, "px": px, "time": f["time_utc"], "strategy": f["strategy"]})

    held = {p["symbol"].replace("/", ""): p for p in positions}
    opened = []
    for sym, lots in book.items():
        for lot in lots:
            if sym not in held:
                # gone without a fill: an option that expired (premium kept) or was assigned
                if is_option(sym):
                    done.append({"open": lot["time"], "close": parse_occ(sym)[1], "strategy": lot["strategy"],
                                 "symbol": sym, "qty": lot["qty"], "entry": lot["px"], "exit": 0.0,
                                 "profit": -lot["px"] * lot["qty"] * 100, "cost": abs(lot["px"] * lot["qty"]) * 100,
                                 "note": "expired or assigned"})
                continue
            cur = float(held[sym].get("current_price") or lot["px"])
            opened.append({"open": lot["time"], "close": "", "strategy": lot["strategy"], "symbol": sym,
                           "qty": lot["qty"], "entry": lot["px"], "exit": cur,
                           "profit": (cur - lot["px"]) * lot["qty"] * mult(sym), "cost": abs(lot["px"] * lot["qty"]) * mult(sym)})
    # positions with no fills on record (e.g. shares from an assigned put)
    for sym, p in held.items():
        if not book.get(sym):
            qty, avg = float(p["qty"]), float(p["avg_entry_price"])
            cur = float(p.get("current_price") or avg)
            opened.append({"open": "", "close": "", "strategy": p.get("strategy", ""), "symbol": sym, "qty": qty,
                           "entry": avg, "exit": cur, "profit": (cur - avg) * qty * mult(sym),
                           "cost": abs(avg * qty) * mult(sym), "note": "assigned"})
    return done, opened


def money(x):
    return round(x, 2)


def main(data="data", now=None, start_equity=100000.0, server_seen="", equity_now=None, positions=None):
    now = now or datetime.utcnow()
    fills = fills_io.load_fills(data)
    if positions is None:
        positions = read(data, "positions.csv")
    equity = read(data, "equity.csv")
    done, opened = build_trades(fills, positions, now)

    rows = []
    for t in sorted(opened, key=lambda r: r["open"], reverse=True) + sorted(done, key=lambda r: r["close"], reverse=True):
        status = "Open" if not t["close"] else ("Won" if t["profit"] > 0 else "Lost")
        ret = t["profit"] / t["cost"] if t["cost"] else ""
        rows.append([t["open"][:16], NAMES.get(t["strategy"], t["strategy"]), t["symbol"], describe(t["symbol"]),
                     round(t["qty"], 6), round(t["entry"], 4), money(t["cost"]), status, t["close"][:16],
                     round(t["exit"], 4) if t["close"] else "", money(t["profit"]), round(ret, 4) if ret != "" else ""])
    write(data, "trades_sheet.csv", ["Opened (UTC)", "Strategy", "Symbol", "What it is", "Qty", "Entry price",
                                     "Cost ($)", "Status", "Closed (UTC)", "Exit / now price", "Profit ($)", "Return"], rows)

    bal = equity_now if equity_now is not None else (float(equity[-1]["equity"]) if equity else start_equity)
    week_ago = (now - timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
    past = [r for r in equity if r["time_utc"] <= week_ago]
    bal_week = float(past[-1]["equity"]) if past else start_equity
    won = sum(1 for t in done if t["profit"] > 0)
    closed_profit = sum(t["profit"] for t in done)
    write(data, "info_summary.csv", ["Metric", "Value"], [
        ["Balance now ($)", money(bal)],
        ["Profit since start ($)", money(bal - start_equity)],
        ["Return since start", round(bal / start_equity - 1, 4)],
        ["Profit last 7 days ($)", money(bal - bal_week)],
        ["Profit from closed trades ($)", money(closed_profit)],
        ["Trades closed", len(done)],
        ["Win rate", round(won / len(done), 4) if done else ""],
        ["Open positions", len(opened)],
        ["Updated (UTC)", now.strftime("%Y-%m-%d %H:%M")],
        ["Day trading server last seen (UTC)", server_seen or "not yet"],
    ])

    per = defaultdict(lambda: {"n": 0, "w": 0, "p": 0.0, "cost": 0.0, "open": 0.0})
    for t in done:
        s = per[t["strategy"]]
        s["n"] += 1
        s["w"] += t["profit"] > 0
        s["p"] += t["profit"]
        s["cost"] += t["cost"]
    for t in opened:
        per[t["strategy"]]["open"] += abs(t["exit"] * t["qty"]) * (100 if is_option(t["symbol"]) else 1)
    srows = []
    for k in ["day", "momo", "overnight", "daily", "swing", "calm", "crypto", "options", "ibs", "sweep"] + [k for k in per if k not in NAMES]:
        s = per[k]
        srows.append([NAMES.get(k, k), s["n"], s["w"], s["n"] - s["w"], round(s["w"] / s["n"], 4) if s["n"] else "",
                      money(s["p"]), round(s["p"] / s["cost"], 4) if s["cost"] else "", money(s["open"])])
    write(data, "info_strategies.csv", ["Strategy", "Trades closed", "Won", "Lost", "Win rate", "Profit ($)",
                                        "Return on money used", "Open now ($)"], srows)

    by_day = {}
    for r in equity:
        by_day[r["time_utc"][:10]] = float(r["equity"])
    closed_by_day = defaultdict(list)
    for t in done:
        closed_by_day[t["close"][:10]].append(t["profit"])
    drows, prev = [], start_equity
    for d in sorted(by_day):
        ps = closed_by_day.get(d, [])
        drows.append([d, money(by_day[d]), len(ps), sum(1 for x in ps if x > 0), sum(1 for x in ps if x <= 0),
                      money(by_day[d] - prev), money(by_day[d] - start_equity)])
        prev = by_day[d]
    write(data, "info_daily.csv", ["Date", "Balance ($)", "Trades closed", "Won", "Lost", "Change ($)",
                                   "Running profit ($)"], drows)


if __name__ == "__main__":
    main()
