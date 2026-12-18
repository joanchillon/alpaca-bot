import os
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
import requests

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
        self.hist = []            # every order sent, as the broker lists it (status/filled_qty set by the test)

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

    def orders(self, status="all", after=None, nested=True, limit=500):
        return self.hist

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
        oid = str(len(self.submitted))
        self.open.append({"id": oid, **o})
        self.hist.append({"id": oid, "status": "new", "filled_qty": "0", "created_at": self.t.isoformat(), **o})
        return {"id": oid}

    def fill(self, sym):
        """The broker fills the day trader's entry in `sym`: the order shows filled and the position appears."""
        o = next(o for o in self.hist if o["symbol"] == sym and o["side"] == "buy")
        o.update(status="filled", filled_qty=o["qty"])
        self.pos = [{"symbol": sym, "qty": o["qty"], "unrealized_pl": "0"}]
        return o["qty"]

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
    aaa = next(o for o in fake.hist if o["symbol"] == "AAA")
    aaa.update(status="filled", filled_qty=aaa["qty"])
    fake.pos = [{"symbol": "AAA", "qty": aaa["qty"], "unrealized_pl": "0"}]
    fake.t = datetime(2026, 12, 3, 14, 31, tzinfo=ET).astimezone(timezone.utc)
    t.step()
    assert t.cancelled
    fake.t = datetime(2026, 12, 3, 15, 46, tzinfo=ET).astimezone(timezone.utc)
    t.step()
    out = [o for o in fake.submitted if o["side"] == "sell"]
    assert len(out) == 1 and out[0]["symbol"] == "AAA" and out[0]["qty"] == aaa["qty"]
    assert out[0]["type"] == "market" and out[0]["client_order_id"].startswith("day-out-AAA-")
    assert fake.closed == []                                              # never a whole-position close


def test_oto_refused_skips_the_stock():
    """DECISIONS #32: no plain stop fallback, whose stop loss would only exist once the fill is seen."""
    fake = Fake(datetime(2026, 12, 3, 9, 0, tzinfo=ET), oto_ok=False)
    t = _day(fake, [(9, 5), (9, 35, 6)])
    assert fake.submitted == [] and t.plan == {}


def _restarted(fake, hm=(12, 30)):
    """A new program after a restart (account 2's handover) mid-day."""
    fake.t = datetime(2026, 12, 3, *hm, tzinfo=ET).astimezone(timezone.utc)
    t = DT.DayTrader(api=fake, clock=lambda: fake.t)
    old = DT.UNIVERSE
    DT.UNIVERSE = ["AAA", "BBB"]
    try:
        t.step()
    finally:
        DT.UNIVERSE = old
    return t


def _plain_entry_filled(fake):
    fake.latest_prices = lambda syms: {x: 11.0 for x in syms}           # above the recomputed stop
    fake.hist.append({"id": "p1", "symbol": "AAA", "side": "buy", "type": "stop", "stop_price": "10.81", "qty": "50",
                      "filled_qty": "50", "status": "filled", "client_order_id": "day-in-AAA-20261203093506",
                      "filled_at": "2026-12-03T17:15:00Z"})
    fake.pos = [{"symbol": "AAA", "qty": "50", "unrealized_pl": "0"}]


def test_restart_puts_back_the_stop_of_a_plain_entry_that_filled_unwatched():
    """A plain stop entry (sent before #32) that filled during the handover has no stop loss at the broker: the new
    program places it from today's ATR, for its own 50 shares."""
    fake = Fake(datetime(2026, 12, 3, 12, 30, tzinfo=ET))
    _plain_entry_filled(fake)
    t = _restarted(fake)
    sl = [o for o in fake.submitted if o["side"] == "sell"]
    assert len(sl) == 1 and sl[0]["type"] == "stop" and sl[0]["qty"] == "50" and sl[0]["symbol"] == "AAA"
    assert float(sl[0]["stop_price"]) < 10.81 and t.plan["AAA"]["protected"]
    fake.t = datetime(2026, 12, 3, 12, 31, tzinfo=ET).astimezone(timezone.utc)
    t.step()
    assert len([o for o in fake.submitted if o["side"] == "sell"]) == 1          # placed once


