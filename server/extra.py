"""
Extra day trading strategies for the second paper account (BOT_PROFILE=day2), run only to collect paper data.
They did NOT pass the backtests; each trades its own fund so they never touch the same symbol.

GapFade     DIA (inverse DOG): at 9:35, a gap of 0.5%+ from yesterday's close is faded; out when the gap fills or at 11:00.
LunchDip    IWM: at 11:55, down 0.6%+ from the open -> buy; sell at 15:50.
PMBreakout  XLK: from 13:00, price clears the 9:30 to 12:00 high -> buy; out at the morning midpoint or 15:50.
Order ids start with each strategy's money key ("gap-", "lunch-", "pmbo-").
"""

import math
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import orders
import own as O
import settings as S
from alpaca_api import Alpaca

ET = ZoneInfo("America/New_York")
EXIT_ALL = time(15, 50)


def log(name, *a):
    print(datetime.now(ET).strftime("%Y-%m-%d %H:%M:%S"), f"[{name}]", *a, flush=True)


class Base:
    key, symbols = "", ()

    def __init__(self, api=None, clock=None):
        self.api = api or Alpaca(feed="iex")
        self.now = clock or (lambda: datetime.now(timezone.utc))
        self.day = None
        self.reset()

    def reset(self):
        self.entered = False
        self.done = False

    def cid(self, sym):
        return f"{self.key}-{sym}-{self.now():%Y%m%d%H%M%S}"[:48]

    def money(self):
        return float(self.api.account()["equity"]) * S.ALLOC.get(self.key, 0)

    def holding(self):
        """Its own shares only (own.py, DECISIONS #30): the account is shared, another strategy may hold the same
        fund. Raises own.OrdersIncomplete when its orders cannot be read in full (nothing is sold that time)."""
        mine = O.held(self.api, f"{self.key}-", self.now())
        positions = self.api.positions()
        O.note_unowned(positions, self.symbols, mine, self.key, self.now())
        for p in positions:
            if p["symbol"] in self.symbols and mine.get(p["symbol"]) and float(p["qty"]) > 0:
                return dict(p, qty=str(min(float(p["qty"]), mine[p["symbol"]])))
        return None

    def buy(self, sym, why):
        from switch import paused
        if paused():
            return
        px = self.api.latest_prices([sym]).get(sym)
        qty = math.floor(self.money() / px) if px else 0
        if qty >= 1:
            orders.server_submit(self.api, self.key, dict(symbol=sym, qty=str(qty), side="buy", type="market",
                                                          time_in_force="day", client_order_id=self.cid(sym)), est_price=px)
            log(self.key, f"buy {qty} {sym}: {why}")
        self.entered = True

    def sell(self, pos, why):
        """Sells its own shares (pos from holding()), never the whole position."""
        qty = O.sellable(self.api, pos["symbol"], float(pos["qty"]))
        if qty < 1:
            return
        orders.server_submit(self.api, self.key, dict(symbol=pos["symbol"], qty=str(qty), side="sell", type="market",
                                                      time_in_force="day", client_order_id=self.cid(pos["symbol"])))
        log(self.key, f"sell {qty} {pos['symbol']}: {why}")

    def today_bars(self, sym, until=None):
        now = self.now()
        start = datetime.combine(now.astimezone(ET).date(), time(9, 30), ET)
        bars = self.api.stock_bars([sym], "5Min", start, now).get(sym, [])
        bars = [b for b in bars if b["t"].astimezone(ET).date() == now.astimezone(ET).date()]
        if until:
            bars = [b for b in bars if (b["t"] + timedelta(minutes=5)).astimezone(ET).time() <= until]
        return bars

    def step(self):
        if S.ALLOC.get(self.key, 0) <= 0:
            return 60
        now = self.now().astimezone(ET)
        if self.day != now.date():
            self.day = now.date()
            self.reset()
        if not self.api.clock()["is_open"]:
            return 30
        t = now.time()
        pos = self.holding()
        if pos and t >= EXIT_ALL:
            self.sell(pos, "end of day")
            return 15
        self.tick(t, pos)
        return 15

    def tick(self, t, pos):
        raise NotImplementedError


