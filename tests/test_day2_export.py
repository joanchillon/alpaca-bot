"""Account 2's export (scripts/day2_export.py): read only, fills labelled by strategy, daily equity."""

import csv
import os
import sys
from datetime import datetime, timezone

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import day2_export as D  # noqa: E402


class Api:
    """Only the GET methods the export may use; anything else would fail the test."""

    def __init__(self, n_orders=3):
        self.calls = []
        self.all = [{"id": f"o{i}", "client_order_id": f"momo-QQQ-2026120{i}", "submitted_at": f"2026-12-0{3 + i % 3}T15:00:00Z"}
                    for i in range(n_orders)]

    def fills(self, after=None):
        self.calls.append(("fills", after))
        return [{"id": "f1", "transaction_time": "2026-12-03T15:01:02.5Z", "symbol": "QQQ", "side": "buy",
                 "qty": "10", "price": "500.5", "order_id": "o0"},
                {"id": "f2", "transaction_time": "2026-12-03T20:59:00Z", "symbol": "PSQ", "side": "sell",
                 "qty": "4", "price": "40", "order_id": "zzz"}]

    def orders(self, status="all", after=None, limit=500, nested=True):
        self.calls.append(("orders", status))
        assert status == "closed"
        i = 0 if not hasattr(self, "_page") else self._page
        self._page = i + limit
        return self.all[i:i + limit]

    def portfolio_history(self, period="1M", timeframe="1D"):
        self.calls.append(("history", period))
        return {"timestamp": [1764738000, 1764824400, 1764910800], "equity": [100000.0, None, 99500.0],
                "profit_loss": [0.0, None, -500.0], "profit_loss_pct": [0.0, None, -0.005]}


def test_export_writes_fills_by_strategy_and_daily_equity(tmp_path):
    api = Api()
    D.main(str(tmp_path), "2026-12-03", api=api)
    fills = list(csv.DictReader(open(tmp_path / "fills.csv")))
    assert [(r["strategy"], r["symbol"], r["value"], r["strategy_src"]) for r in fills] ==         [("momo", "QQQ", "5005.0", "order"), ("unknown", "PSQ", "160.0", "none")]
    assert fills[0]["time_utc"] == "2026-12-03 15:01:02"
    assert list(fills[0]) == D.FILL_COLS and not any(c == "id" or c.endswith("_id") for c in D.FILL_COLS)   # no account, order or fill ids
    eq = list(csv.DictReader(open(tmp_path / "equity_daily.csv")))
    assert [r["equity"] for r in eq] == ["100000.0", "99500.0"]          # days with no value are left out
    assert {c[0] for c in api.calls} == {"fills", "orders", "history"}


def test_orders_follow_the_pages():
    api = Api(n_orders=1200)
    assert len(D.all_orders(api, None)) == 1200


class TimeApi:
    """Pages like Alpaca: oldest first, `after` exclusive and to the second (A-AFT)."""

    def __init__(self, orders):
        self.all, self.afters = orders, []

    def orders(self, status="all", after=None, limit=500, nested=True):
        self.afters.append(after)
        cut = None if after is None else after.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return [o for o in self.all if cut is None or o["submitted_at"] > cut][:limit]


def test_orders_sharing_the_page_boundary_second_are_not_lost():
    # 499 early orders, then 3 in the same second: the first page ends inside that second
    orders = [{"id": f"a{i}", "submitted_at": f"2026-12-03T14:{i // 60:02d}:{i % 60:02d}Z"} for i in range(499)]
    orders += [{"id": f"b{i}", "submitted_at": "2026-12-03T15:00:00Z"} for i in range(3)]
    api = TimeApi(orders)
    got = D.all_orders(api, None)
    assert sorted(o["id"] for o in got) == sorted(o["id"] for o in orders)       # none lost, none repeated
    assert len(got) == len(orders)
    assert api.afters[1] == datetime(2026, 12, 3, 14, 59, 59, tzinfo=timezone.utc)   # 1 s before the last seen


def test_orders_stop_when_a_page_brings_nothing_new():
    orders = [{"id": f"c{i}", "submitted_at": "2026-12-03T15:00:00Z"} for i in range(600)]
    got = D.all_orders(TimeApi(orders), None)
    assert len(got) == 500 and len({o["id"] for o in got}) == 500                  # ends, no endless loop


def test_script_only_reads():
    src = open(os.path.join(ROOT, "scripts", "day2_export.py"), encoding="utf-8").read()
    for word in ("submit_order", "close_position", "cancel_order", "heartbeat", "configure", "DATA"):
        assert word not in src, word


def test_exits_with_broker_ids_get_the_strategy_that_opened_the_position():
    """Forensic report section 5: account 2's exits came out without a strategy. close_position and stop loss legs
    carry ids the broker made up; they belong to the strategy whose buy opened the position."""
    orders = [{"id": "a", "client_order_id": "day-in-NVDA-20261203143700"},
              {"id": "b", "client_order_id": "3f9c2e1a-0b4d-4c55-9e0f-1a2b3c4d5e6f"},          # its stop loss leg
              {"id": "c", "client_order_id": "momo-QQQ-20261203"},
              {"id": "d", "client_order_id": "deadbeef-0000-4000-8000-000000000000"}]         # close_position
    fills = [{"transaction_time": "2026-12-03T20:00:00Z", "symbol": "QQQ", "side": "sell", "qty": "3", "price": "500",
              "order_id": "d"},
             {"transaction_time": "2026-12-03T14:37:00Z", "symbol": "NVDA", "side": "buy", "qty": "5", "price": "180",
              "order_id": "a"},
             {"transaction_time": "2026-12-03T14:50:00Z", "symbol": "NVDA", "side": "sell", "qty": "5", "price": "178",
              "order_id": "b"},
             {"transaction_time": "2026-12-03T15:00:00Z", "symbol": "QQQ", "side": "buy", "qty": "3", "price": "499",
              "order_id": "c"}]
    rows = D.fill_rows(fills, orders)
    assert [(r["symbol"], r["side"], r["strategy"], r["strategy_src"]) for r in rows] == [
        ("NVDA", "buy", "day", "order"), ("NVDA", "sell", "day", "position"),
        ("QQQ", "buy", "momo", "order"), ("QQQ", "sell", "momo", "position")]


@pytest.mark.parametrize("stamp, session", [
    ("2026-12-05T05:00:00+00:00", "2026-12-04"),   # midnight New York after a Friday (winter): was dated Saturday
    ("2026-12-05T00:00:00+00:00", "2026-12-04"),   # midnight UTC after that Friday
    ("2026-12-04T21:00:00+00:00", "2026-12-04"),   # the close itself
    ("2026-12-08T05:00:00+00:00", "2026-12-07"),   # after a Monday: was dated Tuesday
    ("2026-07-07T04:00:00+00:00", "2026-07-06"),   # midnight New York in summer
    ("2026-07-07T05:00:00+00:00", "2026-07-06"),   # 05:00 UTC in summer is 01:00 New York
])
def test_daily_equity_is_dated_by_its_own_session(stamp, session):
    t = int(datetime.fromisoformat(stamp).timestamp())
    rows = D.equity_rows({"timestamp": [t], "equity": [1.0], "profit_loss": [0.0], "profit_loss_pct": [0.0]})
    assert rows[0]["date"] == session
