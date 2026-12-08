"""Server programs sell only their own shares in a shared account (server/own.py, DECISIONS #30)."""

import os
import sys
from datetime import datetime, timezone

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "server"))

import own as O  # noqa: E402
import extra as X  # noqa: E402
import test_extra as TX  # noqa: E402
import test_momentum as TM  # noqa: E402
import test_overnight as TO  # noqa: E402

NOW = datetime(2026, 12, 3, 20, 0, tzinfo=timezone.utc)


def _o(i, sym, side, qty, cid, filled=None, status="filled", t="2026-12-03T15:00:00Z"):
    return {"id": f"o{i}", "symbol": sym, "side": side, "qty": str(qty), "filled_qty": str(qty if filled is None else filled),
            "status": status, "client_order_id": cid, "submitted_at": t}


class Pages:
    def __init__(self, *pages):
        self.pages, self.calls = pages, []

    def orders(self, status="all", after=None, nested=True, limit=500):
        self.calls.append(after)
        return self.pages[min(len(self.calls), len(self.pages)) - 1]


def test_held_counts_only_its_own_orders():
    api = Pages([_o(1, "SPY", "buy", 10, "calm-SPY-1"),                  # the bot's calm: not spym's
                 _o(2, "SPY", "buy", 4, "spym-SPY-1"),
                 _o(3, "SPY", "sell", 1, "spym-SPY-2"),
                 _o(4, "SPY", "sell", 2, "spym-SPY-3", filled=0, status="new")])   # can still fill: counts in full
    assert O.held(api, "spym-", NOW) == {"SPY": 1.0}
    assert O.held(api, "momo-", NOW) == {}


def test_held_follows_the_pages_and_refuses_a_cut_list():
    first = [_o(0, "QQQ", "buy", 5, "momo-QQQ-1")] + [_o(i, "SPY", "buy", 1, f"calm-SPY-{i}") for i in range(1, O.PAGE)]
    api = Pages(first, [first[-1], _o(900, "QQQ", "sell", 5, "momo-QQQ-2", t="2026-12-03T19:00:00Z")])
    assert O.held(api, "momo-", NOW) == {}                               # its sell on page 2 was counted
    with pytest.raises(O.OrdersIncomplete):
        O.held(Pages(first), "momo-", NOW)                              # a full page with nothing new


class SharedMomo(TM.FakeApi):
    """spym trades SPY; the bot's calm holds 10 SPY of its own in the same account."""

    def __init__(self, spym_shares):
        super().__init__()
        self.pos = [{"symbol": "SPY", "qty": str(10 + spym_shares)}]
        self.spym_shares = spym_shares
        self.orders = lambda **k: [_o(1, "SPY", "buy", 10, "calm-SPY-1")] + \
            ([_o(2, "SPY", "buy", spym_shares, "spym-SPY-1")] if spym_shares else [])


@pytest.mark.parametrize("spym_shares", [0, 4])
def test_momentum_sells_only_its_own_shares_at_the_bell(spym_shares, monkeypatch):
    import momentum as M
    monkeypatch.setattr(M.S, "ALLOC", dict(M.S.ALLOC, spym=0.3))
    api = SharedMomo(spym_shares)
    api.t = datetime(2026, 12, 3, 15, 49, tzinfo=TM.ET).astimezone(timezone.utc)
    m = M.Momentum(api=api, clock=lambda: api.t, symbol="SPY", inverse="SH", key="spym")
    m.prepared = True
    m.day = api.t.astimezone(TM.ET).date()
    m.step()
    sells = [(o["symbol"], o["qty"]) for o in api.submitted if o["side"] == "sell"]
    assert sells == ([("SPY", "4")] if spym_shares else [])              # never calm's 10
    assert api.closed == []


def test_overnight_leaves_another_strategys_fund_alone():
    day = datetime(2026, 12, 4).date()
    api = TO.FakeApi(day, weak=set())
    api.orders.prefixes = ()                                             # the bot bought IWM, not overnight
    api.is_open = False
    api.pos = {"IWM": {"symbol": "IWM", "qty": "125", "market_value": "12500"}}
    TO.run(api, 9, 0)
    api.is_open = True
    TO.run(api, 9, 45)
    assert list(api.orders) == [] and api.closed == []


def test_extra_leaves_another_strategys_fund_alone(monkeypatch):
    TX.setup(monkeypatch)
    api = TX.Api(open_px=99.0, last=100.1, held={"DIA": 300})
    api.orders.prefixes = ()                                             # DIA is not the gap fade's
    TX.at(X.GapFade, api, 10, 0)
    assert not [o for o in api.orders if o["side"] == "sell"] and api.closed == []


def test_overnight_cut_order_list_sells_nothing_and_tries_again():
    day = datetime(2026, 12, 4).date()
    api = TO.FakeApi(day, weak=set())
    api.is_open = False
    api.pos = {"IWM": {"symbol": "IWM", "qty": "125", "market_value": "12500"}}

    def cut(**k):
        raise O.OrdersIncomplete("cut")
    api.orders.__class__ = type("CutBook", (type(api.orders),), {"__call__": lambda self, **k: cut()})
    import overnight as N
    n = N.Overnight(api=api, clock=lambda: datetime(2026, 12, 4, 9, 0, tzinfo=TO.ET).astimezone(timezone.utc))
    n.step()
    assert list(api.orders) == [] and n.sold is False


def test_unowned_shares_are_logged_once_a_day(capsys):
    O._noted.clear()
    pos = [{"symbol": "SPY", "qty": "10"}, {"symbol": "SH", "qty": "3"}, {"symbol": "QQQ", "qty": "5"}]
    assert O.note_unowned(pos, ("SPY", "SH"), {"SH": 3.0}, "spym", NOW) == ["SPY"]
    O.note_unowned(pos, ("SPY", "SH"), {"SH": 3.0}, "spym", NOW)
    assert capsys.readouterr().out.count("SPY is held") == 1


def test_momentum_sends_no_zero_share_closing_order(monkeypatch):
    import momentum as M
    monkeypatch.setattr(M.S, "ALLOC", dict(M.S.ALLOC, spym=0.3))
    api = SharedMomo(0)
    api.pos = [{"symbol": "SPY", "qty": "10.5"}]
    api.orders = lambda **k: [_o(1, "SPY", "buy", 10, "calm-SPY-1"), _o(2, "SPY", "buy", 0.5, "spym-SPY-1")]
    api.t = datetime(2026, 12, 3, 15, 49, tzinfo=TM.ET).astimezone(timezone.utc)
    m = M.Momentum(api=api, clock=lambda: api.t, symbol="SPY", inverse="SH", key="spym")
    m.prepared, m.day = True, api.t.astimezone(TM.ET).date()
    m.step()
    assert api.submitted == []


def test_a_waiting_stop_loss_is_not_a_sale():
    api = Pages([_o(1, "PANW", "buy", 2, "day-in-PANW-1"),
                 dict(_o(2, "PANW", "sell", 2, "day-sl-PANW-1", filled=0, status="held"), type="stop"),
                 dict(_o(3, "QQQ", "sell", 3, "momo-QQQ-2", filled=0, status="new"), type="market")])
    assert O.held(api, "day-", NOW) == {"PANW": 2.0}
