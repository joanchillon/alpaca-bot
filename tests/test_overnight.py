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
        return {"is_open": self.is_open, "next_open": datetime(nxt.year, nxt.month, nxt.day, 9, 30, tzinfo=ET).isoformat()}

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
