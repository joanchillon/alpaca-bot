"""A 2.1b: the server programs (account 1 on Oracle, account 2 in day2.yml) send every order through orders.py,
in log mode. Same orders as before, with ENFORCE on or off, in each program's normal day; account 2's profile
(up to 2x during the day, momentum's short side by buying PSQ) passes the rules; an error of the gate lets the
order out in log mode."""

import csv
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

import orders
import risk
import settings as S
import switch

import daytrader as DT
import extra as X
import ibs as I
import momentum as M
import overnight as O
import test_daytrader as TD
import test_extra as TX
import test_ibs as TI
import test_momentum as TM
import test_overnight as TO

ET = ZoneInfo("America/New_York")
DAY2_ALLOC = {"day": 0.5, "momo": 0.8, "trend": 0.4, "spym": 0.3, "gap": 0.0, "lunch": 0.0, "pmbo": 0.0}


def _acct(equity=100000.0, buying_power=None):
    bp = equity if buying_power is None else buying_power
    return {"equity": str(equity), "cash": str(min(equity, bp)), "buying_power": str(bp)}


def _rows():
    p = os.path.join(orders.SERVER_LOG_DIR, "risk_log_server.csv")
    return list(csv.DictReader(open(p))) if os.path.exists(p) else []


# ---------------------------------------------------------------- one normal day per program

class DayFake(TD.Fake):
    bp = None

    def account(self):
        return _acct(buying_power=self.bp)


class MomoFake(TM.FakeApi):
    bp = None
    down = False

    def account(self):
        return _acct(buying_power=self.bp)

    def stock_bars(self, syms, tf, start, end=None):
        out = super().stock_bars(syms, tf, start, end)
        if self.down and tf != "1Day":           # today falls hard instead: momentum's short side (it buys PSQ)
            day = self.t.astimezone(ET).date()
            for b in out["QQQ"]:
                if b["t"].astimezone(ET).date() == day and b["o"] != 500:
                    b["c"] = b["h"] = b["l"] = b["o"] = 1000 - b["c"]
        return out

    def submit_order(self, **o):
        self.submitted.append(o)
        if o["side"] == "buy":
            self.pos = [{"symbol": o["symbol"], "qty": o["qty"]}]
        return {"id": "1"}


class XFake(TX.Api):
    def account(self):
        return _acct()


def _daytrader(oto_ok=True, bp=None):
    fake = DayFake(datetime(2026, 12, 3, 9, 0, tzinfo=ET), oto_ok=oto_ok)
    fake.bp = bp
    t = TD._day(fake, [(9, 5), (9, 35, 6)])
    fake.pos = [{"symbol": "AAA", "qty": "10", "unrealized_pl": "0"}]
    for hm in [(9, 50), (14, 31), (15, 46)]:
        fake.t = datetime(2026, 12, 3, *hm, tzinfo=ET).astimezone(timezone.utc)
        t.step()
    return fake.submitted, fake.closed


def _momentum(down=False, bp=None, key="momo"):
    api = MomoFake()
    api.down, api.bp = down, bp
    m = M.Momentum(api=api, clock=lambda: api.t, key=key) if key == "momo" else \
        M.Momentum(api=api, clock=lambda: api.t, symbol="QQQ", inverse="SH", key=key)
    for hm in [(9, 31), (10, 5, 30), (10, 35, 30), (15, 51)]:
        api.t = datetime(2026, 11, 27, *hm, tzinfo=ET).astimezone(timezone.utc)
        m.step()
    return api.submitted, api.closed


def _ibs(held=0):
    api = TI.Api(datetime(2026, 12, 4).date(), end_low=not held, held=held)
    TI.run(api)
    return api.orders, []


def _overnight(at_open=False):
    day = datetime(2026, 12, 4 if at_open else 3).date()
    api = TO.FakeApi(day, weak=set())
    if at_open:
        api.is_open = False
        api.pos = {"IWM": {"symbol": "IWM", "qty": "125", "market_value": "12500"}}
        TO.run(api, 9, 0)
        api.is_open = True
        TO.run(api, 9, 45)
    else:
        TO.run(api, 15, 46)
    return api.orders, api.closed


def _extra(monkeypatch):
    monkeypatch.setattr(switch, "paused", lambda: False)
    api = XFake(open_px=99.0, last=99.0)
    TX.at(X.GapFade, api, 9, 36)
    api2 = XFake(open_px=99.0, last=100.1, held={"DIA": 300})
    TX.at(X.GapFade, api2, 10, 0)
    return api.orders + api2.orders, api.closed + api2.closed


def _scenario(name, monkeypatch):
    monkeypatch.setattr(DT._time, "sleep", lambda s: None)       # the day trader waits for fills at the close
    if name.startswith("day2"):
        monkeypatch.setattr(S, "ALLOC", dict(DAY2_ALLOC, gap=0.3))
    else:
        monkeypatch.setattr(S, "OVERNIGHT_WEAK", None)
    return {"day": lambda: _daytrader(),
            "day_plain_stop": lambda: _daytrader(oto_ok=False),
            "momo": lambda: _momentum(),
            "ibs_buy": lambda: _ibs(),
            "ibs_sell": lambda: _ibs(held=20),
            "overnight_buy": lambda: _overnight(),
            "overnight_sell": lambda: _overnight(at_open=True),
            "day2_day": lambda: _daytrader(bp=200000.0),
            "day2_momo_long": lambda: _momentum(bp=200000.0),
            "day2_momo_short": lambda: _momentum(down=True, bp=200000.0),
            "day2_spym": lambda: _momentum(bp=200000.0, key="spym"),
            "day2_extra": lambda: _extra(monkeypatch)}[name]()


