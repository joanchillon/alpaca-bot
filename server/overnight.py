"""
Overnight after a weak close (strategy lab, Dec 2026), on the always-on server.

At 15:45 New York time, for each pair in OVERNIGHT_SYMBOLS (what we buy: what we read):
if the signal fund sits in the bottom 25% of today's range so far, buy at the close
(market on close order) and sell at the next open (market on open order).
Money: the day trading budgets (day + momo), which are idle overnight, minus anything
those two still hold at 15:45. Order ids start with "overnight-".
On an early close day the decision moves with the close: 12:45 for a 13:00 close (DECISIONS #47).
"""

import math
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import orders
import own as O
import settings as S
from alpaca_api import Alpaca, AlpacaError

ET = ZoneInfo("America/New_York")
# before the close: 15:45:20 to 15:49 on a normal day (closing orders are accepted until 10 minutes before)
DECIDE_FROM, DECIDE_UNTIL = timedelta(minutes=14, seconds=40), timedelta(minutes=11)
SIGNAL_CUT = timedelta(minutes=15)          # the signal reads the bars up to here: 15:45 on a normal day
MIN_BARS = 0.8                              # share of those bars it needs: 60 of 75 on a normal day
SELL_FROM, SELL_UNTIL = time(8, 0), time(9, 27)                    # opening orders until 9:28


def log(*a):
    print(datetime.now(ET).strftime("%Y-%m-%d %H:%M:%S"), "[overnight]", *a, flush=True)


def range_position(bars):
    """Where the last close sits in the day's range so far: 0 = at the low, 1 = at the high."""
    if not bars:
        return None
    hi, lo = max(b["h"] for b in bars), min(b["l"] for b in bars)
    if hi <= lo:
        return None
    return (bars[-1]["c"] - lo) / (hi - lo)


