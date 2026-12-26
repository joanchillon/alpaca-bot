import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "server"))

import overnight as O  # noqa: E402

ET = ZoneInfo("America/New_York")


class FakeApi:
    def __init__(self, day, weak):
        self.day, self.weak = day, weak
        from broker_book import Book
        self.orders, self.pos, self.is_open, self.closed = Book(self.positions, ("overnight",)), {}, True, []
        self.spy = 200.0

    def clock(self):
        nxt = self.day if not self.is_open else self.day + timedelta(days=1)
        return {"is_open": self.is_open, "next_open": datetime(nxt.year, nxt.month, nxt.day, 9, 30, tzinfo=ET).isoformat(),
                "next_close": datetime(self.day.year, self.day.month, self.day.day, 16, 0, tzinfo=ET).isoformat()}

    def history_bars(self, syms, tf, start, now):
        return self.stock_bars(syms, tf, start)

    def stock_bars(self, syms, tf, start, end):
        out = {}
        for s in syms:
            bars, t = [], datetime(self.day.year, self.day.month, self.day.day, 9, 30, tzinfo=ET)
            for i in range(78):
                p = 100 + (i if i < 40 else (80 - i) if s in self.weak else i)     # weak: rallies then sells off
                bars.append({"t": t + timedelta(minutes=5 * i), "o": p, "h": p + 0.5, "l": p - 0.5, "c": p})
            out[s] = bars
        return out

    def history_bars(self, syms, tf, start, now):
        return {"SPY": [{"t": datetime(2026, 1, 1, tzinfo=ET) + timedelta(days=i), "c": 100.0 + i * 0.1}
                        for i in range(250)]} if "SPY" in syms else {}

    def account(self):
        return {"equity": "100000", "cash": "50000", "buying_power": "50000"}

    def positions(self):
        return list(self.pos.values())

    def open_orders(self, nested=True):
        return []

    def latest_prices(self, syms):
        return {s: (self.spy if s == "SPY" else 100.0) for s in syms}

    def submit_order(self, **o):
        self.orders.append(o)

    def close_position(self, s):
        self.closed.append(s)


def run(api, hh, mm):
    t = datetime(api.day.year, api.day.month, api.day.day, hh, mm, tzinfo=ET)
    bot = O.Overnight(api=api, clock=lambda: t)
    bot.step()
    return bot


def test_buys_only_weak_closes_at_the_close(monkeypatch):
    monkeypatch.setattr(O.S, "OVERNIGHT_WEAK", 0.25)
    monkeypatch.setattr(O.S, "OVERNIGHT_FULL_BELOW", None)
    day = datetime(2026, 12, 3).date()
    api = FakeApi(day, weak={"IWM"})
    run(api, 15, 46)
    assert len(api.orders) == 1
    o = api.orders[0]
    assert o["symbol"] == "IWM" and o["side"] == "buy" and o["time_in_force"] == "cls"
    assert int(o["qty"]) == 125            # 25% of 100k (day + momo), split in two, at $100
    api2 = FakeApi(day, weak=set())
    run(api2, 15, 46)
    assert api2.orders == []
    api3 = FakeApi(day, weak={"IWM"})
    run(api3, 14, 0)                       # too early: nothing
    assert api3.orders == []


def test_sells_at_the_open():
    day = datetime(2026, 12, 4).date()
    api = FakeApi(day, weak=set())
    api.is_open = False
    api.pos = {"IWM": {"symbol": "IWM", "qty": "125", "market_value": "12500"}}
    run(api, 9, 0)
    assert api.orders and api.orders[0]["time_in_force"] == "opg" and api.orders[0]["side"] == "sell"
    api.is_open = True
    api.orders.clear()                     # the opening sell never happened
    run(api, 9, 45)                        # still held after the open (server was down): sell now
    assert [(o["symbol"], o["side"], o["qty"], o["type"]) for o in api.orders] == [("IWM", "sell", "125", "market")]
    assert api.closed == []


def test_range_position():
    bars = [{"h": 11, "l": 9, "c": 10}, {"h": 10, "l": 8, "c": 8.5}]
    assert abs(O.range_position(bars) - 1 / 6) < 1e-9


