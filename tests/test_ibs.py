import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "server"))

import ibs as I  # noqa: E402

ET = ZoneInfo("America/New_York")


class Api:
    def __init__(self, day, end_low, held=0):
        self.day, self.end_low, self.held, self.orders = day, end_low, held, []

    def clock(self):
        return {"is_open": True, "next_close": datetime(self.day.year, self.day.month, self.day.day, 16, 0, tzinfo=ET).isoformat()}

    def stock_bars(self, syms, tf, start, end):
        t0 = datetime(self.day.year, self.day.month, self.day.day, 9, 30, tzinfo=ET)
        bars = []
        for i in range(78):
            p = 100 + i if i < 40 else (140 - (i - 40) * 1.2 if self.end_low else 140 + (i - 40) * 0.1)
            bars.append({"t": t0 + timedelta(minutes=5 * i), "o": p, "h": p + 0.2, "l": p - 0.2, "c": p})
        return {s: bars for s in syms}

    def positions(self):
        return [{"symbol": "IVV", "qty": str(self.held)}] if self.held else []

    def open_orders(self, nested=True):
        return []

    def account(self):
        return {"equity": "100000", "cash": "50000", "buying_power": "50000"}

    def latest_prices(self, syms):
        return {s: 500.0 for s in syms}

    def submit_order(self, **o):
        self.orders.append(o)


def run(api):
    t = datetime(api.day.year, api.day.month, api.day.day, 15, 46, tzinfo=ET)
    I.IBS(api=api, clock=lambda: t).step()


def test_buys_near_the_low():
    api = Api(datetime(2026, 12, 4).date(), end_low=True)
    run(api)
    assert api.orders and api.orders[0]["side"] == "buy" and api.orders[0]["symbol"] == "IVV"
    assert api.orders[0]["time_in_force"] == "cls" and api.orders[0]["qty"] == "20"   # 10% of 100k at $500


def test_sells_near_the_high_and_holds_otherwise():
    api = Api(datetime(2026, 12, 4).date(), end_low=False, held=20)
    run(api)
    assert api.orders and api.orders[0]["side"] == "sell" and api.orders[0]["qty"] == "20"
    api = Api(datetime(2026, 12, 4).date(), end_low=False, held=0)
    run(api)
    assert api.orders == []                     # near the high and not holding: nothing


# ---------------------------------------------------------------- early close and the exact window (DECISIONS #46)

class DayApi(Api):
    """A day that closes at `close` (hour): up to the middle of the day, then down to the low or on at the high.
    `skip`: bars missing from the start."""

    def __init__(self, day, end_low, close, held=0, skip=0):
        super().__init__(day, end_low, held)
        self.close, self.skip, self.t = close, skip, None

    def at(self, h, m, s=0):
        return datetime(self.day.year, self.day.month, self.day.day, h, m, s, tzinfo=ET)

    def clock(self):
        return {"is_open": self.at(9, 30) <= self.t < self.at(self.close, 0), "next_close": self.at(self.close, 0).isoformat()}

    def stock_bars(self, syms, tf, start, end):
        n = (self.close * 60 - 570) // 5
        half, bars = n // 2, []
        for i in range(n):
            p = 100 + i if i < half else (100 + half - (i - half) * 3 if self.end_low else 100 + half + (i - half) * 0.1)
            bars.append({"t": self.at(9, 30) + timedelta(minutes=5 * i), "o": p, "h": p + 0.2, "l": p - 0.2, "c": p})
        return {s: [b for b in bars[self.skip:] if b["t"] < self.t] for s in syms}

    def step(self, *times):
        prog = I.IBS(api=self, clock=lambda: self.t)
        for t in times:
            self.t = self.at(*t)
            prog.step()
        return [(o["side"], o["qty"], o["time_in_force"]) for o in self.orders]


XMAS_EVE, NORMAL = datetime(2026, 12, 24).date(), datetime(2026, 12, 23).date()


def test_early_close_buys_and_sells_before_that_close():
    """Dec 24, 2026 closed at 13:00: the fixed 15:45 window never came and nothing was decided."""
    assert DayApi(XMAS_EVE, True, 13).step((12, 46)) == [("buy", "20", "cls")]
    assert DayApi(XMAS_EVE, False, 13, held=6).step((12, 46)) == [("sell", "6", "cls")]


def test_early_close_decides_once_and_only_in_its_window():
    assert DayApi(XMAS_EVE, True, 13).step((12, 45, 29), (12, 49, 1), (15, 46)) == []
    assert len(DayApi(XMAS_EVE, True, 13).step((12, 45, 30), (12, 46), (12, 48))) == 1


def test_normal_day_window_is_the_same_as_before():
    for t, n in (((12, 46), 0), ((15, 45, 29), 0), ((15, 45, 30), 1), ((15, 49, 0), 1), ((15, 49, 1), 0)):
        assert len(DayApi(NORMAL, True, 16).step(t)) == n, t


def test_bars_needed():
    """A normal day still needs 60 of its 75 bars; an early close day the same share, 32 of 39."""
    assert len(DayApi(NORMAL, True, 16, skip=15).step((15, 46))) == 1
    assert DayApi(NORMAL, True, 16, skip=16).step((15, 46)) == []
    assert len(DayApi(XMAS_EVE, True, 13, skip=7).step((12, 46))) == 1
    assert DayApi(XMAS_EVE, True, 13, skip=8).step((12, 46)) == []
