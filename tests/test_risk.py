"""A 2.1a: one door for the GitHub bot's orders (orders.py) and the risk gate's rules (risk.py), in log mode."""

import ast
import csv
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

import bot  # noqa: E402
import orders  # noqa: E402
import risk  # noqa: E402
import settings as S  # noqa: E402
import test_bot as TB  # noqa: E402

ET = ZoneInfo("America/New_York")
ORDER_CALLS = {"submit_order", "close_position"}
ALLOWED = {"alpaca_api.py", "orders.py"}
# The server programs still call the broker directly; A 2.1b moves them behind the gate and empties this set.
SERVER_PENDING_A21B = {"server/daytrader.py", "server/extra.py", "server/ibs.py", "server/momentum.py",
                       "server/overnight.py"}


# ---------------------------------------------------------------- one door

def _order_calls():
    found = {}
    for top, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "tests", "backtest", "results", "data", "venv", "__pycache__")]
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(top, name)
            rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for n in ast.walk(tree):            # by method name, whatever the variable: api., self.api., ctx.api. ...
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ORDER_CALLS:
                    found.setdefault(rel, []).append(n.lineno)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr" and \
                        any(isinstance(a, ast.Constant) and a.value in ORDER_CALLS for a in n.args):
                    found.setdefault(rel, []).append(n.lineno)
    return found


def test_only_orders_py_sends_orders():
    calls = {f for f in _order_calls() if f not in ALLOWED}
    assert "bot.py" not in calls and "strategies.py" not in calls
    assert calls == SERVER_PENDING_A21B, calls        # nothing new outside the gate; A 2.1b shrinks this to nothing


def test_no_raw_order_posts_outside_the_client():
    for top, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "tests", "backtest", "results", "data", "venv", "__pycache__")]
        for name in files:
            if name.endswith(".py") and name != "alpaca_api.py":
                with open(os.path.join(top, name), encoding="utf-8") as f:
                    assert "/v2/orders" not in f.read(), name


# ---------------------------------------------------------------- rules (pure)

CTX = {"equity": 100000.0, "cash_left": 20000.0, "paused": False, "live": False, "age": 1.0}


def _o(side="buy", qty="10", symbol="AAPL", **kw):
    return {"symbol": symbol, "side": side, "qty": qty, "type": "market", **kw}


def test_normal_entry_passes():
    assert risk.reasons(_o(), CTX, "daily", 2000.0, 0) == []


@pytest.mark.parametrize("ctx", [dict(CTX, paused=True), dict(CTX, live=True), None, dict(CTX, age=None),
                                 dict(CTX, age=10_000.0)])
def test_exits_are_never_blocked(ctx):
    assert risk.reasons(_o("sell", "10"), ctx, "swing", 0.0, 10) == []                 # sell what is held
    assert risk.reasons(_o("sell", "4"), ctx, "calm", 0.0, 10) == []                   # part of it
    assert risk.reasons(_o("buy", "1", symbol="SOFI270115P00015000"), ctx, "options", 20.0, -1) == []  # buy back a put


def test_each_rule():
    assert any("paused" in r for r in risk.reasons(_o(), dict(CTX, paused=True), "daily", 100.0, 0))
    assert any("LIVE" in r for r in risk.reasons(_o(), dict(CTX, live=True), "daily", 100.0, 0))
    assert any("short" in r for r in risk.reasons(_o("sell", "11"), CTX, "swing", 0.0, 10))
    assert any("short" in r for r in risk.reasons(_o("sell", "1"), CTX, "swing", 0.0, 0))
    assert any("cash left" in r for r in risk.reasons(_o(), CTX, "daily", 25000.0, 0))
    assert any("cap" in r for r in risk.reasons(_o(), dict(CTX, cash_left=1e6), "daily", 100000 * S.ALLOC["daily"] * 1.05, 0))
    assert risk.reasons(_o(), dict(CTX, cash_left=1e6), "sweep", 60000.0, 0) == []       # sweep may park all idle cash
    assert risk.reasons(_o(), dict(CTX, age=None), "daily", 1.0, 0) == ["no fresh risk context"]
    assert risk.reasons(_o(), dict(CTX, age=risk.MAX_CONTEXT_AGE + 1), "daily", 1.0, 0) == ["no fresh risk context"]


def test_sold_put_is_an_entry_costed_by_its_collateral():
    put = _o("sell", "1", symbol="SOFI270115P00015000", type="limit", limit_price="0.50")
    assert risk.cost_of(put, collateral=1500.0) == 1500.0
    assert risk.reasons(put, CTX, "options", 1500.0, 0) == []                           # not a stock short
    assert risk.reasons(put, dict(CTX, cash_left=1000.0), "options", 1500.0, 0)


def test_one_cost_formula():
    assert risk.cost_of(_o(notional="500")) == 500.0
    assert risk.cost_of(_o(qty="3"), est_price=10.0) == 30.0
    assert risk.cost_of(_o("buy", "2", symbol="SOFI270115P00015000", limit_price="0.25")) == 50.0


# ---------------------------------------------------------------- log mode and enforce mode through Ctx

def _ctx(tmp_path, paused=False, positions=None):
    now = datetime(2026, 12, 2, 10, 30, tzinfo=ET).astimezone(timezone.utc)
    bot.DATA = str(tmp_path)
    return bot.Ctx(TB.FakeApi(now, positions=positions), now, {}, paused)


def _log_rows(tmp_path):
    p = tmp_path / "risk_log.csv"
    return list(csv.DictReader(open(p))) if p.exists() else []


