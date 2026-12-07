"""Momentum cost capture (scripts/momo_costs.py): raw files are written once, never overwritten; costs are signed
so that a positive number is always a cost. No network."""

import json
import os
import sys
import tempfile
from datetime import date, datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import momo_costs as M  # noqa: E402


def _yahoo(day, n=390, price=100.0):
    t0 = int(datetime(day.year, day.month, day.day, 14, 30, tzinfo=timezone.utc).timestamp())
    return json.dumps({"chart": {"result": [{"timestamp": [t0 + 60 * i for i in range(n)],
                                             "indicators": {"quote": [{"close": [price] * n}]}}]}}).encode()


def test_only_finished_weekdays_of_the_last_week():
    days = M.days_to_capture(date(2026, 12, 9))                 # a Wednesday
    assert days == [date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 7), date(2026, 12, 8)]
    assert date(2026, 12, 9) not in days                         # today is never final


def test_raw_written_once_and_never_overwritten():
    with tempfile.TemporaryDirectory() as store:
        calls = []

        def fetcher(sym, day):
            calls.append((sym, day))
            return _yahoo(day)
        first = M.capture(store, date(2026, 12, 9), fetcher)
        assert len(first) == 10 and len(calls) == 10
        path = os.path.join(M.raw_dir(store), "QQQ_2026-12-08.json")
        before = open(path, "rb").read()
        second = M.capture(store, date(2026, 12, 9), lambda s, d: _yahoo(d, price=999.0))
        assert second == [] and open(path, "rb").read() == before
        assert M.save_raw(store, "QQQ", date(2026, 12, 8), b"other") is False


def test_short_or_failed_answers_are_not_saved():
    with tempfile.TemporaryDirectory() as store:
        assert M.capture(store, date(2026, 12, 9), lambda s, d: _yahoo(d, n=200)) == []
        assert M.capture(store, date(2026, 12, 9), lambda s, d: None) == []
        assert not os.path.exists(M.raw_dir(store)) or os.listdir(M.raw_dir(store)) == []


def test_cost_sign_and_decision_bar():
    fills = [
        {"time_utc": "2026-12-03 16:05:24", "strategy": "momo", "symbol": "QQQ", "side": "buy", "qty": "10", "price": "101", "order_id": "b"},
        {"time_utc": "2026-12-03 17:05:23", "strategy": "momo", "symbol": "QQQ", "side": "sell", "qty": "10", "price": "99", "order_id": "s"},
        {"time_utc": "2026-12-03 16:05:24", "strategy": "daily", "symbol": "QQQ", "side": "buy", "qty": "1", "price": "1", "order_id": "x"},
    ]
    ref_t = {datetime(2026, 12, 3, 16, 4, tzinfo=timezone.utc): 100.0, datetime(2026, 12, 3, 17, 4, tzinfo=timezone.utc): 100.0}
    rows = M.cost_rows(M.orders_from_fills(fills), lambda s, d: ref_t)
    assert [r[0] for r in rows] == ["b", "s"]                    # other strategies ignored
    assert rows[0][7] == "check" and rows[0][8] == "2026-12-03 16:05:00"
    assert rows[0][11] == 100.0 and rows[1][11] == 100.0          # paid 1% more, got 1% less: both costs
    assert rows[0][12] == 10.0 and rows[1][12] == 10.0


def test_missing_bars_leave_the_cost_blank():
    fills = [{"time_utc": "2026-12-03 16:05:24", "strategy": "momo", "symbol": "PSQ", "side": "buy", "qty": "1",
              "price": "27", "order_id": "p"}]
    row = M.cost_rows(M.orders_from_fills(fills), lambda s, d: None)[0]
    assert row[9] == "" and row[11] == "" and row[12] == ""


def test_derived_has_a_manifest():
    with tempfile.TemporaryDirectory() as store:
        M.capture(store, date(2026, 12, 4), lambda s, d: _yahoo(d))
        n, priced = M.write_derived(store, "data/fills.csv", [], "abc123")
        d = os.path.join(store, "momo_costs", "derived")
        man = json.load(open(os.path.join(d, "momo_fills_vs_decision_paper1.manifest.json")))
        assert man["code_sha"] == man["fills_sha"] == "abc123" and man["raw_files"] and (n, priced) == (0, 0)