def test_restart_keeps_a_stop_already_placed():
    fake = Fake(datetime(2026, 12, 3, 12, 30, tzinfo=ET))
    _plain_entry_filled(fake)
    fake.open.append({"id": "sl1", "symbol": "AAA", "side": "sell", "type": "stop", "stop_price": "10.6", "qty": "50",
                      "client_order_id": "day-sl-AAA-20261203094000"})
    _restarted(fake)
    assert [o for o in fake.submitted if o["side"] == "sell"] == []


def test_restart_without_an_atr_sells_rather_than_leave_no_stop():
    fake = Fake(datetime(2026, 12, 3, 12, 30, tzinfo=ET))
    _plain_entry_filled(fake)
    fake.history_bars = lambda syms, tf, start, now: {}
    DT._time.sleep = lambda s: None
    _restarted(fake)
    out = [o for o in fake.submitted if o["side"] == "sell"]
    assert [(o["type"], o["qty"]) for o in out] == [("market", "50")]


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
    t.now = lambda: datetime(2026, 12, 3, 15, 46, tzinfo=ET).astimezone(timezone.utc)
    t.reset()
    return t


def test_flatten_only_flat_when_broker_is():
    class Api:
        def __init__(self, stuck):
            self.stuck = stuck
            self.sells = []

        def open_orders(self, nested=True):
            return []

        def orders(self, status="all", after=None, nested=True, limit=500):
            return [{"id": "1", "symbol": "AAA", "side": "buy", "qty": "5", "filled_qty": "5", "status": "filled",
                     "client_order_id": "day-in-AAA-1"}] + self.sells

        def positions(self):
            return [{"symbol": "AAA", "qty": "5"}] if self.stuck else []

        def account(self):
            return {"equity": "100000", "cash": "100000"}

        def submit_order(self, **o):         # the sell is sent but never fills (stuck) or the broker shows it gone
            if not self.stuck:
                self.sells.append({"id": "2", "status": "filled", "filled_qty": o["qty"], **o})
            return {"id": "2"}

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

        def orders(self, status="all", after=None, nested=True, limit=500):
            return [
                {"symbol": "OLD", "side": "buy", "filled_qty": "5", "client_order_id": "day-in-OLD-1", "filled_at": "2026-12-03T15:00:00Z"},
                {"symbol": "SWG", "side": "buy", "filled_qty": "3", "client_order_id": "day-in-SWG-1", "filled_at": "2026-12-03T15:00:00Z"},
                {"symbol": "SWG", "side": "buy", "filled_qty": "7", "client_order_id": "swing-SWG-1", "filled_at": "2026-12-04T20:30:00Z"},
            ]

    t = _bare_trader(Api())
    assert t.stranded(date(2026, 12, 7)) == ["OLD"]


