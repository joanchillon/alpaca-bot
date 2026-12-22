"""Alerts: only critical problems mention Joan (GitHub emails him only for mentions). Critical = the server or the
bot stopped, the pause not applied, a second copy or the lease (A 2.3), the keys refused."""

import os
import shutil
import subprocess
from datetime import datetime, timezone

import pytest

import bot
import health
from alpaca_api import AlpacaError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_critical_keys():
    for k in ("server-silent-2026-12-07", "lease-other-2026-12-07", "dup-server-2026-12-07"):
        assert health.is_critical(k), k
    for k in ("loss-crypto-2026-12-07", "server-err-momo-2026-12-07", "server-rb-2026-12-07", "order-1-SPY",
              "rejected-x", "stuck-IWM"):
        assert not health.is_critical(k), k


def test_new_alerts_keeps_its_old_answer():
    state = {}
    found = [("server-silent-d", "silent"), ("loss-x-d", "loss")]
    assert health.new_alerts_keyed(state, found) == found
    assert health.new_alerts(state, found) == []                       # once only, as before
    assert health.new_alerts({}, found) == ["silent", "loss"]


def test_paused_entries():
    rows = [("crypto", "BTC/USD", ["paused: no new entries", "cash"]), ("calm", "SPY", ["per order cap"]),
            ("crypto", "BTC/USD", ["paused: no new entries"])]
    msg = bot.paused_entries(rows)
    assert len(msg) == 1 and "crypto BTC/USD" in msg[0] and "SPY" not in msg[0]
    assert bot.paused_entries([("calm", "SPY", ["per order cap"])]) == []


def test_write_critical(tmp_path, monkeypatch):
    p = tmp_path / "c.md"
    monkeypatch.setenv("CRITICAL_FILE", str(p))
    bot.write_critical([])
    assert not p.exists()                                                 # nothing critical: no file, no issue
    bot.write_critical(["a"])
    bot.write_critical(["b"])
    assert p.read_text() == "* a\n* b\n"


