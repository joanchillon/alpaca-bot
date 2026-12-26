"""Raising cash for several purchases in one run (DECISIONS #45). On 2026-12-23 four swing buys each sold SGOV with
the same client order id: the broker refused all but the first (422) and the bot sold UUP and SH instead."""

import os
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import bot  # noqa: E402
import settings as S  # noqa: E402
import test_bot as TB  # noqa: E402
from alpaca_api import AlpacaError  # noqa: E402

NOW = datetime(2026, 12, 23, 15, 26, 55, tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)
PRICES = {"SGOV": 100.31, "UUP": 29.74, "SH": 33.43}
BUYS = [("PANW", 3, 496.33), ("V", 4, 440.94), ("RTX", 9, 208.81), ("VZ", 37, 50.86)]       # Dec 23


class Broker(TB.FakeApi):
    """Refuses a repeated client order id and a sale of more than is held, as Alpaca does; fills at once."""

    def __init__(self, held, spare=270.0):
        self.held = dict(held)
        super().__init__(NOW, positions=[
            {"symbol": s, "qty": str(q), "current_price": str(PRICES[s]), "market_value": str(q * PRICES[s]),
             "avg_entry_price": str(PRICES[s]), "asset_class": "us_equity"} for s, q in held.items()])
        self.cash = 100000 * sum(S.ALLOC.get(k, 0) for k in S.SWEEP_KEEP_FOR) + spare
        self.px = dict(PRICES, **{s: p for s, _, p in BUYS})
        self.ids = set()

    def account(self):
        return {"equity": "100000", "cash": str(self.cash), "options_trading_level": "2"}

    def submit_order(self, **o):
        if o["client_order_id"] in self.ids:
            raise AlpacaError(422, '{"code":40010001,"message":"client_order_id must be unique"}')
        sym, qty = o["symbol"], int(o["qty"])
        if o["side"] == "sell" and qty > self.held.get(sym, 0):
            raise AlpacaError(403, "insufficient qty available for order")
        self.ids.add(o["client_order_id"])
        sign = 1 if o["side"] == "sell" else -1
        self.held[sym] = self.held.get(sym, 0) - sign * qty
        self.cash += sign * qty * self.px[sym]
        return super().submit_order(**o)


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "DATA", str(tmp_path))
    monkeypatch.setattr(bot.time, "sleep", lambda s: None)
    monkeypatch.setattr(bot, "OWNED", {})
    return lambda held, **kw: bot.Ctx(Broker(held, **kw), NOW, {}, False)


def _sold(ctx, sym):
    return [o for o in ctx.api.submitted if o["side"] == "sell" and o["symbol"] == sym]


def _errors(ctx):
    return [r for r in ctx.log if str(r[-1]).startswith("error")]


def test_dec_23_four_purchases_sell_only_t_bills(make):
    ctx = make({"SGOV": 255, "UUP": 153, "SH": 137})
    for sym, qty, px in BUYS:
        assert ctx.buy("swing", sym, qty=qty, est_price=px)
    assert not _errors(ctx)
    assert len(_sold(ctx, "SGOV")) == 4
    assert not _sold(ctx, "UUP") and not _sold(ctx, "SH")       # the crisis sleeve is left alone
    ids = [o["client_order_id"] for o in ctx.api.submitted]
    assert len(ids) == len(set(ids)) and all(len(i) <= 48 for i in ids)
    assert ids[0] == "sweep-SGOV-20261223202655-swing-PANW"
    assert all(i.split("-")[0] in ("sweep", "swing") for i in ids)      # owner lookups read the first part


def test_same_sale_sent_again_keeps_its_id(make):
    """Not a counter: the sale for the same purchase, sent again in the run, is refused by the broker, not doubled."""
    ctx = make({"SGOV": 255})
    assert ctx.sell("sweep", "SGOV", 13, "cash", "swing-PANW")
    assert not ctx.sell("sweep", "SGOV", 13, "cash", "swing-PANW")
    assert ctx.api.held["SGOV"] == 242 and "must be unique" in _errors(ctx)[0][-1]


def test_never_sells_more_than_is_left(make):
    """The positions are from the start of the run: what earlier purchases sold is taken off."""
    ctx = make({"SGOV": 20, "UUP": 153})
    for sym, qty, px in BUYS[:3]:
        assert ctx.buy("swing", sym, qty=qty, est_price=px)
    assert not _errors(ctx)
    assert ctx.api.held["SGOV"] == 0 and _sold(ctx, "UUP")       # T-bills used up first, then the sleeve


def test_ordinary_ids_are_unchanged(make):
    ctx = make({"SGOV": 255})
    assert ctx._cid("swing", "PANW") == "swing-PANW-20261223202655"
    assert ctx._cid("crypto", "ETH/USD") == "crypto-ETHUSD-20261223202655"
