"""Execution cost report (scripts/slippage.py, A 2.1s): read only, no look-ahead, paper-labelled, cached by order."""

import csv
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import slippage as S  # noqa: E402
from alpaca_api import Alpaca, AlpacaError, parse_time  # noqa: E402

NOW = datetime(2026, 12, 7, 18, 0, tzinfo=timezone.utc)


def order(i, **kw):
    o = {"id": f"o{i}", "client_order_id": f"momo-QQQ-{i}", "symbol": "QQQ", "asset_class": "us_equity",
         "side": "buy", "type": "market", "time_in_force": "day", "filled_qty": "10", "filled_avg_price": "500.10",
         "submitted_at": "2026-12-07T15:00:00.500Z", "filled_at": "2026-12-07T15:00:01.500Z"}
    o.update(kw)
    return o


class Api:
    """Only GET methods; quotes keyed by the time asked for."""

    def __init__(self, orders, sip_ok=True, error=403):
        self.all, self.sip_ok, self.error, self.calls = orders, sip_ok, error, []

    def orders(self, status="all", after=None, limit=500, nested=True):
        assert status == "closed"
        self.calls.append("orders")
        out, self.all = self.all, []
        return out

    def quote_before(self, symbol, crypto, t, window_s=5, feed="sip"):
        self.calls.append(("quote", symbol, t, feed))
        if feed == "sip" and not self.sip_ok:
            raise AlpacaError(self.error, "subscription does not permit querying recent SIP data")
        if t.second == 0:                                  # at submit: 499.95 x 500.05, mid 500
            return {"t": "2026-12-07T15:00:00.4Z", "bp": 499.95, "ap": 500.05}
        return {"t": "2026-12-07T15:00:01.4Z", "bp": 500.00, "ap": 500.10}   # at fill: mid 500.05

    def stock_bars(self, symbols, timeframe, start, end=None, feed=None):
        self.calls.append(("bars", symbols[0], feed))
        return {symbols[0]: [{"t": start, "o": 49.0, "h": 51, "l": 48, "c": 50.0, "v": 1}]}


def test_arrival_split_into_execution_and_drift(tmp_path):
    rows = S.main(str(tmp_path), "2026-12-01", api=Api([order(1)]), now=NOW)
    r = rows[0]
    assert r["ref_type"] == "arrival" and r["feed"] == "sip" and r["label"] == "paper"
    assert r["half_spread_submit_bp"] == 1.0                  # 0.05 / 500
    assert r["slip_arrival_bp"] == 2.0                        # (500.10 - 500) / 500
    assert r["exec_vs_mid_fill_bp"] == round(0.05 / 500.05 * 1e4, 3)
    assert r["drift_bp"] == 1.0                               # mid moved 500 -> 500.05 against a buy
    assert r["fill_latency_s"] == 1.0


def test_sell_sign_makes_cost_positive(tmp_path):
    r = S.main(str(tmp_path), "2026-12-01", api=Api([order(1, side="sell", filled_avg_price="499.90")]), now=NOW)[0]
    assert r["slip_arrival_bp"] == 2.0                        # sold 0.10 under the mid: a cost


def test_quotes_never_after_the_moment(tmp_path):
    api = Api([order(1)])
    S.main(str(tmp_path), "2026-12-01", api=api, now=NOW, sleep=lambda s: None)
    asked = [c[2] for c in api.calls if c[0] == "quote"]
    assert asked == [parse_time("2026-12-07T15:00:00.500Z"), parse_time("2026-12-07T15:00:01.500Z")]


def test_quote_before_filters_later_quotes():
    class A(Alpaca):
        def _req(self, method, url, **kw):
            assert method == "GET" and kw["params"]["sort"] == "desc"
            assert kw["params"]["end"] == "2026-12-07T15:00:00.500000Z"
            return {"quotes": {"QQQ": [{"t": "2026-12-07T15:00:00.600Z", "bp": 1, "ap": 2},
                                       {"t": "2026-12-07T15:00:00.300Z", "bp": 3, "ap": 4}]}}
    q = A(key="k", secret="s").quote_before("QQQ", False, parse_time("2026-12-07T15:00:00.500Z"))
    assert q["bp"] == 3


def test_iex_fallback_is_labelled(tmp_path):
    r = S.main(str(tmp_path), "2026-12-01", api=Api([order(1)], sip_ok=False), now=NOW)[0]
    assert r["feed"] == "iex"
    with open(tmp_path / "slippage_summary.csv") as f:
        s = list(csv.DictReader(f))
    assert s[0]["feed"] == "iex" and "upper bound" in s[0]["label"] and "paper" in s[0]["label"]


def test_auction_orders_use_the_close(tmp_path):
    o = order(1, client_order_id="ibs-SPY-1", symbol="SPY", time_in_force="cls", filled_avg_price="50.05")
    r = S.main(str(tmp_path), "2026-12-01", api=Api([o]), now=NOW)[0]
    assert r["ref_type"] == "close" and r["feed"] == "sip" and r["slip_arrival_bp"] == 10.0


