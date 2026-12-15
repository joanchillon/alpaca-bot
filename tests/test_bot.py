import math
import os
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import settings as S
import strategies as st
from indicators import ema, parse_occ, rsi, sma

ET = ZoneInfo("America/New_York")


def bar(t, c, h=None, l=None, v=1000, o=None):
    return {"t": t, "o": o or c, "h": h or c, "l": l or c, "c": c, "v": v}


# ---------------------------------------------------------------- indicators

def test_indicators():
    xs = list(range(1, 21))
    assert sma(xs, 5) == 18
    assert abs(ema([5.0] * 30, 10) - 5) < 1e-9
    assert rsi([1, 2, 3, 4, 5], 2) == 100
    assert rsi([5, 4, 3, 2, 1], 2) == 0
    assert parse_occ("F250117P00012500") == ("F", "2025-01-17", "put", 12.5)
    assert parse_occ("SOFI261218C00015000") == ("SOFI", "2026-12-18", "call", 15.0)


def test_universes_do_not_overlap():
    fixed = S.CRYPTO_UNIVERSE + S.WHEEL_UNIVERSE
    assert len(fixed) == len(set(fixed))
    assert not set(fixed) & set(S.DAILY_UNIVERSE + S.SWING_UNIVERSE + S.DAY_UNIVERSE)
    assert sum(S.ALLOC.values()) <= 1.0001


# ---------------------------------------------------------------- day trading

def _orb_day(breakout_close, last_vol=3000):
    d = datetime(2026, 12, 2, 9, 30, tzinfo=ET)
    bars = [bar(d, 100, 100.5, 99.5), bar(d + timedelta(minutes=5), 100.2, 100.6, 99.8),
            bar(d + timedelta(minutes=10), 100.3, 100.7, 99.9),
            bar(d + timedelta(minutes=15), 100.5, 100.6, 100.2, v=900),
            bar(d + timedelta(minutes=20), breakout_close, breakout_close, 100.4, v=last_vol)]
    now = d + timedelta(minutes=26)
    return bars, now


def test_orb_breakout():
    bars, now = _orb_day(101.0)
    sig = st.orb_signal(bars, now, ET)
    assert sig and sig["stop"] == 99.5 and sig["high"] == 100.7
    assert math.isclose(sig["target"], 101 + 2 * 1.5)


def test_orb_no_chase_no_weak_volume():
    bars, now = _orb_day(102.5)          # 1.8% above the high: too extended
    assert st.orb_signal(bars, now, ET) is None
    bars, now = _orb_day(101.0, last_vol=100)
    assert st.orb_signal(bars, now, ET) is None
    bars, now = _orb_day(100.65)         # below the high
    assert st.orb_signal(bars, now, ET) is None


def test_orb_ignores_unfinished_bar():
    bars, now = _orb_day(101.0)
    assert st.orb_signal(bars, now - timedelta(minutes=2), ET) is None


# ---------------------------------------------------------------- daily / swing

def test_daily_rules():
    up = [100 + i * 0.5 for i in range(220)]
    dip = up[:-2] + [up[-3] - 4, up[-3] - 12]
    assert st.daily_entry(dip) is not None
    assert st.daily_entry(up) is None
    assert st.daily_exit(up, 100, 1) == "closed above 5 day average"
    assert st.daily_exit(dip, dip[-1], 30) is None            # no time limit and no stop (backtested worse)
    assert st.daily_exit(dip, dip[-1] * 1.5, 1) is None


def test_live_rsi_matches_backtest():
    import numpy as np
    import pandas as pd
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backtest"))
    import engine as E
    from indicators import rsi
    rng = np.random.default_rng(2)
    c = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.02, 300))))
    bt = E.rsi(c, 2)
    for end in (250, 280, 300):
        assert abs(rsi(list(c[:end]), 2) - bt.iloc[end - 1]) < 0.5


def test_swing_rules():
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    closes = [100 + i * 0.3 + (3 if i % 7 == 0 else 0) for i in range(260)]
    closes[-1] = max(closes) + 1
    bars = [bar(t0 + timedelta(days=i), c, c + 1, c - 1) for i, c in enumerate(closes)]
    assert st.swing_entry(bars) is not None
    drop = bars[:-1] + [bar(bars[-1]["t"], 150, 151, 149)]
    assert st.swing_exit(drop, peak=max(closes)) is not None
    assert st.swing_exit(bars, peak=bars[-1]["c"]) is None


