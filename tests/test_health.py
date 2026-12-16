import os
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import health  # noqa: E402

ET = ZoneInfo("America/New_York")


class Ctx:
    def __init__(self, now, positions, market_open, state=None, log=None):
        self.now = now
        self.now_et = now.astimezone(ET)
        self.positions = positions
        self.market_open = market_open
        self.state = state or {}
        self.log = log or []


OWN = {"IWM": "overnight", "QQQ": "momo", "AAPL": "daily", "BTCUSD": "crypto", "ETHUSD": "crypto"}


def owner(s, ac=""):
    return OWN.get(s, "manual")


def test_flags_problems(tmp_path):
    fills = tmp_path / "fills.csv"
    fills.write_text("time_utc,strategy,symbol,side,qty,price,value,order_id\n"
                     "2026-12-03 15:00:00,daily,AAPL,buy,100,190,19000,x\n")
    now = datetime(2026, 12, 4, 16, 0, tzinfo=timezone.utc)        # 11:00 New York, market open
    pos = {"IWM": {"market_value": "5000"}, "AAPL": {"market_value": "12000"}}
    ctx = Ctx(now, pos, True, log=[["2026-12-04 16:00:00", "calm", "SPY", "buy", 1, "", "", "", "", "error: 403"]])
    found = dict(health.check(ctx, owner, str(fills), "2026-12-04 15:00 vabc"))
    text = " ".join(found.values())
    assert "daily has lost $7,000" in text
    assert "still holding IWM after the open" in text
    assert "order for SPY failed" in text
    assert "not checked in" in text
    state = {}
    assert len(health.new_alerts(state, list(found.items()))) == 4
    assert health.new_alerts(state, list(found.items())) == []       # once only


def test_quiet_when_fine(tmp_path):
    now = datetime(2026, 12, 4, 16, 0, tzinfo=timezone.utc)
    ctx = Ctx(now, {"AAPL": {"market_value": "19500"}}, True)
    fills = tmp_path / "f.csv"
    fills.write_text("time_utc,strategy,symbol,side,qty,price,value,order_id\n2026-12-03 15:00:00,daily,AAPL,buy,100,190,19000,x\n")
    assert health.check(ctx, owner, str(fills), "2026-12-04 15:55 vabc") == []


def test_server_errors():
    t, errs = health.parse_seen("2026-12-04 15:55 vabc ERR momo,overnight")
    assert t.hour == 15 and errs == ["momo", "overnight"]


def test_options_checks(tmp_path):
    fills = tmp_path / "f.csv"
    fills.write_text("time_utc,strategy,symbol,side,qty,price,value,order_id\n")
    now = datetime(2026, 12, 4, 16, 0, tzinfo=timezone.utc)
    pos = {"BAC261231C00050000": {"qty": "-1", "market_value": "-50"},
           "SOFI270115P00012000": {"qty": "-1", "market_value": "-57"}}
    ctx = Ctx(now, pos, True)
    ctx.real_cash, ctx.sweep_value = 500.0, 0.0

    class Api:
        def option_events(self, after):
            return [{"id": "e1", "activity_type": "OPEXP", "symbol": "T261204P00025000", "date": "2026-12-04", "qty": "1"}]

        def orders(self, **k):
            return []
    ctx.api = Api()
    text = " ".join(m for _, m in health.check(ctx, lambda s, a="": "options", str(fills), "2026-12-04 15:55 vabc"))
    assert "not covered" in text and "need $1,200" in text and "expired" in text


@pytest.mark.usefixtures("crypto_share")
def test_no_phantom_loss_when_a_position_is_closed_this_run(tmp_path):
    """Regression (issue #3, 2026-12-05): crypto sold BTC in a run; the check dropped BTC from the holdings while its
    sale was not in fills.csv yet, and reported crypto down $3,720. Made up numbers below."""
    fills = tmp_path / "fills.csv"
    fills.write_text("time_utc,strategy,symbol,side,qty,price,value,order_id\n"
                     "2026-12-03 13:00:00,crypto,BTC/USD,buy,0.1,30000,3000,a\n"
                     "2026-12-04 23:00:00,crypto,ETH/USD,buy,2,1500,3000,b\n")
    now = datetime(2026, 12, 5, 13, 5, tzinfo=timezone.utc)
    start = {"BTCUSD": {"market_value": "2900"}, "ETHUSD": {"market_value": "2950"}}
    ctx = Ctx(now, {"ETHUSD": {"market_value": "2950"}}, False)      # BTC closed during this run
    ctx.start_positions = dict(start)
    found = dict(health.check(ctx, owner, str(fills), "2026-12-05 13:00 vabc"))
    assert not any(k.startswith("loss-crypto") for k in found)        # real result: -150, well inside the limit
    held = {"crypto": 2900 + 2950}
    assert round(health.strategy_pl(str(fills), held)["crypto"]) == -150
    # without the start snapshot (old behaviour) the closed BTC would vanish and look like a 3,050 loss
    old = Ctx(now, {"ETHUSD": {"market_value": "2950"}}, False)
    assert any(k.startswith("loss-crypto") for k in dict(health.check(old, owner, str(fills), "2026-12-05 13:00 vabc")))


def test_options_sold_to_open_count_as_money_in(tmp_path):
    fills = tmp_path / "fills.csv"
    fills.write_text("time_utc,strategy,symbol,side,qty,price,value,order_id\n"
                     "2026-12-03 16:40:00,options,XYZ270115P00012000,sell_short,1,0.40,40,a\n")
    # short put now worth 0.55 a share: the position's market value is -55, so the result is -15, not -95
    assert round(health.strategy_pl(str(fills), {"options": -55})["options"]) == -15