class Overnight:
    def __init__(self, api=None, clock=None, busy=lambda: set()):
        self.api = api or Alpaca(feed="iex")
        self.now = clock or (lambda: datetime.now(timezone.utc))
        self.busy = busy                 # symbols the day trader is using today
        self.day = None
        self.decided = self.sold = self.checked = False

    def cid(self, sym):
        return f"overnight-{sym}-{self.now():%Y%m%d%H%M%S}"[:48]

    def mine(self):
        """Its own shares only (own.py, DECISIONS #30): another strategy may hold the same fund. Raises
        own.OrdersIncomplete when its orders cannot be read in full (nothing is sold that time)."""
        own = O.held(self.api, "overnight-", self.now())
        positions = self.api.positions()
        O.note_unowned(positions, S.OVERNIGHT_SYMBOLS, own, "overnight", self.now())
        return {p["symbol"]: dict(p, qty=str(min(float(p["qty"]), own[p["symbol"]]))) for p in positions
                if p["symbol"] in S.OVERNIGHT_SYMBOLS and own.get(p["symbol"])}

    def budget(self):
        acct = self.api.account()
        total = float(acct["equity"]) * sum(S.ALLOC.get(k, 0) for k in S.OVERNIGHT_FUNDED_BY)
        used = sum(abs(float(p.get("market_value") or 0)) for p in self.api.positions()
                   if p["symbol"] in ("QQQ", "PSQ") or p["symbol"] in self.busy())
        return max(0.0, min(total - used, float(acct.get("buying_power") or acct["cash"])))

    def spy_uptrend(self, today):
        bars = self.api.history_bars(["SPY"], "1Day", self.now() - timedelta(days=330), self.now()).get("SPY", [])
        closes = [b["c"] for b in bars if b["t"].astimezone(ET).date() < today]
        last = self.api.latest_prices(["SPY"]).get("SPY")
        if len(closes) < 199 or not last:
            return True                              # no data: don't block
        closes = closes[-199:] + [last]
        return last > sum(closes) / len(closes)

    def decide(self, today, close_et):
        from switch import paused
        if paused():
            log("paused: no overnight buys")
            return
        if getattr(S, "OVERNIGHT_SPY_FILTER", False) and not self.spy_uptrend(today):
            log("SPY below its 200 day average: no overnight holds")
            return
        start = datetime.combine(today, time(9, 30), ET)
        cutoff = close_et - SIGNAL_CUT
        need = math.ceil(MIN_BARS * ((cutoff - start) // timedelta(minutes=5)))
        signals = list(S.OVERNIGHT_SYMBOLS.values())
        bars = self.api.stock_bars(signals, "5Min", start, self.now())
        picks, size = [], {}
        for buy, read in S.OVERNIGHT_SYMBOLS.items():
            today_bars = [b for b in bars.get(read, []) if b["t"].astimezone(ET).date() == today
                          and b["t"] + timedelta(minutes=5) <= cutoff]
            pos = range_position(today_bars)
            log(f"{read}: {len(today_bars)} bars, position in range {pos if pos is None else round(pos, 2)}")
            if len(today_bars) >= need and (S.OVERNIGHT_WEAK is None or (pos is not None and pos < S.OVERNIGHT_WEAK)):
                picks.append(buy)
                full = getattr(S, "OVERNIGHT_FULL_BELOW", None)
                size[buy] = 1.0 if full is None or (pos is not None and pos < full) else getattr(S, "OVERNIGHT_ELSE_SIZE", 1.0)
        if not picks:
            return
        held = {p["symbol"] for p in self.api.positions() if p["symbol"] in S.OVERNIGHT_SYMBOLS} |             {o["symbol"] for o in self.api.open_orders()}                   # never buys a fund anyone holds
        money = self.budget() / len(S.OVERNIGHT_SYMBOLS)
        prices = self.api.latest_prices(picks)
        for sym in picks:
            px = prices.get(sym)
            if sym in held or not px:
                continue
            qty = math.floor(money * size.get(sym, 1.0) / px)
            if qty >= 1:
                orders.server_submit(self.api, "overnight", dict(symbol=sym, qty=str(qty), side="buy", type="market",
                                                                 time_in_force="cls", client_order_id=self.cid(sym)),
                                     est_price=px)
                log(f"closing buy {qty} {sym} (~${qty * px:,.0f}, {size.get(sym, 1.0):.0%} size)")

    def sell(self, at_open):
        selling = {o["symbol"] for o in self.api.open_orders(nested=False) if o["side"] == "sell"
                   and str(o.get("client_order_id", "")).startswith("overnight-")}
        for sym, p in self.mine().items():
            qty = O.sellable(self.api, sym, float(p["qty"]))
            if qty < 1 or sym in selling:
                continue
            if at_open:
                orders.server_submit(self.api, "overnight", dict(symbol=sym, qty=str(qty), side="sell", type="market",
                                                                 time_in_force="opg", client_order_id=self.cid(sym)))
                log(f"opening sell {qty} {sym}")
            else:
                orders.server_submit(self.api, "overnight", dict(symbol=sym, qty=str(qty), side="sell", type="market",
                                                                 time_in_force="day", client_order_id=self.cid(sym)))
                log(f"sold {qty} {sym} (missed the opening order)")

    def step(self):
        if not S.OVERNIGHT_ON:
            return 60
        now = self.now().astimezone(ET)
        today = now.date()
        if self.day != today:
            self.day, self.decided, self.sold, self.checked = today, False, False, False
        clock = self.api.clock()
        opens_today = datetime.fromisoformat(clock["next_open"]).astimezone(ET).date() == today
        if not clock["is_open"]:
            if opens_today and not self.sold and SELL_FROM <= now.time() <= SELL_UNTIL:
                self.sold = True
                try:
                    self.sell(at_open=True)
                except AlpacaError as e:
                    log(f"opening sell refused ({e.status}); will sell after the open")
                    self.sold = False
                except O.OrdersIncomplete as e:
                    log(f"opening sell skipped, nothing sold: {e}; trying again")
                    self.sold = False
            return 30
        t = now.time()
        if not self.checked and time(9, 31) <= t < time(15, 0):     # the opening sell didn't happen (server was down)
            self.checked = True
            open_orders = {o["symbol"] for o in self.api.open_orders()}
            if any(s not in open_orders for s in self.mine()):
                self.sell(at_open=False)
        close_et = datetime.fromisoformat(clock["next_close"]).astimezone(ET)
        if not self.decided and close_et - DECIDE_FROM <= now <= close_et - DECIDE_UNTIL:
            self.decided = True
            self.decide(today, close_et)
        elif not self.decided and now > close_et - DECIDE_UNTIL:
            self.decided = True
        return 15
