"""
Day trading on the always-on server: opening range breakout on 'stocks in play'
(Zarattini & Aziz style, long only), the version the 1 minute backtest tested.

Each trading day (New York time):
  09:00  prepare: ATR(14) and the usual first 5 minute volume of every stock in the list
  09:35  pick the 10 stocks with the highest first 5 minute volume vs normal whose first
         5 minute bar closed up, and place a buy stop at that bar's high with a stop loss
         0.1 x ATR below. Skip any stock already above its high.
  14:30  cancel entry orders that never triggered
  15:45  sell what this strategy itself bought today (15 min before an early close)

Every order's client_order_id starts with "day-" so the 5 minute GitHub bot leaves it alone. The account is shared
with other strategies (the swing book can hold the same stock), so the day trader only ever cancels its own orders
and sells its own shares: what its 'day-in' entries bought minus what its own sells (stop loss legs, 'day-' orders)
sold. It never closes a whole position (DECISIONS #29).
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

from alpaca_api import Alpaca, AlpacaError, parse_time  # noqa: E402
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
PAGE = 500                # orders per page when the day trader reads its own orders back


class OrdersIncomplete(RuntimeError):
    """The order list could not be read in full: counting its own shares from it could overcount, so sell nothing."""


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
        self.to_recover = False

    # ------------------------------------------------------------ helpers
    def cid(self, sym, kind):
        return f"day-{kind}-{sym}-{self.now():%Y%m%d%H%M%S}"[:48]

    def _today_start(self):
        return datetime.combine(self.day or self.now().astimezone(ET).date(), time(0, 0), ET)

    def _own(self, after):
        """The day trader's own orders since `after`, legs flattened out: ('day-' orders, and the legs of 'day-'
        parents, whose client ids the broker makes up)."""
        out = []
        for o in self._all_orders(after):
            if str(o.get("client_order_id", "")).startswith("day-"):
                out.append(o)
                out.extend(o.get("legs") or [])
        return out

    def _all_orders(self, after):
        """Every order of the account since `after`, oldest first, following the pages. The account is shared, so a
        page can fill up: a cut list would miss the newest orders (its own sells) and overcount its shares. Each next
        page starts 1 s before the last order seen (Alpaca's `after` is exclusive, to the second) and repeats are
        dropped by id; a page with nothing new raises OrdersIncomplete."""
        out, seen = [], set()
        while True:
            raw = self.api.orders(status="all", after=after, nested=True, limit=PAGE)
            page = [o for o in raw if o.get("id") not in seen]
            out += page
            seen |= {o.get("id") for o in page}
            if len(raw) < PAGE:
                return out
            if not page or not raw[-1].get("submitted_at"):
                raise OrdersIncomplete(f"more than {PAGE} orders in one second, or no time to page on")
            after = parse_time(str(raw[-1]["submitted_at"])) - timedelta(seconds=1)

    def day_held(self, after=None):
        """Shares the day trader itself holds now, per symbol: bought by its entries minus sold by its own sells.
        A 'day-out' sell counts in full while it can still fill (so a retry never sells twice); every other order
        counts what filled."""
        held = {}
        for o in self._own(after or self._today_start()):
            q = float(o.get("filled_qty") or 0)
            if o.get("side") == "sell" and str(o.get("client_order_id", "")).startswith("day-out-") \
                    and o.get("status") not in ("canceled", "expired", "rejected"):
                q = float(o.get("qty") or 0)
            held[o["symbol"]] = held.get(o["symbol"], 0.0) + (q if o.get("side") == "buy" else -q)
        return {s: q for s, q in held.items() if q > 1e-9}

    def my_orders(self):
        """Open orders of the day trader only: never another strategy's order in the same stock."""
        try:
            own = {o.get("id") for o in self._own(self._today_start())}
        except OrdersIncomplete:            # without the list, only the orders it named itself (legs missed)
            own = set()
        return [o for o in self.api.open_orders(nested=False)          # legs listed on their own
                if str(o.get("client_order_id", "")).startswith("day-") or o.get("id") in own]

    def sell_own(self, symbol, qty, why):
        """Sell `qty` of the day trader's own shares (never more than the account holds). A sell up to what is held
        only reduces, so the gate never blocks it."""
        held = sum(float(p.get("qty") or 0) for p in self.api.positions() if p["symbol"] == symbol)
        qty = math.floor(min(qty, held) + 1e-9)
        if qty < 1:
            return 0
        orders.server_submit(self.api, "day", {"symbol": symbol, "qty": str(qty), "side": "sell", "type": "market",
                                               "time_in_force": "day", "client_order_id": self.cid(symbol, "out")})
        log(f"sold {qty} {symbol}: {why}")
        return qty

    def my_positions(self):
        syms = {o["symbol"] for o in self.my_orders()} | set(self.plan)
        return [p for p in self.api.positions() if p["symbol"] in syms]

    def budget(self):
        return float(self.api.account()["equity"]) * S.ALLOC.get("day", 0)

    def recover(self, today):
        """After a restart during the day: rebuild today's plan from today's 'day-' orders. An entry sent as an oto
        carries its stop loss at the broker. A plain stop entry (sent before DECISIONS #32) has its stop loss only
        once protect() sees the fill: if it filled while no program was running (account 2's handover, a restart),
        nothing protects it. So such an entry gets its stop loss again, from today's ATR; with no ATR, its own
        shares are sold rather than left without a stop."""
        start = datetime.combine(today, time(0, 0), ET)
        plain = []
        self.plan = {}                             # a second try starts again from the orders
        for o in self._all_orders(start):
            cid = str(o.get("client_order_id", ""))
            if cid.startswith("day-in-") and o["symbol"] not in self.plan:
                entry = float(o.get("stop_price") or 0)
                oto = o.get("order_class") == "oto" or bool(o.get("legs"))
                self.plan[o["symbol"]] = {"entry": entry, "stop": None, "qty": int(float(o["qty"])),
                                          "kind": "recovered" if oto else "watch", "protected": oto}
                if not oto:
                    plain.append(o["symbol"])
        if self.plan:
            self.prepared = self.placed = True
            log(f"recovered today's plan for {sorted(self.plan)}")
        if plain:
            stops = {o["symbol"] for o in self.my_orders() if o.get("side") == "sell" and o.get("type") == "stop"}
            try:
                daily = self.api.history_bars(plain, "1Day", self.now() - timedelta(days=45), self.now())
            except AlpacaError:
                daily = {}
            for s in plain:
                p = self.plan[s]
                if s in stops:                     # protect() placed it before the restart
                    p["protected"] = True
                    continue
                a = atr14([b for b in daily.get(s, []) if b["t"].astimezone(ET).date() < today])
                if a:
                    p["stop"] = round(p["entry"] - STOP_ATR * a, 2)
                    log(f"{s}: plain stop entry from before the restart, stop loss {p['stop']} to be placed")
                else:
                    p["protected"] = True          # nothing to place: sell its own shares, never leave them bare
                    held = self.day_held().get(s, 0)
                    if held:
                        self.sell_own(s, held, "no stop loss could be set after a restart")

    def stranded(self, today):
        """Positions from day trades of earlier days (should never exist): symbols bought by a 'day-' order in the
        last 7 days, still held, with no day trade today."""
        start = datetime.combine(today - timedelta(days=7), time(0, 0), ET)
        held = {p["symbol"] for p in self.api.positions()}
        last_day, last_other = {}, {}
        for o in self.api.orders(status="closed", after=start, nested=False):
            if o.get("side") != "buy" or not float(o.get("filled_qty") or 0):
                continue
            t = parse_time(str(o.get("filled_at") or o.get("created_at")))
            book = last_day if str(o.get("client_order_id", "")).startswith("day-in") else last_other
            book[o["symbol"]] = max(book.get(o["symbol"], t), t)
        # a later buy by another strategy means the shares are theirs now: leave them
        return sorted(s for s, t in last_day.items() if s in held and s not in self.plan
                      and t.astimezone(ET).date() < today and last_other.get(s, t) <= t)

    def sell_stranded(self, today):
        try:
            mine = self.day_held(datetime.combine(today - timedelta(days=7), time(0, 0), ET))
        except OrdersIncomplete as e:
            log(f"stranded check skipped, nothing sold: {e}")
            return
        error = None
        for s in self.stranded(today):
            if mine.get(s):
                try:
                    self.sell_own(s, mine[s], "left over from an earlier day's day trade")
                except Exception as e:             # one refused sale must not stop the others
                    log(f"could not sell {s}, left over from an earlier day: {e}")
                    error = e
        if error:
            raise error                            # step() tries again, and the heartbeat shows ERR day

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
                # no plain stop fallback (DECISIONS #32): its stop loss would exist only once protect() saw the fill,
                # so a fill while no program runs (account 2's handover, a restart) would be left without one
                log(f"skip {s}: oto refused ({e.status}) {str(e)[:120]}")
                continue
            self.plan[s] = {"entry": entry, "stop": stop, "qty": qty, "kind": kind, "protected": True}
            log(f"buy stop {s} x{qty} at {entry} stop {stop} (rel volume {rv:.1f}, {kind})")

    def protect(self):
        """For plain stop entries: put the stop loss in as soon as the entry fills."""
        if not any(p["kind"] == "watch" and not p["protected"] for p in self.plan.values()):
            return
        pos = {p["symbol"]: p for p in self.api.positions()}
        try:
            own = self.day_held()
        except OrdersIncomplete as e:
            log(f"stop losses not placed this time: {e}")
            return
        todo = [s for s, p in self.plan.items() if p["kind"] == "watch" and not p["protected"] and s in pos and own.get(s)]
        last = self.api.latest_prices(todo) if todo else {}
        for s in todo:
            p = self.plan[s]
            qty = int(min(float(pos[s]["qty"]), own[s]))                # its own shares, not another strategy's
            if qty < 1:
                p["protected"] = True
                continue
            try:
                if last.get(s) and last[s] <= p["stop"]:                 # already through its stop (after a restart)
                    raise AlpacaError(422, f"price {last[s]} at or under the stop {p['stop']}")
                orders.server_submit(self.api, "day", dict(symbol=s, qty=str(qty), side="sell", type="stop",
                                                          stop_price=str(p["stop"]), time_in_force="day",
                                                          client_order_id=self.cid(s, "sl")))
                p["protected"] = True
                log(f"stop loss placed for {s} at {p['stop']}")
            except AlpacaError as e:
                if e.status == 422 and "stop" in str(e).lower():        # the stop is already crossed: get out now
                    p["protected"] = True
                    log(f"{s}: stop loss {p['stop']} already crossed ({str(e)[:100]}), selling its own shares")
                    try:
                        self.sell_own(s, qty, "stop loss already crossed")
                    except AlpacaError as e2:
                        p["protected"] = False
                        log(f"could not sell {s}: {e2}; trying again")
                else:                                                   # anything else: try again next step
                    log(f"stop loss for {s} not placed ({e.status}): {str(e)[:120]}; trying again")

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
        try:
            own = self.day_held()
        except OrdersIncomplete as e:
            log(f"end of day sell skipped this time, nothing sold: {e}")
            return False
        # a stop loss whose cancel failed could still fill after the sell and sell twice: wait for it to be gone
        waiting = {o["symbol"] for o in self.my_orders() if o.get("side") == "sell"
                   and not str(o.get("client_order_id", "")).startswith("day-out-")}
        for s in sorted(waiting & set(own)):
            log(f"not selling {s} yet: its own stop loss is still open")
        for s, q in own.items():
            if s in waiting:
                continue
            try:
                self.sell_own(s, q, "end of the day")
            except AlpacaError as e:
                log(f"could not sell {s}: {e}")
        _time.sleep(3)
        held = {p["symbol"] for p in self.api.positions()}
        try:
            left = sorted(s for s in self.day_held() if s in held)
        except OrdersIncomplete:
            return False
        if left:
            log(f"still holding {left} after the end of day sell; trying again")
        return not left

    def realized_today(self):
        """Profit of today's closed day trades, from the day trader's own filled orders (other strategies' trades
        in the same stock never count)."""
        flow = {}
        for o in self._own(self._today_start()):
            if not float(o.get("filled_qty") or 0):
                continue
            v = float(o["filled_qty"]) * float(o.get("filled_avg_price") or 0)
            flow[o["symbol"]] = flow.get(o["symbol"], 0) + (v if o["side"] == "sell" else -v)
        open_ = self.day_held()
        return sum(v for s, v in flow.items() if s not in open_)

    def loss_limit_hit(self):
        if _time.time() - getattr(self, "_ll_checked", 0) < 60:
            return False
        self._ll_checked = _time.time()
        own = self.day_held()
        pl = self.realized_today()
        for p in self.api.positions():                 # only the day trader's share of a position shared with others
            q = float(p.get("qty") or 0)
            if p["symbol"] in own and q > 0:
                pl += float(p.get("unrealized_pl") or 0) * min(1.0, own[p["symbol"]] / q)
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
            self.to_recover = clock["is_open"] and now.time() > time(9, 36)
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
        # the end of day sale goes first: an error in anything below must never stop it (DECISIONS #42)
        if not self.flat and now >= exit_at:
            self.flat = self.flatten()             # flat only once the broker shows no day positions; retried until then
            if not self.flat and now >= close_et - timedelta(minutes=5):
                raise RuntimeError("day trading positions still open 5 minutes before the close")
        if self.to_recover:
            self.recover(today)                    # an error here is retried at the next step (DECISIONS #42)
            self.to_recover = False
        if not self.prepared and not self.placed and t < time(9, 40):      # only the entries need it
            self.prepare(today)
            self.prepared = True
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
        if not self.checked_stranded and t >= time(9, 30, 30) and not time(9, 34) <= t < time(9, 41):
            self.sell_stranded(today)              # an error here is retried, but not while the entries go in
            self.checked_stranded = True
        if time(9, 34) <= t < time(9, 41) or (self.placed and not self.flat):
            return 2
        return 15
