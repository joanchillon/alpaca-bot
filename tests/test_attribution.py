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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bot  # noqa: E402
import fills_io  # noqa: E402
import health  # noqa: E402

CLOSE_ID = "syn-close-emr"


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
    return {"id": "f-" + qty, "transaction_time": "2026-01-06T20:28:22Z", "symbol": "EMR", "side": "sell",
            "qty": qty, "price": "98.0", "order_id": order_id}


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
        _orders_csv(d, [["2026-01-06 20:28:20", "swing", "EMR", "sell all", "8", "", "", "exit", CLOSE_ID, "pending_new"]])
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
        _orders_csv(d, [["2026-01-06 20:28:20", "swing", "BTC/USD", "sell all", "1", "", "", "x", "o9", "new"]])
        fill = {"id": "f", "transaction_time": "2026-01-06T20:28:22Z", "symbol": "BTC/USD", "side": "sell",
                "qty": "1", "price": "60000", "order_id": "o9"}
        bot.record_fills(FakeApi([fill]), {})
        assert _fills(d)[0]["strategy"] == "crypto"
    _with_data(run)


def test_execution_report_credits_closes_on_a_later_day():
    def run(d):
        _orders_csv(d, [["2026-01-06 20:28:20", "swing", "EMR", "sell all", "8", "", "", "exit", CLOSE_ID, "pending_new"]])
        orders = [{"id": CLOSE_ID, "client_order_id": "6f2c1d0e-uuid", "symbol": "EMR", "status": "filled",
                   "created_at": "2026-01-06T20:28:20Z"}]
        ctx = SimpleNamespace(api=FakeApi(orders=orders), now=datetime(2026, 1, 7, tzinfo=timezone.utc),
                              positions={}, equity=100000.0)
        bot.write_execution(ctx)
        with open(os.path.join(d, "info_execution.csv")) as f:
            rows = {r["Strategy"]: r for r in csv.DictReader(f)}
        assert rows["swing"]["Orders 7d"] == "1" and rows["swing"]["Filled"] == "1"
        assert rows["daily"]["Orders 7d"] == "0"
    _with_data(run)


# Made up data in the shape of data/orders.csv and data/fills.csv (no real account data). Swing buys PG and EMR,
# then closes both with close(); the close fills were credited to "daily" by the old code. Crypto and day trading
# rows are there to show other strategies are left alone.
SYN_ORDERS = [
    ["2026-01-05 20:26:50", "swing", "PG", "buy", "", "1000.0", "", "signal", "syn-buy-pg", "accepted"],
    ["2026-01-05 20:26:50", "swing", "EMR", "buy", "", "500.0", "", "signal", "syn-buy-emr", "accepted"],
    ["2026-01-05 21:00:00", "crypto", "BTC/USD", "buy", "", "300.0", "", "signal", "syn-buy-btc", "accepted"],
    ["2026-01-06 20:28:20", "swing", "PG", "sell all", "10", "", "", "exit", "syn-close-pg", "pending_new"],
    ["2026-01-06 20:28:20", "swing", "EMR", "sell all", "5", "", "", "exit", "syn-close-emr", "pending_new"],
]
SYN_FILLS = [
    ["2026-01-05 20:26:52", "swing", "PG", "buy", "10.0", "100.0", "1000.0", "syn-buy-pg"],
    ["2026-01-05 20:26:52", "swing", "EMR", "buy", "5.0", "100.0", "500.0", "syn-buy-emr"],
    ["2026-01-05 21:00:01", "crypto", "BTC/USD", "buy", "0.01", "30000.0", "300.0", "syn-buy-btc"],
    ["2026-01-06 14:35:00", "day", "AMD", "buy", "4.0", "50.0", "200.0", "syn-day-1"],
    ["2026-01-06 15:10:00", "day", "AMD", "sell", "4.0", "51.0", "204.0", "syn-day-2"],
    ["2026-01-06 20:28:21", "daily", "PG", "sell", "4.0", "99.0", "396.0", "syn-close-pg"],
    ["2026-01-06 20:28:22", "daily", "PG", "sell", "6.0", "99.0", "594.0", "syn-close-pg"],
    ["2026-01-06 20:28:22", "daily", "EMR", "sell", "5.0", "98.0", "490.0", "syn-close-emr"],
]


def test_close_fills_read_with_the_right_strategy_and_the_file_untouched():
    """Close fills written under "daily" are read as swing; nothing else moves; fills.csv is never rewritten (A 1.x)."""
    def run(d):
        _orders_csv(d, SYN_ORDERS)
        path = os.path.join(d, "fills.csv")
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(bot.FILL_HEADER)
            w.writerows(SYN_FILLS)
        with open(path, "rb") as f:
            raw_before = f.read()
        old = health.TEST_START
        health.TEST_START = "2026-01-01"
        try:
            n = bot.relabel_fills()
            pl = health.strategy_pl(path, {})
        finally:
            health.TEST_START = old
        with open(path, "rb") as f:
            assert f.read() == raw_before                                # raw file byte for byte
        assert n == 3 and bot.relabel_fills() == 3                       # a count, the same every time
        written, read = _fills(d), fills_io.load_fills(d)
        moved = [(a, b) for a, b in zip(written, read) if a["strategy"] != b["strategy"]]
        assert len(moved) == 3 and len(read) == len(written)
        for a, b in moved:
            assert a["strategy"] == "daily" and b["strategy"] == "swing" and b["strategy_recorded"] == "daily"
            same = {k: v for k, v in b.items() if k not in ("strategy", "strategy_recorded")}
            assert {k: v for k, v in a.items() if k != "strategy"} == same
        # read with the order log: swing really lost 20, daily has nothing
        assert round(pl["swing"], 2) == -20.0 and abs(pl.get("daily", 0)) < 0.01
        assert round(pl["crypto"]) == -300 and round(pl["day"]) == 4
    _with_data(run)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
