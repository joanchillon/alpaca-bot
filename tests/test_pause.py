"""A 2.2: the pause fails closed. Only an exact "running" in data/PAUSE_STATE, read recently, lets entries happen."""

import os
import subprocess
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

import bot  # noqa: E402
import switch  # noqa: E402

REAL_READ_REMOTE = switch.read_remote          # conftest replaces it in every test; this one needs the real git


# ---------------------------------------------------------------- the file the deploy needs

def test_repo_ships_pause_state_running():
    """Without this file every program would pause itself the moment A 2.2 is deployed."""
    with open(os.path.join(ROOT, "data", "PAUSE_STATE")) as f:
        assert f.read().strip() == "running"


def test_pause_workflow_writes_the_state_file_through_env():
    with open(os.path.join(ROOT, ".github", "workflows", "pause.yml")) as f:
        text = f.read()
    assert 'echo "paused" > data/PAUSE_STATE' in text and 'echo "running" > data/PAUSE_STATE' in text
    assert "${{ inputs.switch }}" not in text.split("run: |", 1)[1]        # input reaches the shell via env only


# ---------------------------------------------------------------- server rule

@pytest.mark.parametrize("state, paused", [
    ("running", False), ("running\n", False), ("  running  \n", False),
    ("paused", True), ("", True), ("Running", True), ("runningX", True), ("<html>404</html>", True), (None, True),
])
def test_only_exact_running_is_not_paused(state, paused):
    assert switch.decide(state, 60)[0] is paused


def test_never_read_or_stale_is_paused():
    assert switch.decide("running", None)[0] is True
    assert switch.decide("running", switch.STALE_AFTER - 1)[0] is False
    assert switch.decide("running", switch.STALE_AFTER + 1)[0] is True


def test_fetch_errors_keep_running_only_for_15_minutes(monkeypatch):
    answers = iter(["running\n", None, None, None, None])
    calls = []
    monkeypatch.setattr(switch, "read_remote", lambda: calls.append(1) or next(answers))
    t0 = 1_000_000.0
    assert switch.paused(t0) is False
    assert switch.paused(t0 + 60) is False and len(calls) == 1          # cached: one read per 5 minutes
    assert switch.paused(t0 + 300) is False                              # fetch failed, last good read 5 min old
    assert switch.paused(t0 + 600) is False
    assert switch.paused(t0 + 900) is False                              # exactly 15 min: still fine
    assert switch.paused(t0 + 1200) is True                              # 20 min without a good read
    assert len(calls) == 5


def test_first_read_failing_means_paused(monkeypatch):
    monkeypatch.setattr(switch, "read_remote", lambda: None)
    assert switch.paused(1_000_000.0) is True


def test_resume_is_seen_on_the_next_read(monkeypatch):
    answers = iter(["paused\n", "running\n"])
    monkeypatch.setattr(switch, "read_remote", lambda: next(answers))
    assert switch.paused(1_000_000.0) is True
    assert switch.paused(1_000_000.0 + 300) is False


def _git(cwd, *a):
    subprocess.run(["git", "-C", cwd, *a], check=True, capture_output=True, text=True)


def test_read_remote_with_real_git(monkeypatch):
    """The git commands themselves: file on main, file missing on main, remote unreachable."""
    with tempfile.TemporaryDirectory() as d:
        up, clone = os.path.join(d, "up"), os.path.join(d, "clone")
        os.makedirs(os.path.join(up, "data"))
        _git(up, "init", "-q", "-b", "main")
        _git(up, "config", "user.email", "t@t"), _git(up, "config", "user.name", "t")
        with open(os.path.join(up, "data", "PAUSE_STATE"), "w") as f:
            f.write("paused\n")
        _git(up, "add", "-A"), _git(up, "commit", "-q", "-m", "c1")
        _git(d, "clone", "-q", up, clone)
        monkeypatch.setattr(switch, "ROOT", clone)
        monkeypatch.setattr(switch, "read_remote", REAL_READ_REMOTE)
        assert switch.read_remote() == "paused\n"

        with open(os.path.join(up, "data", "PAUSE_STATE"), "w") as f:      # resumed upstream, clone not pulled
            f.write("running\n")
        _git(up, "commit", "-q", "-am", "c2")
        assert switch.read_remote() == "running\n"

        _git(up, "rm", "-q", "data/PAUSE_STATE"), _git(up, "commit", "-q", "-m", "c3")
        assert switch.read_remote() == ""                                   # missing on main: paused
        assert switch.decide(switch.read_remote(), 0)[0] is True

        _git(clone, "remote", "set-url", "origin", os.path.join(d, "nowhere"))
        assert switch.read_remote() is None                                 # unreachable: error, not "running"


# ---------------------------------------------------------------- GitHub bot loop rule

def _state_dir(content=None, flag=False):
    d = tempfile.mkdtemp()
    if content is not None:
        with open(os.path.join(d, "PAUSE_STATE"), "w") as f:
            f.write(content)
    if flag:
        open(os.path.join(d, "PAUSED.flag"), "w").close()
    return d