def test_refused_keys_are_critical(tmp_path, monkeypatch):
    from test_bot import FakeApi

    class Refused(FakeApi):
        def account(self):
            raise AlpacaError(401, "unauthorized")

    p = tmp_path / "c.md"
    monkeypatch.setenv("CRITICAL_FILE", str(p))
    (tmp_path / "PAUSE_STATE").write_text("running\n")
    monkeypatch.setattr(bot, "DATA", str(tmp_path))
    now = datetime(2026, 12, 2, 15, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(bot, "Alpaca", lambda live=False: Refused(now))
    with pytest.raises(AlpacaError):
        bot.main(now)
    assert "refused the account 1 keys (HTTP 401)" in p.read_text()


def test_unreadable_state_is_critical(tmp_path, monkeypatch):
    (tmp_path / "state.json").write_text("{not json")
    p = tmp_path / "c.md"
    monkeypatch.setenv("CRITICAL_FILE", str(p))
    monkeypatch.setattr(bot, "DATA", str(tmp_path))
    assert bot.main(datetime(2026, 12, 2, 15, 0, tzinfo=timezone.utc)) == 1
    assert "state.json is unreadable" in p.read_text()


BASH = shutil.which("bash")


@pytest.mark.skipif(BASH is None, reason="needs bash")
@pytest.mark.parametrize("mention", ["yes", "no"])
def test_loop_alert_mentions_only_when_asked(tmp_path, mention):
    """Runs the alert() function of scripts/loop.sh with a fake gh that records what it would post."""
    src = open(os.path.join(ROOT, "scripts", "loop.sh"), encoding="utf-8").read()
    func = src[src.index("alert() {"):src.index("\n}\n", src.index("alert() {")) + 3]
    fake = tmp_path / "gh"
    fake.write_text('#!/usr/bin/env bash\nif [ "$2" = "list" ]; then exit 0; fi\n'
                    'for a in "$@"; do [ -f "$a" ] && cat "$a" >> "$LOG"; done\necho "ARGS $*" >> "$LOG"\n')
    fake.chmod(0o755)
    body = tmp_path / "b.md"
    body.write_text("* problem\n")
    log = tmp_path / "log"
    script = tmp_path / "t.sh"
    script.write_text(func.replace("\r\n", "\n") + f'\nalert "Alpaca CRITICAL" "{body.as_posix()}" yes {mention}\n')
    env = dict(os.environ, PATH=f"{tmp_path.as_posix()}:{os.environ.get('PATH', '')}", LOG=log.as_posix(),
               GITHUB_REPOSITORY="o/r", GITHUB_REPOSITORY_OWNER="owner")
    subprocess.run([BASH, script.as_posix()], env=env, check=True, cwd=tmp_path)
    out = log.read_text()
    assert "* problem" in out and "issue create" in out
    assert ("@owner" in out) == (mention == "yes")


@pytest.mark.skipif(BASH is None, reason="needs bash")
@pytest.mark.parametrize("url", ["", "https://hc-ping.example/abc"])
def test_loop_watchdog_ping_only_when_set(tmp_path, url):
    """hc_ping() of scripts/loop.sh: no secret = nothing happens; with it, one curl to that address."""
    src = open(os.path.join(ROOT, "scripts", "loop.sh"), encoding="utf-8").read()
    func = src[src.index("hc_ping() {"):src.index("\n}\n", src.index("hc_ping() {")) + 3]
    fake = tmp_path / "curl"
    fake.write_text('#!/usr/bin/env bash\necho "CURL $*" >> "$LOG"\n')
    fake.chmod(0o755)
    log = tmp_path / "log"
    script = tmp_path / "t.sh"
    script.write_text(func.replace("\r\n", "\n") + "\nhc_ping\n")
    env = dict(os.environ, PATH=f"{tmp_path.as_posix()}:{os.environ.get('PATH', '')}", LOG=log.as_posix(),
               HC_PING_URL=url)
    subprocess.run([BASH, script.as_posix()], env=env, check=True, cwd=tmp_path)
    if url:
        assert log.read_text().count("CURL") == 1 and url in log.read_text()
    else:
        assert not log.exists()


@pytest.mark.skipif(BASH is None, reason="needs bash")
@pytest.mark.parametrize("listed, action", [
    ("", "issue create"),                                         # no open alert issue: open one
    ("7\tAlpaca CRITICAL", "issue comment 7"),                    # the bot's own issue: comment on it
    ("8\tAlpaca CRITICAL (copy)\n9\tRe: Alpaca CRITICAL", "issue create"),  # look-alike titles never hold it back
])
def test_loop_alert_uses_only_the_bots_own_issue(tmp_path, listed, action):
    """alert() asks GitHub only for issues the bot opened, and takes only an exact title match."""
    src = open(os.path.join(ROOT, "scripts", "loop.sh"), encoding="utf-8").read()
    func = src[src.index("alert() {"):src.index("\n}\n", src.index("alert() {")) + 3]
    fake = tmp_path / "gh"
    fake.write_text('#!/usr/bin/env bash\necho "ARGS $*" >> "$LOG"\n'
                    'if [ "$2" = "list" ]; then printf "%b" "$LISTED"; [ -n "$LISTED" ] && echo; fi\nexit 0\n')
    fake.chmod(0o755)
    body = tmp_path / "b.md"
    body.write_text("* problem\n")
    log = tmp_path / "log"
    script = tmp_path / "t.sh"
    script.write_text(func.replace("\r\n", "\n") + f'\nalert "Alpaca CRITICAL" "{body.as_posix()}" yes no\n')
    env = dict(os.environ, PATH=f"{tmp_path.as_posix()}:{os.environ.get('PATH', '')}", LOG=log.as_posix(),
               GITHUB_REPOSITORY="o/r", GITHUB_REPOSITORY_OWNER="owner", LISTED=listed.replace("\t", "\\t"))
    subprocess.run([BASH, script.as_posix()], env=env, check=True, cwd=tmp_path)
    out = log.read_text()
    assert "--author app/github-actions" in out
    assert f"ARGS {action}" in out
    assert out.count("ARGS issue create") + out.count("ARGS issue comment") == 1