def test_every_night_buys_both(monkeypatch):
    monkeypatch.setattr(O.S, "OVERNIGHT_WEAK", None)
    api = FakeApi(datetime(2026, 12, 3).date(), weak=set())
    run(api, 15, 46)
    assert sorted(o["symbol"] for o in api.orders) == ["IWM", "QQQM"]
    assert all(o["time_in_force"] == "cls" for o in api.orders)


def test_no_overnight_in_a_downtrend(monkeypatch):
    monkeypatch.setattr(O.S, "OVERNIGHT_WEAK", None)
    api = FakeApi(datetime(2026, 12, 3).date(), weak=set())
    api.spy = 90.0                                   # far below its 200 day average
    run(api, 15, 46)
    assert api.orders == []


def test_half_size_after_strong_close(monkeypatch):
    monkeypatch.setattr(O.S, "OVERNIGHT_WEAK", None)
    monkeypatch.setattr(O.S, "OVERNIGHT_FULL_BELOW", 0.25)
    monkeypatch.setattr(O.S, "OVERNIGHT_ELSE_SIZE", 0.5)
    api = FakeApi(datetime(2026, 12, 3).date(), weak={"IWM"})
    run(api, 15, 46)
    q = {o["symbol"]: int(o["qty"]) for o in api.orders}
    assert q == {"IWM": 125, "QQQM": 62}


# ---------------------------------------------------------------- early close and the exact window (DECISIONS #47)

class DayApi(FakeApi):
    """A day that closes at `close` (hour). weak funds rise until midday, then fall to the low; the others keep
    rising. `skip`: bars missing from the start."""

    def __init__(self, day, weak, close, skip=0):
        super().__init__(day, weak)
        self.close, self.skip, self.t = close, skip, None

    def at(self, h, m, s=0):
        return datetime(self.day.year, self.day.month, self.day.day, h, m, s, tzinfo=ET)

    def clock(self):
        return dict(super().clock(), is_open=self.at(9, 30) <= self.t < self.at(self.close, 0),
                    next_close=self.at(self.close, 0).isoformat())

    def stock_bars(self, syms, tf, start, end):
        n = (self.close * 60 - 570) // 5
        half, out = n // 2, {}
        for s in syms:
            px = [100 + (i if i < half or s not in self.weak else 2 * half - i) for i in range(n)]
            bars = [{"t": self.at(9, 30) + timedelta(minutes=5 * i), "o": p, "h": p + 0.5, "l": p - 0.5, "c": p}
                    for i, p in enumerate(px)]
            out[s] = [b for b in bars[self.skip:] if b["t"] < self.t]
        return out

    def step(self, *times):
        prog = O.Overnight(api=self, clock=lambda: self.t)
        for t in times:
            self.t = self.at(*t)
            prog.step()
        return {o["symbol"]: (o["side"], o["qty"], o["time_in_force"]) for o in self.orders}


XMAS_EVE, NORMAL = datetime(2026, 12, 24).date(), datetime(2026, 12, 23).date()


def test_early_close_buys_before_that_close():
    """Dec 24, 2026 closed at 13:00: the fixed 15:45 window never came and nothing was decided."""
    assert DayApi(XMAS_EVE, {"IWM"}, 13).step((12, 46)) == {"IWM": ("buy", "125", "cls"), "QQQM": ("buy", "62", "cls")}


def test_early_close_decides_once_and_only_in_its_window():
    assert DayApi(XMAS_EVE, {"IWM"}, 13).step((12, 45, 19), (12, 49, 1), (15, 46)) == {}
    api = DayApi(XMAS_EVE, {"IWM"}, 13)
    api.step((12, 45, 20), (12, 46), (12, 48))
    assert len(api.orders) == 2                     # one per fund, once


def test_normal_day_window_is_the_same_as_before():
    for t, n in (((12, 46), 0), ((15, 45, 19), 0), ((15, 45, 20), 2), ((15, 49, 0), 2), ((15, 49, 1), 0)):
        assert len(DayApi(NORMAL, set(), 16).step(t)) == n, t


def test_bars_needed():
    """A normal day still needs 60 of its 75 bars; an early close day the same share, 32 of 39."""
    assert len(DayApi(NORMAL, set(), 16, skip=15).step((15, 46))) == 2
    assert DayApi(NORMAL, set(), 16, skip=16).step((15, 46)) == {}
    assert len(DayApi(XMAS_EVE, set(), 13, skip=7).step((12, 46))) == 2
    assert DayApi(XMAS_EVE, set(), 13, skip=8).step((12, 46)) == {}