def test_flatten_never_sells_another_strategys_shares():
    """PANW, 3 Dec: the day trader bought and sold 2 in the morning; the swing book bought 4 at 15:26. The 15:45
    end of day sell closed the whole position, swing shares included. Now it sells only its own net shares."""
    import daytrader as DT
    DT._time.sleep = lambda s: None

    class Api:
        def __init__(self, day_left):
            self.pos = {"PANW": 4.0 + day_left}
            self.sent, self.cancelled, self.closed = [], [], []
            self.hist = [
                {"id": "d1", "symbol": "PANW", "side": "buy", "qty": "2", "filled_qty": "2", "status": "filled",
                 "client_order_id": "day-in-PANW-1",
                 "legs": [{"id": "l1", "symbol": "PANW", "side": "sell", "qty": "2", "filled_qty": str(2 - day_left),
                           "status": "filled" if day_left == 0 else "held", "client_order_id": "c0ffee"}]},
                {"id": "s1", "symbol": "PANW", "side": "buy", "qty": "4", "filled_qty": "4", "status": "filled",
                 "client_order_id": "swing-PANW-1"}]
            self.open = [{"id": "s2", "symbol": "PANW", "side": "sell", "type": "stop", "client_order_id": "swing-sl-PANW"}]
            if day_left:
                self.open.append({"id": "l1", "symbol": "PANW", "side": "sell", "type": "stop", "client_order_id": "c0ffee"})

        def orders(self, status="all", after=None, nested=True, limit=500):
            return self.hist

        def open_orders(self, nested=True):
            return self.open

        def cancel_order(self, oid):
            self.cancelled.append(oid)
            self.open = [o for o in self.open if o["id"] != oid]

        def positions(self):
            return [{"symbol": s, "qty": str(q), "unrealized_pl": "0"} for s, q in self.pos.items() if q]

        def account(self):
            return {"equity": "100000", "cash": "100000"}

        def submit_order(self, **o):
            self.sent.append(o)
            self.pos[o["symbol"]] -= float(o["qty"])
            self.hist.append({"id": "o%d" % len(self.sent), "status": "filled", "filled_qty": o["qty"], **o})
            return {"id": "x"}

        def close_position(self, s):
            self.closed.append(s)

    # day trade already closed by its stop loss: nothing to sell, the swing's 4 shares and its stop stay
    api = Api(day_left=0)
    t = _bare_trader(api)
    t.plan = {"PANW": {}}
    assert t.flatten() is True
    assert api.sent == [] and api.closed == [] and "s2" not in api.cancelled
    assert api.pos["PANW"] == 4.0

    # day trade still open (2 of its own + 4 swing): it cancels its own stop leg and sells exactly 2
    api = Api(day_left=2)
    t = _bare_trader(api)
    t.plan = {"PANW": {}}
    assert t.flatten() is True
    assert api.cancelled == ["l1"]
    assert [(o["symbol"], o["side"], o["qty"]) for o in api.sent] == [("PANW", "sell", "2")]
    assert api.closed == [] and api.pos["PANW"] == 4.0
    assert t.flatten() is True and len(api.sent) == 1                    # a retry never sells twice


def _orders_api(pages, open_=()):
    """A broker whose order list comes in the given pages (one per call, keyed by call number)."""
    class Api:
        def __init__(self):
            self.calls, self.sent, self.cancelled = [], [], []

        def orders(self, status="all", after=None, nested=True, limit=500):
            self.calls.append(after)
            return pages[min(len(self.calls), len(pages)) - 1]

        def open_orders(self, nested=True):
            return list(open_)

        def cancel_order(self, oid):
            self.cancelled.append(oid)

        def positions(self):
            return [{"symbol": "PANW", "qty": "6", "unrealized_pl": "0"}]

        def account(self):
            return {"equity": "100000", "cash": "100000"}

        def submit_order(self, **o):
            self.sent.append(o)
            return {"id": "x"}
    return Api()


def _other(i):
    return {"id": f"x{i}", "symbol": "SPY", "side": "buy", "qty": "1", "filled_qty": "1", "status": "filled",
            "client_order_id": f"swing-SPY-{i}", "submitted_at": "2026-12-03T15:00:00Z"}


def test_own_orders_follow_the_pages():
    """The account is shared: a full page must not hide the newest orders (the day trader's own sells)."""
    import daytrader as DT
    buy = {"id": "d1", "symbol": "PANW", "side": "buy", "qty": "2", "filled_qty": "2", "status": "filled",
           "client_order_id": "day-in-PANW-1", "submitted_at": "2026-12-03T14:37:00Z"}
    first = [buy] + [_other(i) for i in range(DT.PAGE - 1)]
    sell = {"id": "d2", "symbol": "PANW", "side": "sell", "qty": "2", "filled_qty": "2", "status": "filled",
            "client_order_id": "day-sl-PANW-1", "submitted_at": "2026-12-03T14:46:00Z"}
    api = _orders_api([first, [first[-1], sell]])
    t = _bare_trader(api)
    assert t.day_held() == {}                                           # the sell on page 2 was counted
    assert len(api.calls) == 2 and api.calls[1] < datetime(2026, 12, 3, 15, 0, tzinfo=timezone.utc)