@pytest.mark.parametrize("content, flag, paused", [
    ("running\n", False, False), ("paused\n", False, True), ("", False, True), (None, False, True),
    ("running\n", True, True),                                       # the old flag still pauses during the move
])
def test_bot_reads_the_same_rule(content, flag, paused):
    assert bot.read_pause_state(_state_dir(content, flag)) is paused


# ---------------------------------------------------------------- review notes (Architect, PR 12)

def test_one_failed_fetch_at_entry_time_does_not_pause(monkeypatch):
    """server/main.py reads the pause on every loop, so the last good read is at most ~5 min old when an
    entry asks; one failed fetch right then must not cost the day (daytrader.place sets placed=True)."""
    reads = {"n": 0}

    def remote():
        reads["n"] += 1
        return None if reads["n"] == 5 else "running\n"          # the 5th read, at the entry, fails
    monkeypatch.setattr(switch, "read_remote", remote)
    t0 = 1_000_000.0
    for k in range(4):                                           # loop reads every 5 min
        assert switch.paused(t0 + 300 * k) is False
    assert switch.paused(t0 + 1200) is False and reads["n"] == 5
    assert switch.paused(t0 + 1500) is False


def test_server_loop_reads_the_pause_every_turn():
    import ast
    with open(os.path.join(ROOT, "server", "main.py")) as f:
        tree = ast.parse(f.read())
    main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    loop = next(n for n in ast.walk(main) if isinstance(n, ast.While))
    calls = [n for n in ast.walk(loop) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "paused" and getattr(n.func.value, "id", "") == "switch"]
    assert calls


def test_old_flag_on_main_pauses_the_server(monkeypatch):
    with tempfile.TemporaryDirectory() as d:
        up, clone = os.path.join(d, "up"), os.path.join(d, "clone")
        os.makedirs(os.path.join(up, "data"))
        _git(up, "init", "-q", "-b", "main")
        _git(up, "config", "user.email", "t@t"), _git(up, "config", "user.name", "t")
        with open(os.path.join(up, "data", "PAUSE_STATE"), "w") as f:
            f.write("running\n")
        open(os.path.join(up, "data", "PAUSED.flag"), "w").close()
        _git(up, "add", "-A"), _git(up, "commit", "-q", "-m", "c1")
        _git(d, "clone", "-q", up, clone)
        monkeypatch.setattr(switch, "ROOT", clone)
        monkeypatch.setattr(switch, "read_remote", REAL_READ_REMOTE)
        assert switch.decide(switch.read_remote(), 0)[0] is True


def test_paused_still_protects_and_closes_day_trades(monkeypatch):
    """With PAUSE_STATE=paused, a restarted day trader still puts back a missing stop loss and still flattens."""
    import test_daytrader as TD
    monkeypatch.setattr(switch, "read_remote", lambda: "paused\n")
    monkeypatch.setattr(switch, "_cache", {"t": 0.0, "good_t": 0.0, "state": None, "paused": True, "why": None})
    assert switch.paused() is True
    fake = TD.Fake(TD.datetime(2026, 12, 3, 12, 30, tzinfo=TD.ET))
    TD._plain_entry_filled(fake)
    t = TD._restarted(fake)
    sl = [o for o in fake.submitted if o["side"] == "sell"]
    assert len(sl) == 1 and sl[0]["symbol"] == "AAA" and sl[0]["type"] == "stop"
    TD.DT._time.sleep = lambda s: None
    fake.t = TD.datetime(2026, 12, 3, 15, 46, tzinfo=TD.ET).astimezone(TD.timezone.utc)
    t.step()
    out = [o for o in fake.submitted if o["side"] == "sell" and o["type"] == "market"]
    assert [(o["symbol"], o["qty"]) for o in out] == [("AAA", "50")]              # its own shares, never a whole close


# ---------------------------------------------------------------- A-D3 guards (external audit, 2026-12-08)

@pytest.mark.parametrize("error", [OSError("git missing"), subprocess.TimeoutExpired("git", 60)])
def test_a_git_that_cannot_run_reads_as_none_and_pauses(monkeypatch, error):
    def boom(*a, **k):
        raise error
    monkeypatch.setattr(switch.subprocess, "run", boom)
    assert REAL_READ_REMOTE() is None
    monkeypatch.setattr(switch, "read_remote", REAL_READ_REMOTE)
    assert switch.paused(2_000_000.0) is True


def test_every_server_program_that_sends_orders_checks_the_pause():
    """A new server program that sends orders must ask paused() before its entries (fail closed, A-D3).

    An alarm, not a guarantee: it only looks for the text "paused()", so it catches a program that forgot the
    call but not one that calls it after server_submit, and a comment would satisfy it. Review still checks the order.
    """
    server = os.path.join(ROOT, "server")
    senders = []
    for name in sorted(os.listdir(server)):
        if not name.endswith(".py"):
            continue
        with open(os.path.join(server, name), encoding="utf-8") as f:
            text = f.read()
        if "server_submit(" in text and name != "orders.py":
            senders.append(name)
            assert "paused()" in text, f"server/{name} sends orders but never checks paused()"
    assert {"daytrader.py", "extra.py", "ibs.py", "momentum.py", "overnight.py"} <= set(senders)