def test_options_have_no_reference(tmp_path):
    o = order(1, asset_class="us_option", symbol="SPY261218P00500000")
    api = Api([o])
    r = S.main(str(tmp_path), "2026-12-01", api=api, now=NOW, sleep=lambda s: None)[0]
    assert r["ref_type"] == "none" and "slip_arrival_bp" not in r
    assert not [c for c in api.calls if c[0] in ("quote", "bars")]


def test_recent_and_unfilled_orders_wait(tmp_path):
    fresh = order(2, filled_at="2026-12-07T17:50:00Z")                       # < 16 min ago: SIP not allowed yet
    unfilled = order(3, filled_qty="0", filled_avg_price=None, filled_at=None)
    rows = S.main(str(tmp_path), "2026-12-01", api=Api([order(1), fresh, unfilled]), now=NOW)
    assert [r["order_id"] for r in rows] == ["o1"]


def test_previous_report_is_kept_and_not_refetched(tmp_path):
    S.main(str(tmp_path), "2026-12-01", api=Api([order(1)]), now=NOW)
    api = Api([order(1), order(2, submitted_at="2026-12-07T16:00:00Z", filled_at="2026-12-07T16:00:01Z")])
    rows = S.main(str(tmp_path), "2026-12-01", api=api, now=NOW, sleep=lambda s: None)
    assert [r["order_id"] for r in rows] == ["o1", "o2"]
    assert all(c[2].hour == 16 for c in api.calls if c[0] == "quote")


def test_no_ids_for_the_public_artifact(tmp_path):
    S.main(str(tmp_path), "2026-12-03", ids=False, api=Api([order(1)]), now=NOW)
    with open(tmp_path / "slippage.csv") as f:
        header = f.readline()
    assert "order_id" not in header


def test_the_written_report_has_no_prices(tmp_path):
    """data/ is committed to a public repo and quotes may not be redistributed (DECISIONS #36): basis points only."""
    with open(tmp_path / "decisions.csv", "w") as f:
        f.write("client_order_id,est_price\nmomo-QQQ-1,500.00\n")
    S.main(str(tmp_path), "2026-12-01", api=Api([order(1)]), now=NOW)
    with open(tmp_path / "slippage.csv") as f:
        rows = list(csv.DictReader(f))
    for col in ("fill_price", "mid_submit", "mid_fill", "est_price"):
        assert col not in rows[0]
    assert rows[0]["slip_arrival_bp"] and rows[0]["slip_decision_bp"]


def test_decision_price_when_the_log_exists(tmp_path):
    with open(tmp_path / "decisions.csv", "w") as f:
        f.write("client_order_id,est_price\nmomo-QQQ-1,500.00\n")
    r = S.main(str(tmp_path), "2026-12-01", api=Api([order(1)]), now=NOW)[0]
    assert r["est_price"] == 500.0 and r["slip_decision_bp"] == 2.0


def test_budget_stops_early_and_one_bad_order_never_stops_the_report(tmp_path):
    bad = order(2, filled_avg_price="x", filled_at="2026-12-07T15:30:00Z")
    rows = S.main(str(tmp_path), "2026-12-01", api=Api([order(1), bad]), now=NOW)
    assert [r["order_id"] for r in rows] == ["o1"]
    t = [0.0]                                                   # each paced call after the first waits 1 s
    rows = S.main(str(tmp_path / "b"), "2026-12-01", api=Api([order(1), order(4, filled_at="2026-12-07T15:10:00Z")]),
                  now=NOW, budget=0.5, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    assert len(rows) == 1


def test_no_write_methods_used():
    src = open(os.path.join(ROOT, "scripts", "slippage.py")).read()
    for bad in ("submit_order", "cancel_order", "close_position", "heartbeat", '"POST"', '"DELETE"', '"PUT"'):
        assert bad not in src


def test_other_sip_errors_skip_the_order_instead_of_iex(tmp_path):
    rows = S.main(str(tmp_path), "2026-12-01", api=Api([order(1)], sip_ok=False, error=429), now=NOW,
                  sleep=lambda s: None)
    assert rows == []


def test_requests_are_paced_one_a_second(tmp_path):
    t = [0.0]
    stamps, slept = [], []

    class Timed(Api):
        def quote_before(self, *a, **kw):
            stamps.append(t[0])
            return super().quote_before(*a, **kw)

    def sleep(s):
        slept.append(s)
        t[0] += s

    S.main(str(tmp_path), "2026-12-01", api=Timed([order(1), order(2, filled_at="2026-12-07T15:10:00Z")]), now=NOW,
           clock=lambda: t[0], sleep=sleep, budget=1e9)
    assert len(stamps) == 4 and all(b - a >= 1.0 for a, b in zip(stamps, stamps[1:]))
    assert slept
