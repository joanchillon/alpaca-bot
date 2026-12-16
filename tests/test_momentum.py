import os
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, os.path.join(ROOT, "backtest"))

import momentum as M  # noqa: E402
import engine as E  # noqa: E402

ET = ZoneInfo("America/New_York")


def test_decide_rules():
    assert M.decide(None, 101, 100.5, 99.5, 100) == "enter_long"
    assert M.decide(None, 99, 100.5, 99.5, 100) == "enter_short"
    assert M.decide(None, 100, 100.5, 99.5, 100) is None
    assert M.decide("long", 100.8, 100.5, 99.5, 100.9) == "exit"      # under VWAP
    assert M.decide("long", 101, 100.5, 99.5, 100.9) is None
    assert M.decide("short", 99.6, 100.5, 99.5, 99.0) == "exit"       # back over the lower band
    assert M.bands(100, 99, 0.01) == (101.0, 99 * 0.99)


def test_live_rule_matches_backtest():
    """Same prices through the live decide() and the backtest engine give the same trades."""
    rng = np.random.default_rng(7)
    days = pd.bdate_range("2025-01-01", periods=40)
    idx, rows, dc, p = [], [], [], 100.0
    for d in days:
        ts = pd.date_range(d + pd.Timedelta(minutes=570), periods=78, freq="5min")
        c = p * np.exp(np.cumsum(rng.normal(0.0002, 0.002, 78)))
        o = np.r_[p * (1 + rng.normal(0, 0.003)), c[:-1]]
        p = c[-1]
        dc.append(c[-1])
        idx += list(ts)
        rows += list(zip(o, np.maximum(o, c) * 1.0005, np.minimum(o, c) * 0.9995, c, rng.integers(1000, 5000, 78)))
    df5 = pd.DataFrame(rows, columns=list("ohlcv"), index=pd.DatetimeIndex(idx)).astype(float)
    daily = pd.DataFrame({"o": dc, "h": dc, "l": dc, "c": dc, "v": 1.0}, index=days)
    _, bt = E.noise_momentum(df5, daily, {"short": True, "slip": 0})
    bt_days = {(r.date, r.side, r.entry_bar) for r in bt.itertuples()}

    live = set()
    for di in range(15, len(days)):
        hist = []
        for k in range(di - 14, di):
            g = df5[df5.index.normalize() == days[k]]
            hist.append({"open": g["o"].iloc[0], "closes": dict(enumerate(g["c"]))})
        sigma = M.noise_sigma(hist)
        g = df5[df5.index.normalize() == days[di]]
        o0, prev = g["o"].iloc[0], dc[di - 1]
        state = None
        for j in M.CHECK_BARS:
            sub = g.iloc[:j + 1]
            vwap = ((sub.h + sub.l + sub.c) / 3 * sub.v).sum() / sub.v.sum()
            up, lo = M.bands(o0, prev, sigma[j])
            a = M.decide(state, g["c"].iloc[j], up, lo, vwap)
            if a == "exit":
                state = None
            elif a in ("enter_long", "enter_short"):
                state = "long" if a == "enter_long" else "short"
                live.add((days[di], state, j))
    bt_days = {t for t in bt_days if t[0] >= days[15]}
    assert live == bt_days and len(live) > 3


class FakeApi:
    def __init__(self):
        self.t = None
        from broker_book import Book
        self.submitted, self.closed, self.pos = [], [], []
        self.orders = Book(self.positions, ("momo", "spym"))

    def account(self):
        return {"equity": "100000"}

    def clock(self):
        et = self.t.astimezone(ET)
        return {"is_open": (et.hour, et.minute) >= (9, 30) and et.hour < 16,
                "next_close": et.replace(hour=16, minute=0, second=0).isoformat()}

    def positions(self):
        return self.pos

    def latest_prices(self, syms):
        return {s: 40.0 for s in syms}

    def history_bars(self, syms, tf, start, now):
        return self.stock_bars(syms, tf, start)

    def stock_bars(self, syms, tf, start, end=None):
        out = []
        if tf == "1Day":
            for i in range(30):
                out.append({"t": datetime(2026, 11, 1, 5, tzinfo=timezone.utc) + timedelta(days=i),
                            "o": 500, "h": 505, "l": 495, "c": 500 + (i % 3), "v": 1e6})
            return {"QQQ": out}
        day0 = datetime(2026, 11, 10, tzinfo=ET).date()
        for k in range(20):
            d = day0 + timedelta(days=k)
            if d.weekday() > 4:
                continue
            today = d == self.t.astimezone(ET).date()
            for j in range(78):
                t = datetime.combine(d, datetime.min.time(), ET) + timedelta(minutes=570 + 5 * j)
                if t + timedelta(minutes=5) > self.t:
                    break
                px = 500 * (1 + (0.0004 * j if today else 0.001 * (j % 2)))   # today trends up hard
                out.append({"t": t.astimezone(timezone.utc), "o": 500 if j == 0 else px, "h": px, "l": px, "c": px, "v": 1000})
        return {"QQQ": [b for b in out if b["t"] >= start]}

    def submit_order(self, **o):
        self.submitted.append(o)
        if o["side"] == "buy":
            self.pos = [{"symbol": o["symbol"], "qty": o["qty"]}]
        elif o.get("time_in_force") != "cls":            # a market sell fills now; a closing order at the bell
            self.pos = []
        return {"id": "1"}

    def open_orders(self, nested=True):
        return []

    def close_position(self, s):
        self.closed.append(s)
        self.pos = []


