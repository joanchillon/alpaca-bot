"""
Day trading on the always-on server: opening range breakout on 'stocks in play'
(Zarattini & Aziz style, long only), the version the 1 minute backtest tested.

Each trading day (New York time):
  09:00  prepare: ATR(14) and the usual first 5 minute volume of every stock in the list
  09:35  pick the 10 stocks with the highest first 5 minute volume vs normal whose first
         5 minute bar closed up, and place a buy stop at that bar's high with a stop loss
         0.1 x ATR below. Skip any stock already above its high.
  14:30  cancel entry orders that never triggered
  15:45  sell everything this strategy holds (15 min before an early close)

Every order's client_order_id starts with "day-" so the 5 minute GitHub bot leaves it alone.
"""

import math
import os
import sys
import time as _time
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "backtest"))

from alpaca_api import Alpaca, AlpacaError  # noqa: E402
import orders  # noqa: E402
import settings as S  # noqa: E402
import universes as U  # noqa: E402

ET = ZoneInfo("America/New_York")

TOP_N = 10
STOP_ATR = 0.10           # stop loss distance, in daily ATRs
RISK = 0.01               # most one trade may lose, as a share of the day budget
MIN_PRICE = 5.0
MIN_ATR = 0.50
MIN_RV = 1.0
ENTRY_END = time(14, 30)
EXIT_AT = time(15, 45)
DAILY_LOSS_LIMIT = 0.03   # stop trading for the day after losing 3% of the day budget
UNIVERSE = [s for s in U.ORB if s not in S.WHEEL_UNIVERSE]