# ---------------------------------------------------------------- crypto

def test_crypto_state_matches_backtest():
    """The live rule must hold a coin on exactly the days the backtest did."""
    import numpy as np
    import pandas as pd
    rng = np.random.default_rng(1)
    closes = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.03, 400))))
    want_in = (closes > closes.rolling(20).max().shift()).to_numpy()
    want_out = (closes < closes.rolling(10).min().shift()).to_numpy()
    state, bt = 0, []
    for i in range(len(closes)):
        if state == 0 and want_in[i]:
            state = 1
        elif state == 1 and want_out[i]:
            state = 0
        bt.append(state)
    cl = list(closes)
    for end in range(21, 400):
        assert (st.crypto_state(cl[:end]) == "in") == bool(bt[end - 1]), end
    assert st.crypto_state(cl[:10]) is None


# ---------------------------------------------------------------- options

def test_pick_contract():
    snaps = {
        "F270115P00010000": {"latestQuote": {"bp": 0.20, "ap": 0.24}, "greeks": {"delta": -0.25}},
        "F270115P00011000": {"latestQuote": {"bp": 0.40, "ap": 0.45}, "greeks": {"delta": -0.45}},
        "F270115P00009000": {"latestQuote": {"bp": 0.02, "ap": 0.05}, "greeks": {"delta": -0.10}},
    }
    pick = st.pick_contract(snaps, "put", 0.25, 11.5, today=date(2026, 12, 15))
    assert pick[0] == "F270115P00010000" and pick[3] == 10.0
    calls = {"F270115C00012000": {"latestQuote": {"bp": 0.3, "ap": 0.35}, "greeks": {"delta": 0.3}},
             "F270115C00011000": {"latestQuote": {"bp": 0.6, "ap": 0.65}, "greeks": {"delta": 0.5}}}
    pick = st.pick_contract(calls, "call", 0.30, 11.2, min_strike=11.5, today=date(2026, 12, 15))
    assert pick[0] == "F270115C00012000"


# ---------------------------------------------------------------- full run against a fake account

class FakeApi:
    def __init__(self, now, is_open=True, positions=None):
        self.now = now
        self.is_open = is_open
        self.pos = positions or []
        self.submitted, self.closed, self.config = [], [], None
        self.history = []         # the account's order history (server programs' orders included), oldest first

    def account(self):
        return {"equity": "100000", "cash": "100000", "options_trading_level": "2"}

    def configure(self, **cfg):
        self.config = cfg

    def clock(self):
        return {"is_open": self.is_open}

    def watchlists(self):
        return [{"id": "w", "name": "server 2026-12-02 06:10 UTC"}]

    def get_order(self, oid):
        return {"client_order_id": "daily-SPY-1"}

    def positions(self):
        return self.pos

    def orders(self, status="all", after=None, nested=True, limit=500):
        return self.history

    def open_orders(self, nested=True):
        return []

    def submit_order(self, **o):
        self.submitted.append(o)
        return {"id": f"o{len(self.submitted)}", "status": "accepted", **o}

    def cancel_order(self, oid):
        pass

    def close_position(self, sym):
        self.closed.append(sym)
        return {"id": "c", "status": "accepted"}

    def fills(self, after=None):
        return [{"id": "f1", "transaction_time": "2026-12-02T15:00:00Z", "symbol": "SPY", "side": "buy",
                 "qty": "10", "price": "600", "order_id": "o1"}]

    def history_bars(self, syms, tf, start, now):
        return self.stock_bars(syms, tf, start)

    def stock_bars(self, symbols, timeframe, start, end=None):
        out = {}
        for s in symbols:
            if timeframe == "5Min":
                b, _ = _orb_day(101.0)
                out[s] = b
            else:
                closes = [100 + i * 0.5 for i in range(260)]
                closes[-1] = closes[-3] - 6          # sharp dip in an uptrend
                out[s] = [bar(self.now - timedelta(days=260 - i), c, c + 1, c - 1) for i, c in enumerate(closes)]
        return out

    def latest_prices(self, symbols):
        return {s: 12.0 if s in S.WHEEL_UNIVERSE else 218.0 for s in symbols}

    def crypto_bars(self, symbols, timeframe, start):
        return {s: [bar(self.now - timedelta(hours=1200 - i), 100 * 1.002 ** i) for i in range(1200)] for s in symbols}

    def option_snapshots(self, underlying, kind, gte, lte):
        exp = (self.now.date() + timedelta(days=30)).strftime("%y%m%d")
        return {f"{underlying}{exp}P00011000": {"latestQuote": {"bp": 0.30, "ap": 0.34}, "greeks": {"delta": -0.25}}}