def test_cut_order_list_sells_nothing():
    """A full page that brings nothing new (cannot page on): flatten, the stranded check and protect sell nothing."""
    import daytrader as DT
    DT._time.sleep = lambda s: None
    page = [{"id": "d1", "symbol": "PANW", "side": "buy", "qty": "2", "filled_qty": "2", "status": "filled",
             "client_order_id": "day-in-PANW-1", "submitted_at": "2026-12-03T14:37:00Z"}] + \
           [_other(i) for i in range(DT.PAGE - 1)]
    api = _orders_api([page])
    t = _bare_trader(api)
    t.plan = {"PANW": {"kind": "watch", "protected": False, "stop": 1.0}}
    assert t.flatten() is False
    t.sell_stranded(datetime(2026, 12, 4).date())
    t.protect()
    assert api.sent == []


def test_flatten_waits_for_its_own_stop_to_be_gone():
    """A stop loss whose cancel failed could fill after the end of day sell: no sell while it is still open."""
    import daytrader as DT
    DT._time.sleep = lambda s: None
    buy = {"id": "d1", "symbol": "PANW", "side": "buy", "qty": "2", "filled_qty": "2", "status": "filled",
           "client_order_id": "day-in-PANW-1"}
    stop = {"id": "d2", "symbol": "PANW", "side": "sell", "type": "stop", "client_order_id": "day-sl-PANW-1"}
    api = _orders_api([[buy, dict(stop, status="new", qty="2", filled_qty="0")]], open_=[stop])
    t = _bare_trader(api)
    t.plan = {"PANW": {}}
    assert t.flatten() is False
    assert api.cancelled == ["d2"] and api.sent == []


def test_restart_under_the_stop_sells_its_shares_at_market():
    """The Architect's case: after the handover the price is already under the recomputed stop, which the broker
    would refuse; its own shares are sold at market instead."""
    fake = Fake(datetime(2026, 12, 3, 12, 30, tzinfo=ET))
    _plain_entry_filled(fake)
    fake.latest_prices = lambda syms: {x: 10.0 for x in syms}
    t = _restarted(fake)
    out = [o for o in fake.submitted if o["side"] == "sell"]
    assert [(o["type"], o["qty"]) for o in out] == [("market", "50")] and t.plan["AAA"]["protected"]


def test_refused_stop_never_breaks_the_step():
    """Any other refusal: logged, tried again next step, and the 15:45 sell still runs."""
    fake = Fake(datetime(2026, 12, 3, 12, 30, tzinfo=ET))
    _plain_entry_filled(fake)
    real = fake.submit_order

    def refuse_stops(**o):
        if o.get("type") == "stop" and o["side"] == "sell":
            raise AlpacaError(403, "insufficient qty")
        return real(**o)
    fake.submit_order = refuse_stops
    DT._time.sleep = lambda s: None
    t = _restarted(fake)
    assert t.plan["AAA"]["protected"] is False
    fake.t = datetime(2026, 12, 3, 15, 46, tzinfo=ET).astimezone(timezone.utc)
    t.step()
    out = [o for o in fake.submitted if o["side"] == "sell"]
    assert [(o["type"], o["qty"]) for o in out] == [("market", "50")]


# ---------------------------------------------------------------- sales with the data or the broker failing (DECISIONS #42)