class GapFade(Base):
    key, symbols = "gap", ("DIA", "DOG")
    THR = 0.005

    def reset(self):
        super().reset()
        self.prev_close = None

    def prev(self):
        if self.prev_close is None:
            today = self.now().astimezone(ET).date()
            bars = self.api.history_bars(["DIA"], "1Day", self.now() - timedelta(days=10), self.now()).get("DIA", [])
            closes = [b["c"] for b in bars if b["t"].astimezone(ET).date() < today]
            self.prev_close = closes[-1] if closes else None
        return self.prev_close

    def tick(self, t, pos):
        if not self.entered and not pos and time(9, 35, 10) <= t < time(9, 40):
            bars = self.today_bars("DIA")
            pc = self.prev()
            self.entered = True
            if not bars or not pc:
                return
            gap = bars[0]["o"] / pc - 1
            if gap < -self.THR:
                self.buy("DIA", f"gap down {gap:.2%}: fade up to {pc}")
            elif gap > self.THR:
                self.buy("DOG", f"gap up {gap:.2%}: fade down to {pc}")
        elif pos and t >= time(9, 40):
            pc = self.prev()
            px = self.api.latest_prices(["DIA"]).get("DIA")
            filled = pc and px and ((pos["symbol"] == "DIA" and px >= pc) or (pos["symbol"] == "DOG" and px <= pc))
            if filled:
                self.sell(pos, "gap filled")
            elif t >= time(11, 0):
                self.sell(pos, "11:00, gap not filled")


class LunchDip(Base):
    key, symbols = "lunch", ("IWM",)
    THR = -0.006

    def tick(self, t, pos):
        if not self.entered and not pos and time(11, 55, 10) <= t < time(12, 0):
            self.entered = True
            bars = self.today_bars("IWM")
            px = self.api.latest_prices(["IWM"]).get("IWM")
            if bars and px and px / bars[0]["o"] - 1 < self.THR:
                self.buy("IWM", f"down {px / bars[0]['o'] - 1:.2%} from the open at noon")


class PMBreakout(Base):
    key, symbols = "pmbo", ("XLK",)

    def reset(self):
        super().reset()
        self.mid = None

    def tick(self, t, pos):
        if t < time(13, 0) or t >= time(15, 0) and not pos:
            return
        bars = self.today_bars("XLK")
        morning = [b for b in bars if b["t"].astimezone(ET).time() < time(12, 0)]
        lunch = [b for b in bars if time(12, 0) <= b["t"].astimezone(ET).time() < time(13, 0)]
        if not morning:
            return
        hi, lo = max(b["h"] for b in morning), min(b["l"] for b in morning)
        self.mid = (hi + lo) / 2
        px = self.api.latest_prices(["XLK"]).get("XLK")
        if not px:
            return
        if pos:
            if px <= self.mid:
                self.sell(pos, "back to the morning midpoint")
        elif not self.entered and not (lunch and max(b["h"] for b in lunch) > hi) and px > hi:
            self.buy("XLK", f"broke the morning high {hi}")


class TrendDay(Base):
    """Lab 10 'afternoon trend day' (the best new idea, QQQ only, 5.9%/yr, Sharpe 0.68, positive before and after 2023):
    at 13:00, QQQ up 0.5%+ from the open and above VWAP -> hold QQQM to the close; down 0.5%+ and below VWAP ->
    hold SQQQ (3x inverse) at a third of the money, which is about the same exposure."""
    key, symbols = "trend", ("QQQM", "SQQQ")
    THR = 0.005

    def reset(self):
        super().reset()
        self.scale = 1.0                           # a down day's 1/3 size (3x fund) must not carry into the next day

    def tick(self, t, pos):
        if self.entered or pos or not (time(13, 0, 10) <= t < time(13, 5)):
            return
        self.entered = True
        bars = self.today_bars("QQQ", until=time(13, 0))
        if len(bars) < 40:
            return
        vol = sum(b.get("v", 0) for b in bars) or 1
        vwap = sum((b["h"] + b["l"] + b["c"]) / 3 * b.get("v", 0) for b in bars) / vol
        p, o = bars[-1]["c"], bars[0]["o"]
        move = p / o - 1
        if move > self.THR and p > vwap:
            self.buy("QQQM", f"QQQ up {move:.2%} and above VWAP at 13:00")
        elif move < -self.THR and p < vwap:
            self.scale = 1 / 3
            self.buy("SQQQ", f"QQQ down {move:.2%} and below VWAP at 13:00 (a third, 3x fund)")

    def money(self):
        return super().money() * getattr(self, "scale", 1.0)