def test_full_day_goes_long_on_trend_and_closes_at_bell():
    api = FakeApi()
    m = M.Momentum(api=api, clock=lambda: api.t)
    for hm in [(9, 31), (10, 5, 30), (10, 35, 30), (15, 51)]:
        api.t = datetime(2026, 11, 27, *hm, tzinfo=ET).astimezone(timezone.utc)
        m.step()
    buys = [o for o in api.submitted if o["side"] == "buy"]
    assert len(buys) == 1 and buys[0]["symbol"] == "QQQ" and buys[0]["client_order_id"].startswith("momo-")
    sells = [o for o in api.submitted if o["side"] == "sell"]
    assert len(sells) == 1 and sells[0]["time_in_force"] == "cls"


class LeftoverApi(FakeApi):
    """Dec 10: the closing sell filled 221 of 356 PSQ and the rest expired, so 135 were held overnight."""

    def __init__(self, extra=()):
        super().__init__()
        self.pos = [{"symbol": "PSQ", "qty": "135"}]
        self.book = [
            {"id": "b", "symbol": "PSQ", "side": "buy", "qty": "356", "filled_qty": "356", "status": "filled",
             "type": "market", "client_order_id": "momo-PSQ-20261210120522", "submitted_at": "2026-12-10T17:05:22Z"},
            {"id": "s", "symbol": "PSQ", "side": "sell", "qty": "356", "filled_qty": "221", "status": "expired",
             "type": "market", "client_order_id": "momo-PSQ-20261210154801", "submitted_at": "2026-12-10T20:48:01Z"},
            *extra]
        self.orders = lambda status="all", after=None, nested=True, limit=500: list(self.book)

    def submit_order(self, **o):
        self.submitted.append(o)
        self.book.append({"id": f"n{len(self.book)}", "symbol": o["symbol"], "side": o["side"], "qty": o["qty"],
                          "filled_qty": "0", "status": "accepted", "type": o["type"],
                          "client_order_id": o["client_order_id"], "submitted_at": self.t.isoformat()})
        return {"id": "n"}


def test_shares_left_from_yesterday_are_sold_at_the_open_once():
    api = LeftoverApi()
    m = M.Momentum(api=api, clock=lambda: api.t)
    for hm in [(9, 31), (9, 32)]:
        api.t = datetime(2026, 12, 11, *hm, tzinfo=ET).astimezone(timezone.utc)
        m.step()
    assert len(api.submitted) == 1
    o = api.submitted[0]
    assert (o["symbol"], o["side"], o["qty"], o["type"], o["time_in_force"]) == ("PSQ", "sell", "135", "market", "day")
    assert o["client_order_id"].startswith("momo-")


def test_after_a_restart_it_never_sells_todays_shares_as_leftover():
    """Restart at 11:00 after the leftover was sold at 9:31 and a new position bought at 10:05: nothing is sold."""
    sold = {"id": "x", "symbol": "PSQ", "side": "sell", "qty": "135", "filled_qty": "135", "status": "filled",
            "type": "market", "client_order_id": "momo-PSQ-20261211093100", "submitted_at": "2026-12-11T14:31:00Z"}
    bought = {"id": "y", "symbol": "PSQ", "side": "buy", "qty": "350", "filled_qty": "350", "status": "filled",
              "type": "market", "client_order_id": "momo-PSQ-20261211100520", "submitted_at": "2026-12-11T15:05:20Z"}
    api = LeftoverApi(extra=(sold, bought))
    api.pos = [{"symbol": "PSQ", "qty": "350"}]
    m = M.Momentum(api=api, clock=lambda: api.t)
    api.t = datetime(2026, 12, 11, 11, 0, tzinfo=ET).astimezone(timezone.utc)
    assert m.leftover(api.t.astimezone(ET).date()) == {}
    m.sell_leftover(api.t.astimezone(ET).date())
    assert api.submitted == []


