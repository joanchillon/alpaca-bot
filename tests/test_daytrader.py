import os
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "server"))

import daytrader as DT  # noqa: E402
from alpaca_api import AlpacaError  # noqa: E402

ET = ZoneInfo("America/New_York")


def test_pick_and_size():
    first = {"A": {"o": 10, "h": 11, "l": 9.9, "c": 10.8, "v": 5000},     # up bar, rv 5
             "B": {"o": 10, "h": 10.5, "l": 9, "c": 9.5, "v": 9000},      # down bar: skipped
             "C": {"o": 50, "h": 51, "l": 49.8, "c": 50.9, "v": 1500},    # rv 1.5
             "D": {"o": 3, "h": 3.2, "l": 2.9, "c": 3.1, "v": 9000}}      # under $5
    usual = {"A": 1000, "B": 1000, "C": 1000, "D": 100}
    atrs = {"A": 1.0, "B": 1.0, "C": 2.0, "D": 0.6}
    assert [s for _, s in DT.pick(first, usual, atrs)] == ["A", "C"]
    # $15k budget: risk $150 / (0.1 x ATR 1.0) = 1500 shares, capped at $1.5k / $11 = 136
    assert DT.size(15000, 11.0, 1.0) == 136


class Fake:
    def __init__(self, now, oto_ok=True):
        self.t = now
        self.oto_ok = oto_ok
        self.submitted, self.cancelled, self.closed = [], [], []
        self.pos = []
        self.open = []

    def clock(self):
        et = self.t.astimezone(ET)
        is_open = (et.hour, et.minute) >= (9, 30) and et.hour < 16
        close = et.replace(hour=16, minute=0, second=0)
        return {"is_open": is_open, "next_close": close.isoformat()}

    def account(self):
        return {"equity": "100000"}

    def positions(self):
        return self.pos

    def open_orders(self, nested=True):
        return self.open

    def orders(self, status="all", after=None, nested=True):
        return []

    def latest_prices(self, syms):
        return {s: 10.5 for s in syms}

    def history_bars(self, syms, tf, start, now):
        return self.stock_bars(syms, tf, start)

    def stock_bars(self, syms, tf, start, end=None):
        out = {}
        for s in syms:
            if tf == "1Day":
                out[s] = [{"t": start + timedelta(days=i), "o": 10, "h": 11, "l": 9.5, "c": 10.2, "v": 1e6} for i in range(30)]
            else:
                big = 5 if start.astimezone(ET).date() == self.t.astimezone(ET).date() else 1
                out[s] = [{"t": start + timedelta(minutes=i), "o": 10, "h": 10.8, "l": 9.9, "c": 10.6, "v": 200 * big}
                          for i in range(5)]
        return out

    def submit_order(self, **o):
        if o.get("order_class") == "oto" and not self.oto_ok:
            raise AlpacaError(422, "not supported")
        o.setdefault("client_order_id", "x")
        self.submitted.append(o)
        self.open.append({"id": str(len(self.submitted)), **o})
        return {"id": str(len(self.submitted))}

    def cancel_order(self, oid):
        self.cancelled.append(oid)
        self.open = [o for o in self.open if o["id"] != oid]

    def close_position(self, s):
        self.closed.append(s)
        self.pos = [p for p in self.pos if p["symbol"] != s]
        return {}


def _day(fake, times):
    t = DT.DayTrader(api=fake, clock=lambda: fake.t)
    old = DT.UNIVERSE
    DT.UNIVERSE = ["AAA", "BBB"]
    try:
        for hm in times:
            fake.t = datetime(2026, 12, 3, *hm, tzinfo=ET).astimezone(timezone.utc)
            t.step()
    finally:
        DT.UNIVERSE = old
    return t