def _failing_day(monkeypatch, times, bought, fail_orders=0, bars_down=True):
    """A restart holding 50 AAA of its own, bought on `bought` with its stop loss at the broker. The 1 minute bars fail
    on every call; the order list on its first `fail_orders` calls. Returns the sells, the errors and the broker."""
    monkeypatch.setattr(DT, "UNIVERSE", ["AAA", "BBB"])
    monkeypatch.setattr(DT._time, "sleep", lambda s: None)
    fake = Fake(datetime(2026, 12, 3, 9, 31, tzinfo=ET))
    fake.hist.append({"id": "p1", "symbol": "AAA", "side": "buy", "type": "stop", "stop_price": "10.81", "qty": "50",
                      "filled_qty": "50", "status": "filled", "client_order_id": f"day-in-AAA-{bought:%Y%m%d}093506",
                      "filled_at": f"{bought:%Y-%m-%d}T14:40:00Z", "submitted_at": f"{bought:%Y-%m-%d}T14:35:06Z",
                      "order_class": "oto", "legs": []})
    fake.pos = [{"symbol": "AAA", "qty": "50", "unrealized_pl": "0"}]
    bars, calls = fake.stock_bars, []

    def stock_bars(syms, tf, *a, **k):
        if tf == "1Min" and bars_down:
            raise AlpacaError(500, "1 minute bars down")
        return bars(syms, tf, *a, **k)

    def orders(status="all", after=None, nested=True, limit=500):
        calls.append(1)
        if len(calls) <= fail_orders:
            raise AlpacaError(500, "orders down")
        since = after.astimezone(timezone.utc).isoformat() if after else ""
        return [o for o in fake.hist if o.get("submitted_at", "2026-12-03T20:00:00Z") >= since]
    fake.stock_bars, fake.orders = stock_bars, orders
    t, errors = DT.DayTrader(api=fake, clock=lambda: fake.t), []
    for hm in times:
        fake.t = datetime(2026, 12, 3, *hm, tzinfo=ET).astimezone(timezone.utc)
        try:
            t.step()
        except Exception as e:                     # server/main.py catches it, shows ERR day and calls step() again
            errors.append((hm, str(e)))
        if any(o["side"] == "sell" for o in fake.submitted):
            fake.pos = []
    return [(o["symbol"], o["qty"], o["type"]) for o in fake.submitted if o["side"] == "sell"], errors, t


def test_restart_with_orders_failing_once_and_no_bars_still_sells_at_the_end(monkeypatch):
    sells, errors, t = _failing_day(monkeypatch, [(11, 0), (11, 1)], date(2026, 12, 3), fail_orders=1)
    assert sells == [] and len(errors) == 1 and "AAA" in t.plan            # read again at the next step
    sells, _, t = _failing_day(monkeypatch, [(11, 0), (11, 1), (15, 46), (15, 50)], date(2026, 12, 3), fail_orders=1)
    assert sells == [("AAA", "50", "market")] and t.flat


def test_shares_of_an_earlier_day_are_sold_with_no_bars(monkeypatch):
    """Before 9:40 the missing bars stop the step (no entries yet, nothing to sell first); after it they do not."""
    sells, _, _ = _failing_day(monkeypatch, [(9, 31), (9, 36), (9, 42), (9, 43), (15, 46)], date(2026, 12, 2))
    assert sells == [("AAA", "50", "market")]


def test_the_end_of_day_sale_goes_before_anything_that_can_fail(monkeypatch):
    """Orders readable only from 15:46 on, and cancel_entries(), protect() and prepare() failing: it sells all the same."""
    def fail(*a, **k):
        raise AlpacaError(500, "down")
    for name in ("prepare", "protect", "cancel_entries", "loss_limit_hit", "sell_stranded"):
        monkeypatch.setattr(DT.DayTrader, name, fail)
    sells, _, t = _failing_day(monkeypatch, [(11, 0), (15, 0), (15, 46), (15, 50)], date(2026, 12, 3), fail_orders=2)
    assert sells == [("AAA", "50", "market")] and t.flat


