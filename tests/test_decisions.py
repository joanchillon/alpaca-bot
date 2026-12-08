"""A 2.1s PR 1: the decision log in the one door (orders.py). One row per order that passed the gate, written in a
finally (also on timeout / error), with the decision price, its age or source, the client_order_id and the latency;
none for a blocked order; a failed write never stops the order."""

import csv
import os

import pytest
import requests

import orders
from alpaca_api import AlpacaError


class Api:
    def __init__(self, fail=None):
        self.fail, self.sent = fail, []
        self.last_trades = {"QQQ": (500.0, "2026-12-07T15:00:00.1Z")}

    def submit_order(self, **o):
        self.sent.append(o)
        if self.fail:
            raise self.fail
        return {"id": "alpaca-id", "status": "accepted", "client_order_id": o.get("client_order_id")}

    def close_position(self, symbol):
        if self.fail:
            raise self.fail
        return {"id": "alpaca-id", "status": "accepted", "client_order_id": "auto-cid"}

    def positions(self):
        return []

    def account(self):
        return {"equity": "100000", "cash": "100000", "buying_power": "100000"}


class Ctx:
    def __init__(self, api, data_dir):
        self.api, self.data_dir, self.now = api, data_dir, None
        self.equity, self.cash, self.paused, self.positions = 100000.0, 100000.0, False, {}
        self.risk_started = None


def rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def order(**kw):
    o = {"symbol": "QQQ", "qty": "10", "side": "buy", "type": "market", "time_in_force": "day",
         "client_order_id": "momo-QQQ-20261207150000"}
    o.update(kw)
    return o


def test_server_order_row_with_price_age(tmp_path):
    orders.server_submit(Api(), "momo", order(), est_price=500.0)
    r = rows(os.path.join(orders.SERVER_LOG_DIR, "decisions_server.csv"))[0]
    assert list(r) == orders.DECISION_HEADER
    assert r["strategy"] == "momo" and r["est_price"] == "500.0" and r["est_src"] == "latest_trade"
    assert r["est_price_ts"] == "2026-12-07T15:00:00.1Z" and r["status"] == "accepted" and r["error"] == ""
    assert r["client_order_id"] == "momo-QQQ-20261207150000" and int(r["latency_ms"]) >= 0
    assert "alpaca-id" not in ",".join(r.values())                 # no Alpaca ids: account 2's log is public


def test_bot_order_row_in_data(tmp_path):
    ctx = Ctx(Api(), str(tmp_path))
    orders.submit(ctx, "daily", order(symbol="SPY"), est_price=600.0)
    r = rows(tmp_path / "decisions.csv")[0]
    assert r["est_src"] == "program" and r["est_price_ts"] == "" and r["profile"] == "main"


def test_stop_entry_source_is_the_order_price(tmp_path):
    orders.server_submit(Api(), "day", order(symbol="ABC", type="stop", stop_price="12.34"), est_price=12.34)
    r = rows(os.path.join(orders.SERVER_LOG_DIR, "decisions_server.csv"))[0]
    assert r["est_src"] == "stop_price" and r["stop_price"] == "12.34"


@pytest.mark.parametrize("exc,status", [(requests.Timeout("read timed out"), "timeout"),
                                        (requests.ConnectionError("reset"), "timeout"),
                                        (AlpacaError(503, "service unavailable"), "timeout"),
                                        (AlpacaError(500, "internal"), "timeout"),
                                        (AlpacaError(408, "request timeout"), "timeout"),
                                        (AlpacaError(422, "qty must be > 0"), "error"),
                                        (AlpacaError(403, "insufficient buying power"), "error"),
                                        (RuntimeError("boom"), "error")])
def test_timeout_and_error_rows_written_and_exception_unchanged(tmp_path, exc, status):
    with pytest.raises(type(exc)):
        orders.server_submit(Api(fail=exc), "momo", order(), est_price=500.0)
    r = rows(os.path.join(orders.SERVER_LOG_DIR, "decisions_server.csv"))[0]
    assert r["status"] == status and r["error"] and r["client_order_id"] == "momo-QQQ-20261207150000"


def test_blocked_order_has_no_decision_row(tmp_path, monkeypatch):
    monkeypatch.setattr(orders, "ENFORCE", True)
    monkeypatch.setattr(orders.risk, "reasons", lambda *a, **k: ["test block"])
    with pytest.raises(orders.RiskBlocked):
        orders.server_submit(Api(), "momo", order(), est_price=500.0)
    assert not os.path.exists(os.path.join(orders.SERVER_LOG_DIR, "decisions_server.csv"))


def test_close_rows(tmp_path):
    orders.server_close(Api(), "overnight", "SPY")
    ctx = Ctx(Api(), str(tmp_path))
    orders.close(ctx, "swing", "AAPL")
    s = rows(os.path.join(orders.SERVER_LOG_DIR, "decisions_server.csv"))[0]
    b = rows(tmp_path / "decisions.csv")[0]
    assert s["side"] == "close" and s["est_src"] == "none" and s["client_order_id"] == "auto-cid"
    assert b["symbol"] == "AAPL" and b["status"] == "accepted"


def test_write_failure_never_stops_the_order(tmp_path, monkeypatch):
    monkeypatch.setattr(orders, "_est", lambda *a: 1 / 0)
    api = Api()
    assert orders.server_submit(api, "momo", order(), est_price=500.0)["status"] == "accepted"
    assert len(api.sent) == 1


def test_order_sent_once_even_on_timeout(tmp_path):
    api = Api(fail=requests.Timeout("x"))
    with pytest.raises(requests.Timeout):
        orders.server_submit(api, "momo", order(), est_price=500.0)
    assert len(api.sent) == 1                                      # never resent blindly


def test_slippage_report_reads_the_decision_log(tmp_path):
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
    import slippage
    orders.server_submit(Api(), "momo", order(), est_price=500.0)
    got = slippage.read_decisions(os.path.join(orders.SERVER_LOG_DIR, "decisions_server.csv"))
    assert got == {"momo-QQQ-20261207150000": 500.0}