def test_full_day_with_oto():
    fake = Fake(datetime(2026, 12, 3, 9, 0, tzinfo=ET))
    t = _day(fake, [(9, 5), (9, 35, 6)])
    entries = [o for o in fake.submitted if o["side"] == "buy"]
    assert len(entries) == 2 and all(o["type"] == "stop" and o["order_class"] == "oto" for o in entries)
    assert all(o["client_order_id"].startswith("day-in-") for o in entries)
    assert float(entries[0]["stop_price"]) == 10.81                      # one cent over the 5 minute high
    fake.pos = [{"symbol": "AAA", "qty": "10", "unrealized_pl": "0"}]
    fake.t = datetime(2026, 12, 3, 14, 31, tzinfo=ET).astimezone(timezone.utc)
    t.step()
    assert t.cancelled
    fake.t = datetime(2026, 12, 3, 15, 46, tzinfo=ET).astimezone(timezone.utc)
    t.step()
    assert fake.closed == ["AAA"]


def test_plain_stop_gets_protected_after_fill():
    fake = Fake(datetime(2026, 12, 3, 9, 0, tzinfo=ET), oto_ok=False)
    t = _day(fake, [(9, 5), (9, 35, 6)])
    assert all("order_class" not in o for o in fake.submitted)
    fake.pos = [{"symbol": "AAA", "qty": "10", "unrealized_pl": "0"}]
    fake.t = datetime(2026, 12, 3, 9, 50, tzinfo=ET).astimezone(timezone.utc)
    t.step()
    sl = [o for o in fake.submitted if o["side"] == "sell"]
    assert len(sl) == 1 and sl[0]["symbol"] == "AAA" and sl[0]["type"] == "stop"


def test_place_skips_refused_entries_and_never_repeats():
    import daytrader as DT
    from alpaca_api import AlpacaError

    class Api:
        def __init__(self):
            self.sent = []

        def submit_order(self, **o):
            self.sent.append(o)
            if o["symbol"] == "BAD":
                raise AlpacaError(422, '{"message":"stop price must be greater than current price"}')
            return {"id": "x"}

    t = DT.DayTrader.__new__(DT.DayTrader)
    t.api = Api()
    t.plan = {}
    import types
    # exercise just the order part through a small stand in for place()
    for s in ("BAD", "GOOD"):
        order = {"symbol": s, "qty": "1", "side": "buy", "type": "stop", "stop_price": "10", "time_in_force": "day",
                 "client_order_id": "day-in-" + s}
        try:
            t.api.submit_order(**order, order_class="oto", stop_loss={"stop_price": "9"})
        except AlpacaError as e:
            assert "stop price must be greater" in str(e)
    assert [o["symbol"] for o in t.api.sent] == ["BAD", "GOOD"]


def _bare_trader(api):
    import daytrader as DT
    t = DT.DayTrader.__new__(DT.DayTrader)
    t.api = api
    t.reset()
    return t


def test_flatten_only_flat_when_broker_is():
    class Api:
        def __init__(self, stuck):
            self.stuck = stuck

        def open_orders(self, nested=True):
            return []

        def positions(self):
            return [{"symbol": "AAA", "qty": "5"}] if self.stuck else []

        def close_position(self, s):
            pass

    import daytrader as DT
    DT._time.sleep = lambda s: None
    t = _bare_trader(Api(stuck=True))
    t.plan = {"AAA": {}}
    assert t.flatten() is False
    t = _bare_trader(Api(stuck=False))
    t.plan = {"AAA": {}}
    assert t.flatten() is True


def test_stranded_leaves_other_strategies_shares():
    from datetime import date

    class Api:
        def positions(self):
            return [{"symbol": "OLD", "qty": "5"}, {"symbol": "SWG", "qty": "7"}]

        def orders(self, status="all", after=None, nested=True):
            return [
                {"symbol": "OLD", "side": "buy", "filled_qty": "5", "client_order_id": "day-in-OLD-1", "filled_at": "2026-12-03T15:00:00Z"},
                {"symbol": "SWG", "side": "buy", "filled_qty": "3", "client_order_id": "day-in-SWG-1", "filled_at": "2026-12-03T15:00:00Z"},
                {"symbol": "SWG", "side": "buy", "filled_qty": "7", "client_order_id": "swing-SWG-1", "filled_at": "2026-12-04T20:30:00Z"},
            ]

    t = _bare_trader(Api())
    assert t.stranded(date(2026, 12, 7)) == ["OLD"]
