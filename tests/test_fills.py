"""Regression tests for A 1.1: fills are never recorded twice, and state files are written atomically.

Bug (audit 2026-12-06, P1): record_fills() appended to fills.csv at the start of a run, but the "last fill seen"
marker was saved in state.json only at the end. When Alpaca failed while Ctx was built (a 503 on the account call),
main() stopped, loop.sh still committed data/, and the next run wrote the same fills again.
"""

import csv
import json
import os
import shutil
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bot  # noqa: E402


def _fill(fid, t="2026-12-03T14:41:44Z", sym="ACN", side="sell", qty="5", price="250.0"):
    return {"id": fid, "transaction_time": t, "symbol": sym, "side": side, "qty": qty, "price": price,
            "order_id": "o-" + fid}


class OutageApi:
    """Fills come back fine, then the account call fails, as during an Alpaca outage."""

    def __init__(self, fills):
        self._fills = list(fills)

    def configure(self, **kw):
        return {}

    def fills(self, after=None):
        return [f for f in self._fills if not after or f["transaction_time"] >= after]

    def get_order(self, oid):
        return {"client_order_id": ""}

    def account(self):
        raise RuntimeError("503 Service Unavailable")


@pytest.fixture
def data_dir(monkeypatch):
    d = tempfile.mkdtemp()
    old_owned = dict(bot.OWNED)
    monkeypatch.setattr(bot, "DATA", d)
    monkeypatch.delenv("ALERT_FILE", raising=False)
    yield d
    bot.OWNED.clear()
    bot.OWNED.update(old_owned)
    shutil.rmtree(d)


def _rows(d):
    with open(os.path.join(d, "fills.csv")) as f:
        return list(csv.DictReader(f))


def _run_main_with(monkeypatch, api):
    monkeypatch.setattr(bot, "Alpaca", lambda **kw: api)
    with pytest.raises(RuntimeError):
        bot.main()


def test_two_failed_runs_do_not_duplicate_fills(data_dir, monkeypatch):
    api = OutageApi([_fill("f1"), _fill("f2", qty="3")])
    _run_main_with(monkeypatch, api)
    _run_main_with(monkeypatch, api)
    rows = _rows(data_dir)
    assert len(rows) == 2                                           # the old code wrote 4 rows here
    assert [r["fill_id"] for r in rows] == ["f1", "f2"]
    with open(os.path.join(data_dir, "state.json")) as f:          # saved right after the fills
        assert json.load(f)["last_fill_time"] == "2026-12-03T14:41:44Z"


def test_fill_ids_in_the_file_win_even_without_state(data_dir, monkeypatch):
    api = OutageApi([_fill("f1"), _fill("f2", t="2026-12-03T15:00:00Z")])
    _run_main_with(monkeypatch, api)
    os.remove(os.path.join(data_dir, "state.json"))                 # state lost: every fill comes back again
    _run_main_with(monkeypatch, api)
    assert [r["fill_id"] for r in _rows(data_dir)] == ["f1", "f2"]


def test_two_real_fills_with_the_same_numbers_are_both_kept(data_dir):
    bot.record_fills(OutageApi([_fill("a"), _fill("b")]), {})      # same time, symbol, qty and price
    assert [r["fill_id"] for r in _rows(data_dir)] == ["a", "b"]


def test_old_file_without_fill_id_keeps_its_rows(data_dir):
    old = ["time_utc", "strategy", "symbol", "side", "qty", "price", "value", "order_id"]
    row = ["2026-12-01 22:09:22", "crypto", "BTC/USD", "buy", "0.08", "60242.84", "4903.52", "x-1"]
    with open(os.path.join(data_dir, "fills.csv"), "w", newline="") as f:
        csv.writer(f).writerows([old, row])
    bot.record_fills(OutageApi([_fill("f9")]), {})
    rows = _rows(data_dir)
    assert len(rows) == 2
    assert [rows[0][h] for h in old] == row and rows[0]["fill_id"] == ""
    assert rows[1]["fill_id"] == "f9"