def test_nothing_left_from_yesterday_sends_nothing_at_the_open():
    api = LeftoverApi()
    api.book[1].update(filled_qty="356", status="filled")
    api.pos = []
    m = M.Momentum(api=api, clock=lambda: api.t)
    api.t = datetime(2026, 12, 11, 9, 31, tzinfo=ET).astimezone(timezone.utc)
    m.step()
    assert api.submitted == []


# ---------------------------------------------------------------- a 0 share only exits (DECISIONS #39)

def no_share(monkeypatch):
    monkeypatch.setitem(M.S.ALLOC, "momo", 0.0)


def run(api, times, day=(2026, 11, 27)):
    m = M.Momentum(api=api, clock=lambda: api.t)
    for hm in times:
        api.t = datetime(*day, *hm, tzinfo=ET).astimezone(timezone.utc)
        m.step()


ALL_DAY = [(9, 31)] + [(10 + k // 2, 5 + 30 * (k % 2), 30) for k in range(12)] + [(15, 51), (15, 55)]


def test_zero_share_buys_nothing_on_a_day_it_would_have_bought(monkeypatch):
    api = FakeApi()
    run(api, ALL_DAY)
    assert [o["side"] for o in api.submitted][:1] == ["buy"]        # the same day with its share: it buys
    no_share(monkeypatch)
    api = FakeApi()
    run(api, ALL_DAY)
    assert api.submitted == [] and api.closed == []


def test_zero_share_sells_yesterdays_shares_at_the_open_once(monkeypatch):
    no_share(monkeypatch)
    api = LeftoverApi()
    run(api, [(9, 31), (9, 32)], day=(2026, 12, 11))
    run(api, [(9, 40)], day=(2026, 12, 11))                         # a restart does not sell them twice
    assert [(o["symbol"], o["side"], o["qty"], o["time_in_force"]) for o in api.submitted] == [("PSQ", "sell", "135", "day")]


def test_zero_share_still_exits_on_the_signal_and_does_not_buy_back(monkeypatch):
    """Holding PSQ on a day QQQ trends up: sold at the first check, and QQQ is not bought after it."""
    no_share(monkeypatch)
    api = FakeApi()
    api.pos = [{"symbol": "PSQ", "qty": "350"}]
    run(api, ALL_DAY)
    assert [(o["symbol"], o["side"], o["qty"], o["time_in_force"]) for o in api.submitted] == [("PSQ", "sell", "350", "day")]


def test_zero_share_sells_at_the_close_even_after_a_restart(monkeypatch):
    """Bought with its share, then the server restarts at 15:51 with the share at 0: the closing sell goes out."""
    api = FakeApi()
    run(api, [(9, 31), (10, 5, 30)])
    qty = api.submitted[0]["qty"]
    no_share(monkeypatch)
    run(api, [(15, 51)])
    assert [(o["symbol"], o["side"], o["qty"], o.get("time_in_force")) for o in api.submitted[1:]] == [("QQQ", "sell", qty, "cls")]


@pytest.mark.parametrize("share", [0.0, 0.15])
def test_closes_at_the_bell_with_its_data_down_all_day(monkeypatch, share):
    """Its 14 days of bars fail on every call: no buys, but what it holds goes out with the closing order, once."""
    monkeypatch.setitem(M.S.ALLOC, "momo", share)
    api = FakeApi()
    api.pos = [{"symbol": "QQQ", "qty": "20"}]

    def down(*a, **k):
        raise M.AlpacaError(500, "data down")
    api.history_bars = down
    m = M.Momentum(api=api, clock=lambda: api.t)
    errors = 0
    for hm in ALL_DAY:
        api.t = datetime(2026, 11, 27, *hm, tzinfo=ET).astimezone(timezone.utc)
        try:
            m.step()
        except M.AlpacaError:                 # server/main.py catches it, shows ERR momo and calls step() again
            errors += 1
    assert errors >= 12
    assert [(o["symbol"], o["side"], o["qty"], o["time_in_force"]) for o in api.submitted] == [("QQQ", "sell", "20", "cls")]
