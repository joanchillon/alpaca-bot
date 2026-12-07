"""The server's risk gate count reaches the GitHub bot through the heartbeat (" RB<n>"), with no keys on the
server and nothing written to data/ there (A 2.1b follow-up)."""

import csv
import os
from datetime import date, datetime, timezone

import bot
import health
import orders
import main as server_main


def _log(rows):
    os.makedirs(orders.SERVER_LOG_DIR, exist_ok=True)
    with open(os.path.join(orders.SERVER_LOG_DIR, "risk_log_server.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(orders.LOG_HEADER)
        for t in rows:
            w.writerow([t, "would_risk_block", "main/day", "AAA", "buy", "10", "100", "paused: no new entries"])


def test_counts_only_todays_rows_in_new_york_time():
    # 2026-12-07 New York: from 05:00 UTC on Dec 7 to 04:59 UTC on Dec 8
    _log(["2026-12-07 03:00:00", "2026-12-07 14:35:00", "2026-12-07 20:59:00", "2026-12-08 04:30:00"])
    assert orders.server_blocks_today(date(2026, 12, 7)) == 3


def test_no_log_is_zero_and_a_broken_log_is_minus_one():
    assert orders.server_blocks_today(date(2026, 12, 7)) == 0
    os.makedirs(orders.SERVER_LOG_DIR, exist_ok=True)
    with open(os.path.join(orders.SERVER_LOG_DIR, "risk_log_server.csv"), "w") as f:
        f.write("time_utc,mode\nnot a time,x\n")
    assert orders.server_blocks_today(date(2026, 12, 7)) == -1


def test_heartbeat_name_keeps_rb_and_stays_short():
    t = datetime(2026, 12, 7, 15, 10)
    assert server_main.heartbeat_name(t, "1a2b3c4", [], 0) == "server 2026-12-07 15:10 UTC v1a2b3c4"
    name = server_main.heartbeat_name(t, "1a2b3c4", ["day", "momo", "overnight", "ibs", "spym", "gap", "trend"], 12)
    assert len(name) <= server_main.NAME_MAX and " RB12 " in name
    seen = name[len("server "):].replace(" UTC", "")           # what bot.py reads
    assert health.parse_rb(seen) == 12
    t_seen, errs = health.parse_seen(seen)
    assert t_seen == datetime(2026, 12, 7, 15, 10, tzinfo=timezone.utc) and errs[0] == "day"


def test_parse_rb():
    assert health.parse_rb("2026-12-07 15:10 vabc ERR momo") == 0
    assert health.parse_rb("2026-12-07 15:10 vabc RB3") == 3
    assert health.parse_rb("2026-12-07 15:10 vabc RB-1") == -1
    assert health.parse_rb("") == 0


def test_bot_records_the_days_highest_count(tmp_path):
    now = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)
    bot.record_server_blocks(str(tmp_path), "2026-12-07 14:50 vabc", now)
    assert not (tmp_path / "server_risk_blocks.csv").exists()          # nothing logged: no file
    bot.record_server_blocks(str(tmp_path), "2026-12-07 14:50 vabc RB2", now)
    bot.record_server_blocks(str(tmp_path), "2026-12-07 15:50 vabc RB5", now.replace(hour=16))
    bot.record_server_blocks(str(tmp_path), "2026-12-07 16:50 vabc RB-1", now.replace(hour=17))
    rows = list(csv.DictReader(open(tmp_path / "server_risk_blocks.csv")))
    assert rows == [{"date_et": "2026-12-07", "rows": "5", "seen_utc": "2026-12-07 16:00"}]


def test_health_alerts_once_a_day_when_the_server_gate_logged(tmp_path):
    import test_health as TH
    fills = tmp_path / "f.csv"
    fills.write_text("time_utc,strategy,symbol,side,qty,price,value,order_id\n")
    ctx = TH.Ctx(datetime(2026, 12, 7, 16, 0, tzinfo=timezone.utc), {}, True)
    found = health.check(ctx, TH.owner, str(fills), "2026-12-07 15:55 vabc RB4")
    assert [k for k, _ in found] == ["server-rb-2026-12-07"] and "4 order(s)" in found[0][1]
    state = {}
    assert len(health.new_alerts(state, found)) == 1
    assert health.new_alerts(state, health.check(ctx, TH.owner, str(fills), "2026-12-07 15:55 vabc RB6")) == []
    assert health.check(ctx, TH.owner, str(fills), "2026-12-07 15:55 vabc") == []
