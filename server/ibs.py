"""
IBS mean reversion (lab 9 / 9b), on the always-on server.

At 15:45 New York time, read where SPY sits in today's range so far (0 = at the low, 1 = at the high).
Not holding and below 0.2: buy IVV at the close. Holding and above 0.8: sell at the close.
IVV is an S&P 500 fund like SPY (SPY itself belongs to the pension sleeve). Order ids start with "ibs-".
On an early close day everything moves with the close: 12:45 for a 13:00 close (DECISIONS #46).
Backtest SPY 1995-2026: 12.8%/yr, worst drop -26%, Sharpe 0.95, invested ~38% of the time; worked on SPY,
QQQ, IWM and DIA with every threshold tried, before and after 2010. With the 15:45 signal: 12.7%/yr (2019 on).
"""

import math
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import orders
import settings as S
from alpaca_api import Alpaca
from overnight import range_position

ET = ZoneInfo("America/New_York")
# before the close: 15:45:30 to 15:49 on a normal day (closing orders are accepted until 10 minutes before)
DECIDE_FROM, DECIDE_UNTIL = timedelta(minutes=14, seconds=30), timedelta(minutes=11)
SIGNAL_CUT = timedelta(minutes=15)          # the signal reads the bars up to here: 15:45 on a normal day
MIN_BARS = 0.8                              # share of those bars it needs: 60 of 75 on a normal day


def log(*a):
    print(datetime.now(ET).strftime("%Y-%m-%d %H:%M:%S"), "[ibs]", *a, flush=True)


class IBS:
    def __init__(self, api=None, clock=None):
        self.api = api or Alpaca(feed="iex")
        self.now = clock or (lambda: datetime.now(timezone.utc))
        self.day = None
        self.decided = False

    def cid(self):
        return f"ibs-{S.IBS_BUY}-{self.now():%Y%m%d%H%M%S}"[:48]

    def held(self):
        for p in self.api.positions():
            if p["symbol"] == S.IBS_BUY:
                return int(float(p["qty"]))
        return 0

    def decide(self, today, close_et):
        start = datetime.combine(today, time(9, 30), ET)
        cutoff = close_et - SIGNAL_CUT
        need = math.ceil(MIN_BARS * ((cutoff - start) // timedelta(minutes=5)))
        bars = [b for b in self.api.stock_bars([S.IBS_SIGNAL], "5Min", start, self.now()).get(S.IBS_SIGNAL, [])
                if b["t"].astimezone(ET).date() == today and b["t"] + timedelta(minutes=5) <= cutoff]
        pos = range_position(bars)
        qty = self.held()
        pending = any(o["symbol"] == S.IBS_BUY for o in self.api.open_orders(nested=False))
        log(f"{S.IBS_SIGNAL}: {len(bars)} bars, position in range {pos if pos is None else round(pos, 2)}, holding {qty}")
        if pos is None or len(bars) < need or pending:
            return
        from switch import paused
        if qty == 0 and pos < S.IBS_BUY_BELOW and not paused():
            acct = self.api.account()
            money = min(float(acct["equity"]) * S.ALLOC.get("ibs", 0), float(acct.get("buying_power") or acct["cash"]))
            px = self.api.latest_prices([S.IBS_BUY]).get(S.IBS_BUY)
            n = math.floor(money / px) if px else 0
            if n >= 1:
                orders.server_submit(self.api, "ibs", dict(symbol=S.IBS_BUY, qty=str(n), side="buy", type="market",
                                                           time_in_force="cls", client_order_id=self.cid()), est_price=px)
                log(f"closing buy {n} {S.IBS_BUY} (~${n * px:,.0f})")
        elif qty > 0 and pos > S.IBS_SELL_ABOVE:
            orders.server_submit(self.api, "ibs", dict(symbol=S.IBS_BUY, qty=str(qty), side="sell", type="market",
                                                       time_in_force="cls", client_order_id=self.cid()))
            log(f"closing sell {qty} {S.IBS_BUY}")

    def step(self):
        if S.ALLOC.get("ibs", 0) <= 0:
            return 60
        now = self.now().astimezone(ET)
        if self.day != now.date():
            self.day, self.decided = now.date(), False
        clock = self.api.clock()
        if not clock["is_open"]:
            return 30
        close_et = datetime.fromisoformat(clock["next_close"]).astimezone(ET)
        if not self.decided and close_et - DECIDE_FROM <= now <= close_et - DECIDE_UNTIL:
            self.decided = True
            self.decide(now.date(), close_et)
        elif now > close_et - DECIDE_UNTIL:
            self.decided = True
        return 15