def _run(now, state=None, alloc=None, **kw):
    import bot
    import json
    old = dict(S.ALLOC)
    if alloc:
        S.ALLOC.update(alloc)
    with tempfile.TemporaryDirectory() as d:
        if state:
            json.dump(state, open(os.path.join(d, "state.json"), "w"))
        with open(os.path.join(d, "PAUSE_STATE"), "w") as f:
            f.write("running\n")
        bot.DATA = d
        fake = FakeApi(now, **kw)
        bot.Alpaca = lambda live=False: fake
        try:
            bot.main(now)
        finally:
            S.ALLOC.clear()
            S.ALLOC.update(old)
        files = os.listdir(d)
        _run.read = {n: open(os.path.join(d, n)).read() for n in ("positions.csv", "trades_sheet.csv") if n in files}
        return fake, files


@pytest.mark.usefixtures("crypto_share")
def test_full_run_entries():
    now = datetime(2026, 12, 2, 9, 56, tzinfo=ET).astimezone(timezone.utc)   # day trading window
    fake, files = _run(now, alloc={"day": 0.2})
    assert fake.config == {"max_margin_multiplier": "1", "no_shorting": True}
    # day trading lives on the server now; the 5 minute bot never places day trades
    assert not [o for o in fake.submitted if o["client_order_id"].startswith("day-")]
    crypto = [o for o in fake.submitted if o["client_order_id"].startswith("crypto-")]
    assert len(crypto) == 3 and all(float(o["notional"]) <= 100000 * S.ALLOC["crypto"] / 3 + 0.01 for o in crypto)
    assert {"orders.csv", "fills.csv", "equity.csv", "state.json"} <= set(files)


def test_full_run_end_of_day(monkeypatch):
    monkeypatch.setattr(S, "DAILY_SPY_MAX_ABOVE", None)      # the fake market rises steeply; test the rest here
    now = datetime(2026, 12, 2, 15, 32, tzinfo=ET).astimezone(timezone.utc)
    held = [{"symbol": "AAPL", "qty": "10", "avg_entry_price": "220", "market_value": "2230", "asset_class": "us_equity",
             "current_price": "223"}]
    fake, _ = _run(now, positions=held, state={"owned": {"AAPL": "day"}}, alloc={"day": 0.2})
    assert "AAPL" not in fake.closed                              # the server closes its own day trades
    daily = [o for o in fake.submitted if o["client_order_id"].startswith("daily-")]
    assert 0 < len(daily) <= S.DAILY_MAX_POSITIONS
    cost = sum(int(o["qty"]) * 218 for o in daily)
    assert cost <= 100000 * S.ALLOC["daily"]
    # options window is closed at 15:47, so no put is sold
    assert not [o for o in fake.submitted if o["client_order_id"].startswith("options-")]


def test_full_run_options():
    now = datetime(2026, 12, 2, 11, 0, tzinfo=ET).astimezone(timezone.utc)
    fake, _ = _run(now)
    opts = [o for o in fake.submitted if o["client_order_id"].startswith("options-")]
    assert len(opts) == 1 and opts[0]["side"] == "sell" and opts[0]["type"] == "limit"


@pytest.mark.usefixtures("crypto_share")
def test_market_closed_only_crypto():
    now = datetime(2026, 12, 5, 12, 0, tzinfo=ET).astimezone(timezone.utc)
    fake, _ = _run(now, is_open=False)
    assert fake.submitted and all(o["client_order_id"].startswith("crypto-") for o in fake.submitted)


def test_pause_blocks_entries():
    import bot
    now = datetime(2026, 12, 2, 9, 56, tzinfo=ET).astimezone(timezone.utc)
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "PAUSED.flag"), "w").close()
        bot.DATA = d
        fake = FakeApi(now)
        bot.Alpaca = lambda live=False: fake
        bot.main(now)
        assert fake.submitted == []