def test_log_mode_lets_the_order_out_and_writes_a_row(tmp_path, monkeypatch):
    monkeypatch.setattr(orders, "ENFORCE", False)
    ctx = _ctx(tmp_path, paused=True)
    assert ctx.buy("daily", "AAPL", qty=1, est_price=200.0, reason="t") is True
    assert ctx.api.submitted and ctx.api.submitted[0]["symbol"] == "AAPL"
    rows = _log_rows(tmp_path)
    assert len(rows) == 1 and rows[0]["mode"] == "would_risk_block" and "paused" in rows[0]["reasons"]


def test_gate_error_in_log_mode_lets_the_order_out(tmp_path, monkeypatch):
    monkeypatch.setattr(orders, "ENFORCE", False)
    monkeypatch.setattr(risk, "reasons", lambda *a: 1 / 0)
    ctx = _ctx(tmp_path)
    assert ctx.buy("daily", "AAPL", qty=1, est_price=200.0) is True
    assert "risk gate error" in _log_rows(tmp_path)[0]["reasons"]


def test_cost_formula_error_in_log_mode_lets_the_order_out(tmp_path, monkeypatch):
    monkeypatch.setattr(orders, "ENFORCE", False)

    def broken(*a, **k):
        raise ValueError("bad qty")
    monkeypatch.setattr(risk, "cost_of", broken)
    ctx = _ctx(tmp_path)
    assert ctx.buy("daily", "AAPL", qty=1, est_price=200.0) is True
    assert ctx.api.submitted and "risk gate error: bad qty" in _log_rows(tmp_path)[0]["reasons"]


def test_cost_formula_error_when_enforcing_blocks(tmp_path, monkeypatch):
    monkeypatch.setattr(orders, "ENFORCE", True)
    monkeypatch.setattr(risk, "cost_of", lambda *a, **k: 1 / 0)
    ctx = _ctx(tmp_path)
    assert ctx.buy("daily", "AAPL", qty=1, est_price=200.0) is False and not ctx.api.submitted


def test_paused_exits_go_out_even_when_enforcing(tmp_path, monkeypatch):
    """Requested with A 2.2: during a pause, sells and closes still happen; only entries stop."""
    monkeypatch.setattr(orders, "ENFORCE", True)
    held = [{"symbol": "AAPL", "qty": "10", "market_value": "2200", "current_price": "220", "asset_class": "us_equity"},
            {"symbol": "MSFT", "qty": "5", "market_value": "2000", "current_price": "400", "asset_class": "us_equity"}]
    ctx = _ctx(tmp_path, paused=True, positions=held)
    assert ctx.sell("calm", "AAPL", 4, "trim") is True
    assert ctx.close("swing", "MSFT", "exit") is True
    assert ctx.api.closed == ["MSFT"] and [o["side"] for o in ctx.api.submitted] == ["sell"]
    assert ctx.buy("daily", "NVDA", qty=1, est_price=100.0) is False                   # the entry is stopped
    assert [r["mode"] for r in _log_rows(tmp_path)] == ["blocked"]


def test_no_context_after_the_run_blocks_new_orders_when_enforcing(tmp_path, monkeypatch):
    monkeypatch.setattr(orders, "ENFORCE", True)
    ctx = _ctx(tmp_path)
    ctx.risk_started = None                                                             # what main() does at the end
    assert ctx.buy("daily", "AAPL", qty=1, est_price=200.0) is False


# ---------------------------------------------------------------- same orders as today (equivalence)

def _scenario(name, monkeypatch):
    if name == "entries":
        return TB._run(datetime(2026, 12, 2, 9, 56, tzinfo=ET).astimezone(timezone.utc), alloc={"day": 0.2})
    if name == "end_of_day":
        monkeypatch.setattr(S, "DAILY_SPY_MAX_ABOVE", None)
        held = [{"symbol": "AAPL", "qty": "10", "avg_entry_price": "220", "market_value": "2230",
                 "asset_class": "us_equity", "current_price": "223"}]
        return TB._run(datetime(2026, 12, 2, 15, 32, tzinfo=ET).astimezone(timezone.utc), positions=held,
                       state={"owned": {"AAPL": "day"}}, alloc={"day": 0.2})
    if name == "sweep":                               # 15:54 New York: the sweep parks idle cash, last in the run
        return TB._run(datetime(2026, 12, 2, 15, 54, tzinfo=ET).astimezone(timezone.utc))
    if name == "options":
        return TB._run(datetime(2026, 12, 2, 11, 0, tzinfo=ET).astimezone(timezone.utc))
    return TB._run(datetime(2026, 12, 5, 12, 0, tzinfo=ET).astimezone(timezone.utc), is_open=False)


@pytest.mark.parametrize("name", ["entries", "end_of_day", "options", "sweep", "closed"])
def test_enforcing_sends_exactly_the_same_orders(name, monkeypatch):
    monkeypatch.setattr(orders, "ENFORCE", False)
    logged, files = _scenario(name, monkeypatch)
    monkeypatch.setattr(orders, "ENFORCE", True)
    enforced, files2 = _scenario(name, monkeypatch)

    def key(o):
        return {k: v for k, v in o.items() if k != "client_order_id"}
    assert [key(o) for o in enforced.submitted] == [key(o) for o in logged.submitted]
    assert enforced.closed == logged.closed
    assert logged.submitted or name == "closed"
    if name == "sweep":                               # the sweep's buys run inside the run's risk context
        assert [o for o in logged.submitted if o["client_order_id"].startswith("sweep-") and o["side"] == "buy"]
    assert "risk_log.csv" not in files and "risk_log.csv" not in files2     # no order would have been blocked
