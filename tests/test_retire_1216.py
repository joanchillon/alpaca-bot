"""Draft for the Dec 16 review (Joan decides): retire momentum, day, daily, swing, wheel, calm, pension and crypto
(Joan, Dec 7); keep IBS. Retiring = no new entries; positions already held leave by their own exit rules (calm/pension: sold at
the next end of day run, since their target becomes 0)."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

import settings as S
import strategies
import test_bot as TB

ET = ZoneInfo("America/New_York")
RETIRED = ("day", "momo", "daily", "swing", "options", "calm", "crypto")
KEPT = ("ibs",)
pytestmark = pytest.mark.live_settings
EOD = datetime(2026, 12, 2, 15, 32, tzinfo=ET).astimezone(timezone.utc)


def test_only_ibs_has_money():
    assert all(S.ALLOC[k] == 0 for k in RETIRED)
    assert all(S.ALLOC[k] > 0 for k in KEPT)
    assert S.ALLOC.get("overnight", 0) == 0 and sum(S.ALLOC[k] for k in S.OVERNIGHT_FUNDED_BY) == 0
    assert S.PENSION_ON is False
    assert sum(S.ALLOC.values()) <= 1.0


def test_no_new_entries_for_retired_sleeves(monkeypatch):
    monkeypatch.setattr(S, "DAILY_SPY_MAX_ABOVE", None)          # the fake market would otherwise block daily
    fake, _ = TB._run(EOD)
    who = [o["client_order_id"].split("-")[0] for o in fake.submitted if o["side"] == "buy"]
    assert not [w for w in who if w in RETIRED]


def test_held_positions_still_exit(monkeypatch):
    monkeypatch.setattr(S, "DAILY_SPY_MAX_ABOVE", None)
    monkeypatch.setattr(strategies, "daily_exit", lambda *a: "test exit")
    held = [{"symbol": "AAPL", "qty": "10", "avg_entry_price": "220", "market_value": "2230",
             "asset_class": "us_equity", "current_price": "223"}]
    fake, _ = TB._run(EOD, positions=held, state={"owned": {"AAPL": "daily"}})
    assert "AAPL" in fake.closed


def test_retired_calm_still_runs_while_it_holds_spy(monkeypatch):
    """calm/pension keeps running while it holds SPY; with a 0 share its target is 0, so its own rule sells it."""
    monkeypatch.setattr(strategies, "calm_should_hold", lambda closes: True)
    held = [{"symbol": "SPY", "qty": "5", "avg_entry_price": "600", "market_value": "3000",
             "asset_class": "us_equity", "current_price": "600"}]
    calls = []
    monkeypatch.setattr(strategies, "calm", lambda ctx: calls.append(ctx.positions_of("calm")))
    monkeypatch.setattr(strategies, "ALL", [(n, strategies.calm if n == "calm" else f) for n, f in strategies.ALL])
    TB._run(EOD, positions=held, state={"owned": {"SPY": "calm"}})
    assert calls and "SPY" in calls[0]                    # calm still runs while it holds SPY


def test_retired_strategy_with_nothing_held_is_skipped(monkeypatch):
    calls = []
    monkeypatch.setattr(strategies, "ALL", [("swing", lambda ctx: calls.append(1))])
    TB._run(EOD)
    assert calls == []


def test_held_crypto_still_exits(monkeypatch):
    monkeypatch.setattr(strategies, "crypto_state", lambda closes: "out")
    held = [{"symbol": "BTCUSD", "qty": "0.05", "avg_entry_price": "50000", "market_value": "2500",
             "asset_class": "crypto", "current_price": "50000"}]
    fake, _ = TB._run(EOD, positions=held, state={"owned": {"BTCUSD": "crypto"}})
    sold = [o for o in fake.submitted if o["side"] == "sell"] + [s for s in fake.closed if "BTC" in s]
    assert sold and not [o for o in fake.submitted if o["side"] == "buy" and o["client_order_id"].startswith("crypto-")]
