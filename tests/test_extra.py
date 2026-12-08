import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "server"))

import extra as X  # noqa: E402
import switch  # noqa: E402

ET = ZoneInfo("America/New_York")
DAY = datetime(2026, 12, 4).date()


class Api:
    def __init__(self, open_px, last, prev_close=100.0, held=None):
        self.open_px, self.last, self.prev_close, self.held = open_px, last, prev_close, held or {}
        from broker_book import Book
        self.orders, self.closed = Book(self.positions, ("gap", "lunch", "pmbo", "trend")), []

    def clock(self):
        return {"is_open": True}

    def account(self):
        return {"equity": "100000"}

    def positions(self):
        return [{"symbol": s, "qty": str(q)} for s, q in self.held.items()]

    def latest_prices(self, syms):
        return {s: self.last for s in syms}

    def stock_bars(self, syms, tf, start, end):
        t0 = datetime(DAY.year, DAY.month, DAY.day, 9, 30, tzinfo=ET)
        n = int((end.astimezone(ET) - t0).total_seconds() // 300)
        return {s: [{"t": t0 + timedelta(minutes=5 * i), "o": self.open_px, "h": self.open_px + 1, "l": self.open_px - 1,
                     "c": self.open_px} for i in range(max(n, 1))] for s in syms}

    def history_bars(self, syms, tf, start, now):
        return {s: [{"t": datetime(2026, 12, 3, tzinfo=ET), "c": self.prev_close}] for s in syms}

    def submit_order(self, **o):
        self.orders.append(o)

    def close_position(self, s):
        self.closed.append(s)


def at(cls, api, hh, mm, ss=30, monkeypatch=None):
    t = datetime(DAY.year, DAY.month, DAY.day, hh, mm, ss, tzinfo=ET)
    s = cls(api=api, clock=lambda: t)
    s.step()
    return s


def setup(monkeypatch):
    monkeypatch.setattr(X.S, "ALLOC", {"gap": 0.3, "lunch": 0.25, "pmbo": 0.25})
    monkeypatch.setattr(switch, "paused", lambda: False)


def test_gap_fade(monkeypatch):
    setup(monkeypatch)
    api = Api(open_px=99.0, last=99.0)                   # 1% gap down
    at(X.GapFade, api, 9, 36)
    assert api.orders[0]["symbol"] == "DIA" and api.orders[0]["side"] == "buy"
    api = Api(open_px=99.0, last=100.1, held={"DIA": 300})  # gap filled
    at(X.GapFade, api, 10, 0)
    assert [(o["symbol"], o["side"], o["qty"], o["type"]) for o in api.orders] == [("DIA", "sell", "300", "market")]
    assert api.closed == []                                   # its own shares, never a whole-position close


def test_lunch_dip_and_end_of_day(monkeypatch):
    setup(monkeypatch)
    api = Api(open_px=100.0, last=99.0)
    at(X.LunchDip, api, 11, 56)
    assert api.orders and api.orders[0]["symbol"] == "IWM"
    api = Api(open_px=100.0, last=99.0, held={"IWM": 10})
    at(X.LunchDip, api, 15, 51)
    assert [(o["symbol"], o["side"], o["qty"]) for o in api.orders] == [("IWM", "sell", "10")] and api.closed == []


def test_pm_breakout(monkeypatch):
    setup(monkeypatch)
    api = Api(open_px=100.0, last=102.0)                 # morning high 101
    at(X.PMBreakout, api, 13, 30)
    assert api.orders and api.orders[0]["symbol"] == "XLK"


def test_trend_day(monkeypatch):
    setup(monkeypatch)
    monkeypatch.setattr(X.S, "ALLOC", {"trend": 0.2})

    class Up(Api):
        def stock_bars(self, syms, tf, start, end):
            t0 = datetime(DAY.year, DAY.month, DAY.day, 9, 30, tzinfo=ET)
            return {s: [{"t": t0 + timedelta(minutes=5 * i), "o": 100 + i * 0.05, "h": 100.1 + i * 0.05,
                         "l": 99.9 + i * 0.05, "c": 100 + i * 0.05, "v": 1000} for i in range(42)] for s in syms}
    api = Up(open_px=100, last=102)
    at(X.TrendDay, api, 13, 1)
    assert api.orders and api.orders[0]["symbol"] == "QQQM"


def test_trend_day_scale_resets_each_day(monkeypatch):
    setup(monkeypatch)
    t = X.TrendDay.__new__(X.TrendDay)
    t.reset()
    t.scale = 1 / 3
    t.reset()
    assert t.scale == 1.0