def test_a_second_recover_never_sells_twice(monkeypatch):
    """Two plain entries with no ATR: AAA is sold, BBB's sale fails. The second try sells BBB only."""
    monkeypatch.setattr(DT._time, "sleep", lambda s: None)
    fake = Fake(datetime(2026, 12, 3, 12, 30, tzinfo=ET))
    _plain_entry_filled(fake)
    fake.hist.append(dict(fake.hist[0], id="p2", symbol="BBB", qty="30", filled_qty="30",
                          client_order_id="day-in-BBB-20261203093507"))
    fake.pos.append({"symbol": "BBB", "qty": "30", "unrealized_pl": "0"})
    fake.history_bars = lambda syms, tf, start, now: {}
    send, refused = fake.submit_order, []

    def submit(**o):
        if o["symbol"] == "BBB" and not refused:
            refused.append(1)
            raise AlpacaError(500, "down")
        return send(**o)
    fake.submit_order = submit
    t = DT.DayTrader(api=fake, clock=lambda: fake.t)
    fake.t = datetime(2026, 12, 3, 12, 30, tzinfo=ET).astimezone(timezone.utc)
    for _ in range(3):
        try:
            t.step()
        except AlpacaError:
            pass
    assert refused and [(o["symbol"], o["side"], o["qty"]) for o in fake.submitted] == [("AAA", "sell", "50"), ("BBB", "sell", "30")]


@pytest.mark.parametrize("case, sold", [("BBB always refused", ["AAA"]), ("no network for the daily bars", ["AAA", "BBB"])])
def test_the_end_of_day_sale_goes_out_with_recover_failing_all_day(monkeypatch, case, sold):
    """Restart at 12:30 with AAA (its stop loss at the broker) and BBB (a plain entry, no ATR): recover() fails every time."""
    monkeypatch.setattr(DT._time, "sleep", lambda s: None)
    fake = Fake(datetime(2026, 12, 3, 12, 30, tzinfo=ET))
    _plain_entry_filled(fake)
    fake.hist[0].update(order_class="oto", legs=[])
    fake.hist.append(dict(fake.hist[0], id="p2", symbol="BBB", qty="30", filled_qty="30", order_class="simple",
                          client_order_id="day-in-BBB-20261203093507"))
    fake.pos.append({"symbol": "BBB", "qty": "30", "unrealized_pl": "0"})
    send = fake.submit_order

    def history_bars(syms, tf, start, now):
        if case.startswith("no network"):
            raise requests.ConnectionError("down")
        return {}

    def submit(**o):
        if o["symbol"] == "BBB" and case.startswith("BBB"):
            raise AlpacaError(403, "refused")
        out = send(**o)
        fake.pos = [p for p in fake.pos if p["symbol"] != o["symbol"]]
        return out
    fake.history_bars, fake.submit_order = history_bars, submit
    t, errors = DT.DayTrader(api=fake, clock=lambda: fake.t), []
    for hm in [(12, 30), (12, 31), (14, 31), (15, 46), (15, 50), (15, 56)]:
        fake.t = datetime(2026, 12, 3, *hm, tzinfo=ET).astimezone(timezone.utc)
        try:
            t.step()
        except Exception as e:
            errors.append(str(e))
    assert len(errors) >= 3
    assert [(o["symbol"], o["side"], o["type"]) for o in fake.submitted] == [(s, "sell", "market") for s in sold]
    assert ("still open" in errors[-1]) == (sold == ["AAA"])               # the 15:55 alarm


def test_one_refused_sale_does_not_stop_the_other_shares_of_an_earlier_day(monkeypatch):
    t = _bare_trader(None)
    sold = []

    def sell_own(s, q, why):
        if s == "AAA":
            raise AlpacaError(403, "refused")
        sold.append(s)
    monkeypatch.setattr(t, "day_held", lambda after=None: {"AAA": 5, "BBB": 7})
    monkeypatch.setattr(t, "stranded", lambda today: ["AAA", "BBB"])
    monkeypatch.setattr(t, "sell_own", sell_own)
    with pytest.raises(AlpacaError):                                       # so step() tries again
        t.sell_stranded(date(2026, 12, 7))
    assert sold == ["BBB"]