def test_unreadable_state_stops_the_run_and_alerts(data_dir, monkeypatch):
    path = os.path.join(data_dir, "state.json")
    with open(path, "w") as f:
        f.write('{"last_fill_time": "2026-')                       # cut off mid write
    alert = os.path.join(data_dir, "alert.md")
    monkeypatch.setenv("ALERT_FILE", alert)

    def no_api(**kw):
        raise AssertionError("must not talk to Alpaca with an unreadable state")
    monkeypatch.setattr(bot, "Alpaca", no_api)
    assert bot.main() == 1
    with open(alert) as f:
        assert "state.json" in f.read()
    with open(path) as f:                                           # left as it was, for a person to restore
        assert f.read() == '{"last_fill_time": "2026-'
    assert not os.path.exists(os.path.join(data_dir, "fills.csv"))


def test_write_atomic_keeps_the_old_file_if_interrupted(data_dir, monkeypatch):
    path = os.path.join(data_dir, "state.json")
    bot.write_atomic(path, '{"a": 1}')

    def boom(src, dst):
        raise OSError("killed")
    monkeypatch.setattr(bot.os, "replace", boom)
    with pytest.raises(OSError):
        bot.write_atomic(path, '{"a": 2}')
    with open(path) as f:
        assert json.load(f) == {"a": 1}
    assert os.listdir(data_dir) == ["state.json"]                  # no temp file left behind


def test_duplicate_finder_flags_only_extra_copies():
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import find_duplicate_fills as fd
    row = {"time_utc": "2026-12-03 14:41:44", "strategy": "day", "symbol": "ACN", "side": "sell", "qty": "5.0",
           "price": "250.0", "order_id": "o1", "fill_id": ""}
    twin = dict(row)                                               # a real second fill with the same numbers
    new = dict(row, fill_id="f9")
    act = {"order_id": "o1", "transaction_time": "2026-12-03T14:41:44.123Z", "side": "sell", "qty": "5",
           "price": "250"}
    assert [d[0] for d in fd.duplicates([row, twin, new], [act])] == [3]        # one at Alpaca: line 3 is extra
    assert fd.duplicates([row, twin], [act, dict(act)]) == []                    # two at Alpaca: both real


def test_fills_csv_is_byte_for_byte_unchanged_by_a_full_run(data_dir, monkeypatch):
    """Permanent (A 1.x): a full main() with no new fills, a wrong label to correct, the sheet and the health check
    leaves data/fills.csv exactly as it was. Labels are corrected only when reading (fills_io.load_fills)."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    import test_bot as TB
    import fills_io
    rows = [["2026-12-02 15:00:00", "daily", "SPY", "buy", "10.0", "600.0", "6000.0", "spy-buy-1", "f1"],
            ["2026-12-03 20:28:22", "daily", "PG", "sell", "5.0", "99.0", "495.0", "close-pg", ""]]
    with open(os.path.join(data_dir, "fills.csv"), "w", newline="") as f:
        csv.writer(f).writerows([bot.FILL_HEADER] + rows)
    with open(os.path.join(data_dir, "orders.csv"), "w", newline="") as f:
        csv.writer(f).writerows([bot.ORDER_HEADER,
                                 ["2026-12-03 20:28:20", "swing", "PG", "sell all", "5", "", "", "exit", "close-pg", "new"]])
    with open(os.path.join(data_dir, "PAUSE_STATE"), "w") as f:
        f.write("running\n")
    with open(os.path.join(data_dir, "fills.csv"), "rb") as f:
        before = f.read()
    now = datetime(2026, 12, 3, 15, 32, tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)
    fake = TB.FakeApi(now)                                  # its only fill is f1, already recorded
    monkeypatch.setattr(bot, "Alpaca", lambda live=False: fake)
    assert bot.main(now) == 0
    with open(os.path.join(data_dir, "fills.csv"), "rb") as f:
        assert f.read() == before
    assert [r["strategy"] for r in fills_io.load_fills(data_dir)] == ["daily", "swing"]
    assert os.path.exists(os.path.join(data_dir, "trades_sheet.csv"))   # the sheet files were rebuilt in this run
