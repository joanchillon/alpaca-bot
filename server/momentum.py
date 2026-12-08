"""
QQQ intraday momentum on the always-on server (Zarattini, Aziz & Barbon 2024 "noise area"),
the version that survived the Dec 2026 backtest with realistic ETF costs.

Every trading day (New York time), on 5 minute bars:
  - noise area at each time of day = average absolute move from the open over the last 14 days,
    drawn around max(open, yesterday's close) above and min(open, yesterday's close) below
  - at 10:05, 10:35, ... 15:35 (the close of the bars starting at :00 and :30):
      long QQQ if the price is above the upper bound; if p is below the lower bound, buy PSQ
      (an inverse QQQ fund: the account can't short)
      exit a long when QQQ falls back under max(upper bound, VWAP); exit PSQ when QQQ
      rises back over min(lower bound, VWAP)
  - anything still held is sold at the close (market on close order at 15:50)
Size: 2% daily volatility target on QQQ's last 14 daily returns, capped at 1x the budget.
Order ids start with "momo-".
"""

import math
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import orders
import own as O
import settings as S
from alpaca_api import Alpaca, AlpacaError

ET = ZoneInfo("America/New_York")
SYMBOL, INVERSE = "QQQ", "PSQ"
CHECK_BARS = list(range(6, 73, 6))        # bars starting 10:00, 10:30 ... 15:30 (5 min bars from 9:30)
LOOKBACK = 14
VOL_TARGET = 0.02


def log(*a):
    print(datetime.now(ET).strftime("%Y-%m-%d %H:%M:%S"), "[momo]", *a, flush=True)


def bar_index(t_et):
    return (t_et.hour * 60 + t_et.minute - 570) // 5


def noise_sigma(days):
    """days: list of dicts {open, closes: {bar index: close}} (oldest first). Returns {bar index: avg abs move}."""
    out = {}
    for j in range(78):
        moves = [abs(d["closes"][j] / d["open"] - 1) for d in days[-LOOKBACK:] if j in d["closes"]]
        if len(moves) >= LOOKBACK - 2:
            out[j] = sum(moves) / len(moves)
    return out


def bands(open_, prev_close, sigma_j):
    return max(open_, prev_close) * (1 + sigma_j), min(open_, prev_close) * (1 - sigma_j)


def decide(state, price, upper, lower, vwap):
    """state: None, 'long' or 'short'. Returns 'enter_long', 'enter_short', 'exit', or None."""
    if state == "long":
        return "exit" if price < max(upper, vwap) else None
    if state == "short":
        return "exit" if price > min(lower, vwap) else None
    if price > upper:
        return "enter_long"
    if price < lower:
        return "enter_short"
    return None


