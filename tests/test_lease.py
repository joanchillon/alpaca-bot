"""Lease, A 2.3 PR 1 (log mode): installation id, data/LEASE status, copy detector, heartbeat and health issues.
Nothing here may block an order."""

import os
import re
from datetime import datetime, timezone

import pytest

import health
import lease
import main as server_main
import switch

LEASE = "# comment\nserver-main=1a2b3c4d\nserver-day2=github-actions\nbot-main=github-actions\n"


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(lease, "_seen", {"dup": False, "wrote": None})


def test_install_id_is_made_once_and_kept(tmp_path):
    p = str(tmp_path / "id")
    a = lease.install_id(p)
    assert len(a) == 8 and all(c in "0123456789abcdef" for c in a)
    assert lease.install_id(p) == a                                      # same installation, same id
    assert lease.install_id(str(tmp_path / "other")) != a                  # a new VM gets another one


def test_install_id_bad_file_or_github(tmp_path, monkeypatch):
    p = tmp_path / "id"
    p.write_text("not-an-id\n")
    assert lease.install_id(str(p)) is None                                # PR 2 will not trade with no id
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert lease.install_id(str(p)) == "github-actions" and lease.role() == "server-day2"


def test_parse_ignores_comments_and_unknown_roles():
    assert lease.parse(LEASE + "other=x\nserver-main # nothing\n") == {
        "server-main": "1a2b3c4d", "server-day2": "github-actions", "bot-main": "github-actions"}


@pytest.mark.parametrize("text,age,role,me,want", [
    (LEASE, 60, "server-main", "1a2b3c4d", ""),                  # holder
    (LEASE, 60, "server-main", "99999999", "L!"),                # another installation holds it
    (LEASE, 60, "server-main", None, "L!"),                      # no id: never the holder
    (LEASE, 60, "server-day2", "github-actions", ""),
    ("server-main=pending\n", 60, "server-main", "99999999", ""),  # no holder chosen yet: nothing to report
    ("server-day2=github-actions\n", 60, "server-main", "1a2b3c4d", "L?"),   # role missing
    (LEASE, 901, "server-main", "1a2b3c4d", "L?"),               # older than 15 minutes
    (None, None, "server-main", "1a2b3c4d", "L?"),               # never read
])
def test_status(text, age, role, me, want):
    assert lease.status(text, age, role, me) == want


def test_detector_sees_a_second_copy_only_after_writing_once():
    me, other = "@1a2b3c4d.aaaa", "@1a2b3c4d.bbbb"
    assert lease.check_copy(f"server 2026-12-07 15:00 UTC vabc {other}", me) is False   # at start: the copy before
    assert lease.check_copy(f"server 2026-12-07 15:10 UTC vabc {me}", me) is False      # only this one
    assert lease.check_copy(f"server 2026-12-07 15:13 UTC vabc {other}", me) is True    # another wrote after us
    assert lease.check_copy(f"server 2026-12-07 15:20 UTC vabc {me}", me) is True       # stays on until restart


def test_detector_ignores_names_without_a_tag():
    me = "@gh.aaaa"
    lease.check_copy("", me)
    assert lease.check_copy("server 2026-12-07 15:10 UTC vabc RB2 ERR momo", me) is False


def test_heartbeat_name_keeps_rb_flags_and_err():
    t = datetime(2026, 12, 7, 15, 10)
    assert server_main.heartbeat_name(t, "abc1234", [], 0) == "server 2026-12-07 15:10 UTC vabc1234"   # as before
    n = server_main.heartbeat_name(t, "abc1234", ["momo"], 0, "L!", "@1a2b3c4d.f0e1")
    assert n == "server 2026-12-07 15:10 UTC vabc1234 L! @1a2b3c4d.f0e1 ERR momo" and len(n) <= 64
    full = server_main.heartbeat_name(t, "abc1234", ["momo"], 2, "L! D!", "@1a2b3c4d.f0e1")
    assert full == "server 2026-12-07 15:10 UTC vabc1234 RB2 L! D! ERR momo"       # no room: the tag gives way
    n = server_main.heartbeat_name(t, "abc1234", ["momo"], 2, "L!", "@1a2b3c4d.f0e1")
    long = server_main.heartbeat_name(t, "abc1234", ["day", "momo", "overnight"], 2, "L!", "@1a2b3c4d.f0e1")
    assert "@" not in long and "RB2 L! ERR day,momo" in long and len(long) <= 64   # the tag gives way to ERR
    seen = n[len("server "):].replace(" UTC", "")
    assert health.parse_seen(seen)[1] == ["momo"] and health.parse_rb(seen) == 2      # readers still work


def test_lease_flags_log_only(monkeypatch):
    class Api:
        def __init__(self, name):
            self.name = name

        def watchlists(self):
            return [{"name": self.name}]

    monkeypatch.setattr(switch, "lease", lambda now=None: (LEASE, 60))
    me = "@99999999.aaaa"
    assert server_main.lease_flags(Api("server x"), "99999999", me) == "L!"
    assert server_main.lease_flags(Api("server y @99999999.bbbb"), "99999999", me) == "L! D!"
    monkeypatch.setattr(switch, "lease", lambda now=None: (None, None))
    lease._seen.update(dup=False, wrote=None)                           # a new process
    assert server_main.lease_flags(Api("server z"), "1a2b3c4d", "@1a2b3c4d.cccc") == "L?"


def test_switch_reads_the_lease_in_the_same_fetch():
    assert switch.lease() == (None, None)
    switch.paused(now=1000.0)
    text, age = switch.lease(now=1060.0)
    assert lease.parse(text)["server-main"] == "pending" and age == 60.0


def test_health_issues_for_l_and_d(tmp_path):
    from test_health import Ctx, owner
    now = datetime(2026, 12, 7, 16, 0, tzinfo=timezone.utc)                 # 11:00 New York, market open
    fills = tmp_path / "f.csv"
    fills.write_text("time_utc,strategy,symbol,side,qty,price,value,order_id\n")
    keys = dict(health.check(Ctx(now, {}, True), owner, str(fills), "2026-12-07 15:55 vabc L! D! @1a2b3c4d.f0e1"))
    assert set(keys) == {"lease-other-2026-12-07", "dup-server-2026-12-07"}
    assert health.check(Ctx(now, {}, True), owner, str(fills), "2026-12-07 15:55 vabc L? @1a2b3c4d.f0e1") == []


def test_lease_file_on_main_is_log_mode_ready():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    got = lease.parse(open(os.path.join(root, "data", "LEASE"), encoding="utf-8").read())
    # server-main is "pending" until Joan moves it with lease.yml, then an 8-hex installation id (549bb34a, Dec 7)
    assert set(got) == {"server-main", "server-day2", "bot-main"}
    assert got["server-main"] == "pending" or re.fullmatch(r"[0-9a-f]{8}", got["server-main"])
    assert got["server-day2"] == "github-actions" and got["bot-main"] == "github-actions"


def test_lease_is_log_only():
    """PR 1 must not block: the order door does not read the lease yet."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for f in ("orders.py", "risk.py", os.path.join("server", "daytrader.py")):
        assert "lease" not in open(os.path.join(root, f), encoding="utf-8").read(), f
