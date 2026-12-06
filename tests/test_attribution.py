"""Regression tests: fills and the execution report credit closing orders to the strategy that placed them.

Bug (2026-12-04): swing closed 5 positions with close() (Alpaca's close position call gives the order no "swing-"
prefix, and close() forgets the owner at once). The next run credited the 11 fills to "daily", so the health check
reported swing down $8,098 when it was down about $82.
"""

import csv
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import bot  # noqa: E402
import health  # noqa: E402

CLOSE_ID = "834a0aea-7bc2-4bef-95fb-e58f12573892"


class FakeApi:
    def __init__(self, fills=(), orders=()):
        self._fills, self._orders = list(fills), list(orders)

    def fills(self, after=None):
        return self._fills

    def get_order(self, oid):
        return {"client_order_id": "6f2c1d0e-uuid-from-alpaca"}     # close position orders carry no prefix

    def orders(self, status="all", after=None, nested=False):
        return self._orders


def _orders_csv(d, rows):
    with open(os.path.join(d, "orders.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(bot.ORDER_HEADER)
        w.writerows(rows)


def _fills(d):
    with open(os.path.join(d, "fills.csv")) as f:
        return list(csv.DictReader(f))


def _sell(qty="3", order_id=CLOSE_ID):
    return {"id": "f-" + qty, "transaction_time": "2026-12-04T20:28:22Z", "symbol": "EMR", "side": "sell",
            "qty": qty, "price": "166.1", "order_id": order_id}


def _with_data(fn):
    old_data, old_owned = bot.DATA, dict(bot.OWNED)
    d = tempfile.mkdtemp()
    bot.DATA = d
    bot.OWNED.clear()
    try:
        return fn(d)
    finally:
        bot.DATA = old_data
        bot.OWNED.clear()
        bot.OWNED.update(old_owned)
        shutil.rmtree(d)


def test_close_fill_credited_to_the_strategy_that_placed_it():
    def run(d):
        _orders_csv(d, [["2026-12-04 20:28:20", "swing", "EMR", "sell all", "8", "", "", "exit", CLOSE_ID, "pending_new"]])
        bot.record_fills(FakeApi([_sell("3"), _sell("6")]), {})
        assert [r["strategy"] for r in _fills(d)] == ["swing", "swing"]
        assert bot.OWNED == {}                      # ownership memory (used for sizing) is not touched
    _with_data(run)


def test_without_an_order_log_the_old_guess_is_kept():
    def run(d):
        bot.record_fills(FakeApi([_sell()]), {})
        assert _fills(d)[0]["strategy"] == "daily"   # unchanged fallback when the bot has no record of the order
    _with_data(run)


def test_fixed_owner_symbols_are_not_relabelled():
    def run(d):
        _orders_csv(d, [["2026-12-04 20:28:20", "swing", "BTC/USD", "sell all", "1", "", "", "x", "o9", "new"]])
        fill = {"id": "f", "transaction_time": "2026-12-04T20:28:22Z", "symbol": "BTC/USD", "side": "sell",
                "qty": "1", "price": "60000", "order_id": "o9"}
        bot.record_fills(FakeApi([fill]), {})
        assert _fills(d)[0]["strategy"] == "crypto"
    _with_data(run)


def test_execution_report_credits_closes_on_a_later_day():
    def run(d):
        _orders_csv(d, [["2026-12-04 20:28:20", "swing", "EMR", "sell all", "8", "", "", "exit", CLOSE_ID, "pending_new"]])
        orders = [{"id": CLOSE_ID, "client_order_id": "6f2c1d0e-uuid", "symbol": "EMR", "status": "filled",
                   "created_at": "2026-12-04T20:28:20Z"}]
        ctx = SimpleNamespace(api=FakeApi(orders=orders), now=datetime(2026, 12, 5, tzinfo=timezone.utc),
                              positions={}, equity=100000.0)
        bot.write_execution(ctx)
        with open(os.path.join(d, "info_execution.csv")) as f:
            rows = {r["Strategy"]: r for r in csv.DictReader(f)}
        assert rows["swing"]["Orders 7d"] == "1" and rows["swing"]["Filled"] == "1"
        assert rows["daily"]["Orders 7d"] == "0"
    _with_data(run)


def test_relabel_of_the_real_dec_4_fills():
    """Replays the repo's own data: 11 fills move from daily to swing, swing shows about -$82, nothing else moves."""
    def run(d):
        for name in ("fills", "orders"):          # frozen copy of data/ from 2026-12-06 06:20 UTC (commit 8e26082)
            shutil.copy(os.path.join(HERE, "data", f"{name}_2026-12-06.csv"), os.path.join(d, f"{name}.csv"))
        path = os.path.join(d, "fills.csv")
        before = _fills(d)
        pl_before = health.strategy_pl(path, {})
        n = bot.relabel_fills()
        after = _fills(d)
        pl_after = health.strategy_pl(path, {})
        assert n == 11
        assert bot.relabel_fills() == 0                                  # safe to run every time
        changed = [(a, b) for a, b in zip(before, after) if a != b]
        assert len(changed) == 11 and len(after) == len(before)
        for a, b in changed:
            assert a["strategy"] == "daily" and b["strategy"] == "swing" and a["time_utc"].startswith("2026-12-04")
            assert {k: v for k, v in a.items() if k != "strategy"} == {k: v for k, v in b.items() if k != "strategy"}
        assert round(pl_before["swing"]) == -8098 and round(pl_before["daily"]) == 8015
        assert -83 < pl_after["swing"] < -82 and abs(pl_after.get("daily", 0)) < 0.01
        for k in pl_before:                                              # every other strategy is untouched
            if k not in ("swing", "daily"):
                assert pl_after[k] == pl_before[k]
        assert abs(sum(pl_after.values()) - sum(pl_before.values())) < 0.01   # total money unchanged
    _with_data(run)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