class Momentum:
    def __init__(self, api=None, clock=None, symbol=SYMBOL, inverse=INVERSE, key="momo"):
        self.symbol, self.inverse, self.key = symbol, inverse, key
        self.api = api or Alpaca(feed="iex")
        self.now = clock or (lambda: datetime.now(timezone.utc))
        self.day = None
        self.reset()

    def reset(self):
        self.prepared = False
        self.sigma, self.prev_close, self.size = {}, None, 0.0
        self.done_checks = set()
        self.moc_sent = False

    def cid(self, sym):
        return f"{self.key}-{sym}-{self.now():%Y%m%d%H%M%S}"[:48]

    def budget(self):
        return float(self.api.account()["equity"]) * S.ALLOC.get(self.key, 0)

    def holding(self):
        """Its own shares only (own.py, DECISIONS #30): the bot's calm or sweep can hold SPY or SH too. Raises
        own.OrdersIncomplete when its orders cannot be read in full (nothing is sold that time)."""
        mine = O.held(self.api, f"{self.key}-", self.now())
        positions = self.api.positions()
        O.note_unowned(positions, (self.symbol, self.inverse), mine, self.key, self.now())
        pos = {p["symbol"]: p for p in positions}
        for state, sym in (("long", self.symbol), ("short", self.inverse)):
            if sym in pos and mine.get(sym) and float(pos[sym]["qty"]) > 0:
                return state, dict(pos[sym], qty=str(min(float(pos[sym]["qty"]), mine[sym])))
        return None, None

    def sell_now(self, pos):
        """Market sell of its own shares (pos from holding()), never the whole position."""
        qty = O.sellable(self.api, pos["symbol"], float(pos["qty"]))
        if qty >= 1:
            orders.server_submit(self.api, self.key, dict(symbol=pos["symbol"], qty=str(qty), side="sell",
                                                          type="market", time_in_force="day",
                                                          client_order_id=self.cid(pos["symbol"])))
            log(f"sold {qty} {pos['symbol']}")

    def prepare(self, today):
        start = self.now() - timedelta(days=40)
        bars = self.api.history_bars([self.symbol], "5Min", start, self.now()).get(self.symbol, [])
        by_day = {}
        for b in bars:
            t = b["t"].astimezone(ET)
            j = bar_index(t)
            if t.date() < today and 0 <= j < 78:
                d = by_day.setdefault(t.date(), {"open": None, "closes": {}})
                if j == 0:
                    d["open"] = b["o"]
                d["closes"][j] = b["c"]
        days = [d for _, d in sorted(by_day.items()) if d["open"]]
        self.sigma = noise_sigma(days)
        daily = self.api.history_bars([self.symbol], "1Day", start, self.now()).get(self.symbol, [])
        closes = [b["c"] for b in daily if b["t"].astimezone(ET).date() < today]
        self.prev_close = closes[-1] if closes else None
        rets = [b / a - 1 for a, b in zip(closes[-LOOKBACK - 1:-1], closes[-LOOKBACK:])]
        vol = (sum((r - sum(rets) / len(rets)) ** 2 for r in rets) / (len(rets) - 1)) ** 0.5 if len(rets) > 2 else 0
        self.size = min(VOL_TARGET / vol, 1.0) if vol > 0 else 0.0
        self.prepared = True
        log(f"prepared: {len(self.sigma)} band points, prev close {self.prev_close}, size {self.size:.2f}")

    def today_bars(self, today):
        start = datetime.combine(today, time(9, 30), ET)
        out = {}
        for b in self.api.stock_bars([self.symbol], "5Min", start, self.now()).get(self.symbol, []):
            t = b["t"].astimezone(ET)
            if t.date() == today and b["t"] + timedelta(minutes=5) <= self.now():
                out[bar_index(t)] = b
        return out

    def check(self, today, j):
        bars = self.today_bars(today)
        if j not in bars or 0 not in bars or j not in self.sigma or not self.prev_close:
            log(f"check {j}: data missing, skipped")
            return
        price = bars[j]["c"]
        vol = sum(b["v"] for k, b in bars.items() if k <= j)
        vwap = sum((b["h"] + b["l"] + b["c"]) / 3 * b["v"] for k, b in bars.items() if k <= j) / vol if vol else price
        upper, lower = bands(bars[0]["o"], self.prev_close, self.sigma[j])
        state, pos = self.holding()
        action = decide(state, price, upper, lower, vwap)
        log(f"check {j}: QQQ {price:.2f} band {lower:.2f}-{upper:.2f} vwap {vwap:.2f} holding {state} -> {action}")
        if action == "exit":
            self.sell_now(pos)
        elif action in ("enter_long", "enter_short") and not __import__("switch").paused() \
                and not any(o["symbol"] in (self.symbol, self.inverse) for o in self.api.open_orders(nested=False)):
            sym = self.symbol if action == "enter_long" else self.inverse
            notional = self.budget() * self.size
            px = price if sym == self.symbol else (self.api.latest_prices([self.inverse]).get(self.inverse) or 0)
            qty = math.floor(notional / px) if px else 0
            if qty >= 1:
                orders.server_submit(self.api, self.key, dict(symbol=sym, qty=str(qty), side="buy", type="market",
                                                              time_in_force="day", client_order_id=self.cid(sym)),
                                     est_price=px)

    def close_at_bell(self):
        state, pos = self.holding()
        if state and any(o["symbol"] == pos["symbol"] and o["side"] == "sell"
                         and str(o.get("client_order_id", "")).startswith(f"{self.key}-")
                         for o in self.api.open_orders(nested=False)):
            log(f"closing sell for {pos['symbol']} already in")
            return
        if state:
            qty = O.sellable(self.api, pos["symbol"], float(pos["qty"]))
            if qty < 1:                                    # under one whole share of its own: nothing to send
                return
            orders.server_submit(self.api, self.key, dict(symbol=pos["symbol"], qty=str(qty),
                                                          side="sell", type="market", time_in_force="cls",
                                                          client_order_id=self.cid(pos["symbol"])))
            log(f"market on close sell for {pos['symbol']}")

    def step(self):
        if S.ALLOC.get(self.key, 0) <= 0:
            return 60
        clock = self.api.clock()
        now = self.now().astimezone(ET)
        today = now.date()
        if self.day != today:
            self.day = today
            self.reset()
        if not clock["is_open"]:
            return 30
        if not self.prepared:
            self.prepare(today)
        close_et = datetime.fromisoformat(clock["next_close"]).astimezone(ET)
        if not self.moc_sent and now >= close_et - timedelta(minutes=12):   # Alpaca takes closing orders until 15:50
            try:
                self.close_at_bell()
            except AlpacaError as e:          # too late for a closing order: sell now instead
                log(f"close order refused ({e.status}), selling now")
                state, pos = self.holding()
                if state:
                    self.sell_now(pos)
            self.moc_sent = True
            return 30
        for j in CHECK_BARS:
            bar_end = datetime.combine(today, time(9, 30), ET) + timedelta(minutes=5 * j + 5)
            if j not in self.done_checks and bar_end + timedelta(seconds=20) <= now < bar_end + timedelta(minutes=4) \
                    and now < close_et - timedelta(minutes=12):
                self.done_checks.add(j)
                self.check(today, j)
            elif j not in self.done_checks and now >= bar_end + timedelta(minutes=4):
                self.done_checks.add(j)       # missed it (restart): never act on a stale bar
        return 10