def log(*a):
    print(datetime.now(ET).strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


def atr14(bars):
    if len(bars) < 15:
        return None
    trs = [max(b["h"] - b["l"], abs(b["h"] - p["c"]), abs(b["l"] - p["c"])) for p, b in zip(bars[:-1], bars[1:])]
    a = sum(trs[:14]) / 14
    for tr in trs[14:]:
        a = (a * 13 + tr) / 14
    return a


def pick(first_bars, usual_vol, atrs, top_n=TOP_N):
    """first_bars: sym -> dict(o,h,l,c,v) of today's first 5 minutes. Returns [(rv, sym)] best first."""
    out = []
    for s, b in first_bars.items():
        a, uv = atrs.get(s), usual_vol.get(s)
        if not a or not uv or a < MIN_ATR or b["c"] < MIN_PRICE or b["c"] <= b["o"]:
            continue
        rv = b["v"] / uv
        if rv > MIN_RV:
            out.append((rv, s))
    out.sort(reverse=True)
    return out[:top_n]


def size(budget, price, atr, top_n=TOP_N):
    stop_dist = STOP_ATR * atr
    if stop_dist <= 0:
        return 0
    return math.floor(min(budget * RISK / stop_dist, budget / top_n / price))


class DayTrader:
    def __init__(self, api=None, clock=None):
        self.api = api or Alpaca(feed="iex")
        self.now = clock or (lambda: datetime.now(timezone.utc))
        self.reset()

    def reset(self):
        self.day = None
        self.prepared = self.placed = self.cancelled = self.flat = False
        self.atrs, self.usual, self.plan = {}, {}, {}
        self.start_pl = None
        self.checked_stranded = False

    # ------------------------------------------------------------ helpers
    def cid(self, sym, kind):
        return f"day-{kind}-{sym}-{self.now():%Y%m%d%H%M%S}"[:48]

    def my_orders(self):
        out = []
        for o in self.api.open_orders(nested=False):       # legs listed on their own, so stop losses show up
            if str(o.get("client_order_id", "")).startswith("day-") or o["symbol"] in self.plan:
                out.append(o)
        return out

    def my_positions(self):
        syms = {o["symbol"] for o in self.my_orders()} | set(self.plan)
        return [p for p in self.api.positions() if p["symbol"] in syms]

    def budget(self):
        return float(self.api.account()["equity"]) * S.ALLOC.get("day", 0)

    def recover(self, today):
        """After a restart during the day: rebuild today's plan from today's 'day-' orders."""
        start = datetime.combine(today, time(0, 0), ET)
        for o in self.api.orders(status="all", after=start):
            cid = str(o.get("client_order_id", ""))
            if cid.startswith("day-in-") and o["symbol"] not in self.plan:
                self.plan[o["symbol"]] = {"entry": float(o.get("stop_price") or 0), "stop": None,
                                          "qty": int(float(o["qty"])), "kind": "recovered", "protected": True}
        if self.plan:
            self.prepared = self.placed = True
            log(f"recovered today's plan for {sorted(self.plan)}")

    def stranded(self, today):
        """Positions from day trades of earlier days (should never exist): symbols bought by a 'day-' order in the
        last 7 days, still held, with no day trade today."""
        start = datetime.combine(today - timedelta(days=7), time(0, 0), ET)
        held = {p["symbol"] for p in self.api.positions()}
        last_day, last_other = {}, {}
        for o in self.api.orders(status="closed", after=start, nested=False):
            if o.get("side") != "buy" or not float(o.get("filled_qty") or 0):
                continue
            t = datetime.fromisoformat(str(o.get("filled_at") or o.get("created_at")).replace("Z", "+00:00"))
            book = last_day if str(o.get("client_order_id", "")).startswith("day-in") else last_other
            book[o["symbol"]] = max(book.get(o["symbol"], t), t)
        # a later buy by another strategy means the shares are theirs now: leave them
        return sorted(s for s, t in last_day.items() if s in held and s not in self.plan
                      and t.astimezone(ET).date() < today and last_other.get(s, t) <= t)

    # ------------------------------------------------------------ steps
    def prepare(self, today):
        held = {p["symbol"] for p in self.api.positions()}
        syms = [s for s in UNIVERSE if s not in held]
        try:
            daily = self.api.history_bars(syms, "1Day", self.now() - timedelta(days=45), self.now())
        except AlpacaError:
            daily = {}
        self.atrs = {s: atr14(b) for s, b in daily.items()}
        # usual first 5 minute volume over the last 14 sessions (IEX, same feed as live)
        days = sorted({b["t"].astimezone(ET).date() for bs in daily.values() for b in bs if b["t"].astimezone(ET).date() < today})[-14:]
        vols = {}
        for d in days:
            start = datetime.combine(d, time(9, 30), ET)
            bars = self.api.stock_bars(syms, "1Min", start, start + timedelta(minutes=5))
            for s, bs in bars.items():
                vols.setdefault(s, []).append(sum(b["v"] for b in bs))
        self.usual = {s: sum(v) / len(v) for s, v in vols.items() if len(v) >= 10 and sum(v) > 0}
        log(f"prepared {len(self.atrs)} ATRs, {len(self.usual)} volume baselines")

    def place(self, today):
        from switch import paused
        if paused():
            log("paused: no entries today")
            self.placed = True
            return
        budget = self.budget()
        if budget <= 0:
            log("day budget is 0, nothing to do")
            return
        start = datetime.combine(today, time(9, 30), ET)
        bars = self.api.stock_bars(list(self.usual), "1Min", start, start + timedelta(minutes=5))
        first = {}
        for s, bs in bars.items():
            bs = [b for b in bs if b["t"].astimezone(ET) < start + timedelta(minutes=5)]
            if len(bs) >= 3:
                first[s] = {"o": bs[0]["o"], "h": max(b["h"] for b in bs), "l": min(b["l"] for b in bs),
                            "c": bs[-1]["c"], "v": sum(b["v"] for b in bs)}
        picks = pick(first, self.usual, self.atrs)
        last = self.api.latest_prices([s for _, s in picks]) if picks else {}
        held = {p["symbol"] for p in self.api.positions()}
        pending = {o["symbol"] for o in self.api.open_orders(nested=False)}
        for rv, s in picks:
            hi, a = first[s]["h"], self.atrs[s]
            if s in held or s in pending or s in self.plan:     # never a second entry for the same stock
                continue
            if last.get(s, 0) > hi:
                log(f"skip {s}: already above its high {hi:.2f}")
                continue
            entry = round(hi + 0.01, 2)
            stop = round(entry - STOP_ATR * a, 2)
            qty = size(budget, entry, a)
            if qty < 1 or stop >= entry:
                continue
            order = {"symbol": s, "qty": str(qty), "side": "buy", "type": "stop", "stop_price": str(entry),
                     "time_in_force": "day", "client_order_id": self.cid(s, "in")}
            try:
                orders.server_submit(self.api, "day", dict(order, order_class="oto", stop_loss={"stop_price": str(stop)}),
                                     est_price=entry)
                kind = "oto"
            except AlpacaError as e:
                if "stop price must be greater" in str(e):    # it moved above the high in the meantime: same as the skip above
                    log(f"skip {s}: already above its high {hi:.2f}")
                    continue
                log(f"oto refused for {s} ({e.status}), using a plain stop and watching it")
                try:
                    orders.server_submit(self.api, "day", order, est_price=entry)
                except AlpacaError as e2:
                    log(f"skip {s}: entry refused ({e2.status}) {str(e2)[:120]}")
                    continue
                kind = "watch"
            self.plan[s] = {"entry": entry, "stop": stop, "qty": qty, "kind": kind, "protected": kind == "oto"}
            log(f"buy stop {s} x{qty} at {entry} stop {stop} (rel volume {rv:.1f}, {kind})")

    def protect(self):
        """For plain stop entries: put the stop loss in as soon as the entry fills."""
        if not any(p["kind"] == "watch" and not p["protected"] for p in self.plan.values()):
            return
        pos = {p["symbol"]: p for p in self.api.positions()}
        for s, p in self.plan.items():
            if p["kind"] == "watch" and not p["protected"] and s in pos:
                qty = int(float(pos[s]["qty"]))
                orders.server_submit(self.api, "day", dict(symbol=s, qty=str(qty), side="sell", type="stop",
                                                          stop_price=str(p["stop"]), time_in_force="day",
                                                          client_order_id=self.cid(s, "sl")))
                p["protected"] = True
                log(f"stop loss placed for {s} at {p['stop']}")

    def cancel_entries(self):
        for o in self.my_orders():
            if o["side"] == "buy":
                try:
                    self.api.cancel_order(o["id"])
                except AlpacaError:
                    pass
        log("cancelled entry orders that never triggered")

    def flatten(self):
        for o in self.my_orders():
            try:
                self.api.cancel_order(o["id"])
            except AlpacaError:
                pass
        _time.sleep(2)
        for p in self.api.positions():
            if p["symbol"] in self.plan:
                try:
                    orders.server_close(self.api, "day", p["symbol"])
                    log(f"sold {p['symbol']} at the end of the day")
                except AlpacaError as e:
                    log(f"could not sell {p['symbol']}: {e}")
        _time.sleep(3)
        left = [p["symbol"] for p in self.api.positions() if p["symbol"] in self.plan]
        if left:
            log(f"still holding {left} after the end of day sell; trying again")
        return not left

    def realized_today(self):
        """Profit of today's closed day trades, from filled 'day-' orders and the sells that closed them."""
        start = datetime.combine(self.day or self.now().astimezone(ET).date(), time(0, 0), ET)
        flow = {}
        for o in self.api.orders(status="closed", after=start, nested=False):
            if o["symbol"] not in self.plan or not float(o.get("filled_qty") or 0):
                continue
            v = float(o["filled_qty"]) * float(o.get("filled_avg_price") or 0)
            flow[o["symbol"]] = flow.get(o["symbol"], 0) + (v if o["side"] == "sell" else -v)
        held = {p["symbol"] for p in self.api.positions()}
        return sum(v for s, v in flow.items() if s not in held)

    def loss_limit_hit(self):
        if _time.time() - getattr(self, "_ll_checked", 0) < 60:
            return False
        self._ll_checked = _time.time()
        mine = [p for p in self.api.positions() if p["symbol"] in self.plan]
        pl = sum(float(p.get("unrealized_pl") or 0) for p in mine) + self.realized_today()
        if pl < -DAILY_LOSS_LIMIT * self.budget():
            if "paper" in getattr(self.api, "base", "paper"):          # paper test: keep trading, we want the data; the limit is for real money
                if not getattr(self, "_ll_logged", False):
                    log(f"daily loss limit would have stopped entries now ({pl:,.0f}); paper, so trading on")
                    self._ll_logged = True
                return False
            log(f"daily loss limit hit ({pl:,.0f}): no new entries today")
            return True
        return False

    # ------------------------------------------------------------ main step
    def step(self):
        """Called every few seconds. Returns seconds to sleep."""
        clock = self.api.clock()
        now = self.now().astimezone(ET)
        today = now.date()
        if self.day != today:
            self.reset()
            self.day = today
            if clock["is_open"] and now.time() > time(9, 36):
                self.recover(today)
        if not clock["is_open"]:
            if not self.prepared and now.time() >= time(9, 0) and now.time() < time(9, 30) and S.ALLOC.get("day", 0) > 0:
                self.prepare(today)
                self.prepared = True
            return 20
        close_et = datetime.fromisoformat(clock["next_close"]).astimezone(ET)
        exit_at = min(datetime.combine(today, EXIT_AT, ET), close_et - timedelta(minutes=15))
        t = now.time()
        if S.ALLOC.get("day", 0) <= 0:
            return 60
        if not self.prepared:
            self.prepare(today)
            self.prepared = True
        if not getattr(self, "checked_stranded", False) and t >= time(9, 30, 30):
            self.checked_stranded = True
            for s in self.stranded(today):
                orders.server_close(self.api, "day", s)
                log(f"sold {s}: left over from an earlier day's day trade")
        if not self.placed and time(9, 35, 5) <= t < time(9, 40):
            self.placed = True                     # first: an error inside must never lead to a second round of entries
            try:
                self.place(today)
            except Exception:
                if not self.my_orders():           # failed before any order went in: allowed to try again until 9:40
                    self.placed = False
                raise
        if self.placed and not self.flat:
            self.protect()
        if self.placed and not self.cancelled and (t >= ENTRY_END or self.loss_limit_hit()):
            self.cancel_entries()
            self.cancelled = True
        if not self.flat and now >= exit_at:
            self.flat = self.flatten()             # flat only once the broker shows no day positions; retried until then
            if not self.flat and now >= close_et - timedelta(minutes=5):
                raise RuntimeError("day trading positions still open 5 minutes before the close")
        if time(9, 34) <= t < time(9, 41) or (self.placed and not self.flat):
            return 2
        return 15