SCENARIOS = ["day", "day_plain_stop", "momo", "ibs_buy", "ibs_sell", "overnight_buy", "overnight_sell",
             "day2_day", "day2_momo_long", "day2_momo_short", "day2_spym", "day2_extra"]


@pytest.mark.parametrize("name", SCENARIOS)
def test_enforcing_sends_exactly_the_same_orders(name, monkeypatch):
    monkeypatch.setattr(orders, "ENFORCE", False)
    logged = _scenario(name, monkeypatch)
    monkeypatch.setattr(orders, "ENFORCE", True)
    enforced = _scenario(name, monkeypatch)

    def key(o):
        return {k: v for k, v in o.items() if k != "client_order_id"}
    assert [key(o) for o in enforced[0]] == [key(o) for o in logged[0]]
    assert enforced[1] == logged[1]
    assert logged[0] or logged[1]                         # the day did send orders
    assert _rows() == []                                  # none would have been blocked
    if name == "day2_momo_short":                         # the short side is a buy of the inverse fund
        assert [(o["symbol"], o["side"]) for o in logged[0]][0] == ("PSQ", "buy")
    if name == "day_plain_stop":                          # the plain stop and its stop loss both went through
        assert sorted(o["side"] for o in logged[0]) == ["buy", "buy", "sell"]


def test_day2_two_x_passes_the_rules(monkeypatch):
    """Account 2: day 0.5 + momo 0.8 + trend 0.4 + spym 0.3 of equity, up to 2x; the gate judges each order
    against its own share and the buying power left, not against 1x cash."""
    monkeypatch.setattr(S, "ALLOC", dict(DAY2_ALLOC))
    ctx = {"equity": 100000.0, "cash_left": 120000.0, "paused": False, "live": False, "age": 0.0}
    buy = {"symbol": "QQQ", "side": "buy", "qty": "160", "type": "market"}
    assert risk.reasons(buy, ctx, "momo", 80000.0, 0) == []
    assert any("cap" in r for r in risk.reasons(buy, ctx, "momo", 90000.0, 0))
    assert any("cash left" in r for r in risk.reasons(buy, dict(ctx, cash_left=50000.0), "momo", 80000.0, 0))


def test_overnight_cap_is_the_money_it_borrows():
    assert risk.cap_share("overnight") == pytest.approx(sum(S.ALLOC.get(k, 0) for k in S.OVERNIGHT_FUNDED_BY))


# ---------------------------------------------------------------- log mode and enforce mode at the door

class Door:
    def __init__(self, positions=(), account=None, fail=False):
        self.pos, self.acct, self.fail, self.sent, self.closed = list(positions), account or _acct(), fail, [], []

    def positions(self):
        if self.fail:
            raise RuntimeError("broker down")
        return self.pos

    def account(self):
        return self.acct

    def submit_order(self, **o):
        self.sent.append(o)
        return {"id": "1"}

    def close_position(self, s):
        self.closed.append(s)


BUY = {"symbol": "QQQ", "qty": "10", "side": "buy", "type": "market", "time_in_force": "day"}


def test_server_gate_error_in_log_mode_lets_the_order_out(monkeypatch):
    monkeypatch.setattr(orders, "ENFORCE", False)
    api = Door(fail=True)
    orders.server_submit(api, "momo", BUY, est_price=500.0)
    assert api.sent == [BUY]
    rows = _rows()
    assert len(rows) == 1 and rows[0]["mode"] == "would_risk_block" and "risk gate error: broker down" in rows[0]["reasons"]
    assert rows[0]["strategy"] == "main/momo"


def test_server_paused_entry_in_log_mode_goes_out_and_is_logged(monkeypatch):
    monkeypatch.setattr(orders, "ENFORCE", False)
    monkeypatch.setattr(switch, "paused", lambda: True)
    monkeypatch.setenv("BOT_PROFILE", "day2")
    api = Door()
    orders.server_submit(api, "momo", BUY, est_price=500.0)
    assert api.sent == [BUY] and "paused" in _rows()[0]["reasons"] and _rows()[0]["strategy"] == "day2/momo"


def test_server_enforcing_stops_entries_never_exits(monkeypatch):
    monkeypatch.setattr(orders, "ENFORCE", True)
    monkeypatch.setattr(switch, "paused", lambda: True)
    api = Door(positions=[{"symbol": "IVV", "qty": "20"}])
    with pytest.raises(orders.RiskBlocked):
        orders.server_submit(api, "momo", BUY, est_price=500.0)
    sell = {"symbol": "IVV", "qty": "20", "side": "sell", "type": "market", "time_in_force": "cls"}
    orders.server_submit(api, "ibs", sell)
    orders.server_close(api, "ibs", "IVV")
    assert api.sent == [sell] and api.closed == ["IVV"]
    assert [r["mode"] for r in _rows()] == ["blocked"]


def test_server_stock_short_is_flagged(monkeypatch):
    monkeypatch.setattr(orders, "ENFORCE", False)
    api = Door(positions=[{"symbol": "IVV", "qty": "5"}])
    orders.server_submit(api, "ibs", {"symbol": "IVV", "qty": "20", "side": "sell", "type": "market"})
    assert "short" in _rows()[0]["reasons"]


def test_server_log_is_ignored_by_git():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, ".gitignore"), encoding="utf-8") as f:
        assert "logs/" in f.read().split()
