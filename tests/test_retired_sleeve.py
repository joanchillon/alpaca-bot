"""A strategy with a 0 share opens nothing new, and still runs its own exits while it holds something (DECISIONS #38).
The Dec 16 review retires only crypto so far (Joan, Dec 7)."""
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

import settings as S
import strategies
import test_bot as TB

ET = ZoneInfo("America/New_York")
EOD = datetime(2026, 12, 2, 15, 32, tzinfo=ET).astimezone(timezone.utc)
WEEKEND = datetime(2026, 12, 5, 12, 0, tzinfo=ET).astimezone(timezone.utc)
BTC = {"symbol": "BTCUSD", "qty": "0.05", "avg_entry_price": "50000", "market_value": "2500",
       "asset_class": "crypto", "current_price": "50000"}
AAPL = {"symbol": "AAPL", "qty": "10", "avg_entry_price": "220", "market_value": "2230",
        "asset_class": "us_equity", "current_price": "223"}


def test_only_crypto_is_retired():
    assert S.ALLOC == {"day": 0.10, "momo": 0.15, "daily": 0.14, "swing": 0.19, "crypto": 0.0, "options": 0.10,
                       "calm": 0.12, "ibs": 0.10, "overnight": 0.0}
    assert S.PENSION_ON is True


def test_account_2_shares_do_not_change():
    code = "import settings as S; print({k: v for k, v in S.ALLOC.items() if v})"
    out = subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(os.path.abspath(S.__file__)),
                         env=dict(os.environ, BOT_PROFILE="day2"), capture_output=True, text=True, check=True).stdout
    assert out.strip() == "{'day': 0.5, 'momo': 0.8, 'trend': 0.4, 'spym': 0.3}"


def test_crypto_with_nothing_held_is_skipped_and_buys_nothing():
    fake, _ = TB._run(WEEKEND, is_open=False)             # with a 10% share this same run buys all three coins
    assert fake.submitted == [] and fake.closed == []


def test_held_crypto_leaves_by_its_own_rule_and_buys_nothing(monkeypatch):
    monkeypatch.setattr(strategies, "crypto_state", lambda closes: "out")
    fake, _ = TB._run(WEEKEND, is_open=False, positions=[dict(BTC)])
    assert fake.closed == ["BTCUSD"] and fake.submitted == []


def test_held_crypto_still_in_its_trend_is_kept_and_nothing_is_added(monkeypatch):
    monkeypatch.setattr(strategies, "crypto_state", lambda closes: "in")     # ETH and SOL would be bought with a share
    fake, _ = TB._run(WEEKEND, is_open=False, positions=[dict(BTC)])
    assert fake.submitted == [] and fake.closed == []


@pytest.mark.parametrize("name,fn", strategies.ALL)
def test_any_bot_strategy_at_zero_is_skipped_only_when_it_holds_nothing(name, fn, monkeypatch):
    calls = []
    monkeypatch.setattr(strategies, "ALL", [(name, lambda ctx: calls.append(name))])
    sym = {"daily": "AAPL", "swing": "AAPL", "calm": "SPY", "crypto": "BTCUSD", "options": "SOFI270115P00012000"}[name]
    held = dict(AAPL, symbol=sym, asset_class={"crypto": "crypto", "options": "us_option"}.get(name, "us_equity"))
    TB._run(EOD, alloc={name: 0.0})
    assert calls == []
    TB._run(EOD, alloc={name: 0.0}, positions=[held], state={"owned": {sym: name}})
    assert calls == [name]


def test_daily_at_zero_still_exits_and_buys_nothing(monkeypatch):
    monkeypatch.setattr(S, "DAILY_SPY_MAX_ABOVE", None)       # the fake market would otherwise block daily's buys
    monkeypatch.setattr(strategies, "daily_exit", lambda *a: "test exit")
    fake, _ = TB._run(EOD, alloc={"daily": 0.0}, positions=[dict(AAPL)], state={"owned": {"AAPL": "daily"}})
    assert "AAPL" in fake.closed
    assert not [o for o in fake.submitted if o["client_order_id"].startswith("daily-") and o["side"] == "buy"]


@pytest.mark.parametrize("share,puts", [(0.10, 1), (0.0, 0)])
def test_wheel_at_zero_sells_no_new_put_while_one_is_open(share, puts):
    """Its 50% take profit still runs; with no money no put is sold. Covered calls on assigned shares go on (#38)."""
    now = datetime(2026, 12, 2, 11, 0, tzinfo=ET).astimezone(timezone.utc)
    held = {"symbol": "BAC261231P00045000", "qty": "-1", "avg_entry_price": "0.59", "market_value": "-59",
            "asset_class": "us_option", "current_price": "0.59"}
    fake, _ = TB._run(now, alloc={"options": share}, positions=[held])
    assert len([o for o in fake.submitted if o["client_order_id"].startswith("options-") and o["side"] == "sell"]) == puts


def test_calm_at_zero_sells_its_spy_at_the_next_end_of_day(monkeypatch):
    def long_history(self, syms, tf, start, now):             # calm needs 300 closes; the fake market has 260
        return {s: [TB.bar(now - timedelta(days=400 - i), 700 + i % 3) for i in range(400)] for s in syms}
    monkeypatch.setattr(TB.FakeApi, "history_bars", long_history)
    monkeypatch.setattr(TB.FakeApi, "calendar", lambda self, a, b: [], raising=False)
    spy = dict(AAPL, symbol="SPY", qty="4", avg_entry_price="738", market_value="2800", current_price="700")
    fake, _ = TB._run(EOD, alloc={"calm": 0.0}, positions=[spy], state={"owned": {"SPY": "calm"}})
    assert "SPY" in fake.closed and not [o for o in fake.submitted if o["symbol"] == "SPY" and o["side"] == "buy"]