def test_sheet_trades_fifo_and_options():
    import sheet_data
    fills = [
        {"time_utc": "2026-12-01 15:00:00", "strategy": "swing", "symbol": "JPM", "side": "buy", "qty": "10", "price": "200"},
        {"time_utc": "2026-12-03 15:00:00", "strategy": "swing", "symbol": "JPM", "side": "sell", "qty": "10", "price": "210"},
        {"time_utc": "2026-12-01 16:00:00", "strategy": "options", "symbol": "F261218P00010000", "side": "sell", "qty": "1", "price": "0.30"},
        {"time_utc": "2026-12-02 16:00:00", "strategy": "options", "symbol": "SOFI270115P00015000", "side": "sell", "qty": "1", "price": "0.50"},
        {"time_utc": "2026-12-04 16:00:00", "strategy": "options", "symbol": "SOFI270115P00015000", "side": "buy", "qty": "1", "price": "0.20"},
        {"time_utc": "2026-12-04 17:00:00", "strategy": "crypto", "symbol": "BTC/USD", "side": "buy", "qty": "0.1", "price": "60000"},
    ]
    positions = [{"symbol": "BTCUSD", "qty": "0.1", "avg_entry_price": "60000", "current_price": "61000"}]
    done, opened = sheet_data.build_trades(fills, positions, None)
    by = {t["symbol"]: t for t in done}
    assert round(by["JPM"]["profit"], 2) == 100
    assert round(by["SOFI270115P00015000"]["profit"], 2) == 30        # sold 0.50, bought back 0.20, x100
    assert round(by["F261218P00010000"]["profit"], 2) == 30           # expired: premium kept
    assert len(opened) == 1 and round(opened[0]["profit"], 2) == 100  # BTC up $1000 x 0.1


def test_sheet_files_written():
    import sheet_data
    now = datetime(2026, 12, 2, 9, 56, tzinfo=ET).astimezone(timezone.utc)
    fake, files = _run(now)
    assert {"trades_sheet.csv", "info_summary.csv", "info_strategies.csv", "info_daily.csv", "positions.csv"} <= set(files)


def test_committed_files_carry_no_current_prices():
    """data/ is public and Alpaca market data may not be redistributed (DECISIONS #36)."""
    now = datetime(2026, 12, 2, 9, 56, tzinfo=ET).astimezone(timezone.utc)
    _run(now)
    assert _run.read["positions.csv"].splitlines()[0] == "symbol,strategy,qty,avg_entry_price"


def test_open_rows_have_profit_but_no_now_price(tmp_path):
    import csv
    import sheet_data
    with open(tmp_path / "fills.csv", "w") as f:
        f.write("time_utc,strategy,symbol,side,qty,price,value,order_id,fill_id\n"
                "2026-12-04 17:00:00,crypto,BTC/USD,buy,0.1,60000,6000,o1,f1\n")
    held = [{"symbol": "BTCUSD", "strategy": "crypto", "qty": "0.1", "avg_entry_price": "60000", "current_price": "61000"}]
    sheet_data.main(str(tmp_path), datetime(2026, 12, 5), positions=held)
    with open(tmp_path / "trades_sheet.csv") as f:
        row = next(csv.DictReader(f))
    assert row["Status"] == "Open" and row["Exit / now price"] == "" and float(row["Profit ($)"]) == 100


def test_pause_state_paused_blocks_entries():
    import bot
    now = datetime(2026, 12, 2, 9, 56, tzinfo=ET).astimezone(timezone.utc)
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "PAUSE_STATE"), "w") as f:
            f.write("paused\n")
        bot.DATA = d
        fake = FakeApi(now)
        bot.Alpaca = lambda live=False: fake
        bot.main(now)
        assert fake.submitted == []


def test_missing_pause_state_blocks_entries():
    import bot
    now = datetime(2026, 12, 2, 9, 56, tzinfo=ET).astimezone(timezone.utc)
    with tempfile.TemporaryDirectory() as d:
        bot.DATA = d
        fake = FakeApi(now)
        bot.Alpaca = lambda live=False: fake
        bot.main(now)
        assert fake.submitted == []
