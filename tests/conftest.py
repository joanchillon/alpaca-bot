"""Shared test setup. The server's pause switch reads GitHub through git (A 2.2); tests never touch the network:
they see "running" unless a test sets something else."""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, ROOT)

import orders  # noqa: E402
import settings as S  # noqa: E402
import switch  # noqa: E402


@pytest.fixture(autouse=True)
def pause_state_running(monkeypatch):
    monkeypatch.setattr(switch, "read_remote", lambda: "running\n")
    monkeypatch.setattr(switch, "_cache", {"t": 0.0, "good_t": 0.0, "state": None, "paused": True, "why": None})


@pytest.fixture(autouse=True)
def server_risk_log_in_tmp(tmp_path, monkeypatch):
    """The server programs' risk log (A 2.1b) goes to the test's own folder, never into the repo."""
    monkeypatch.setattr(orders, "SERVER_LOG_DIR", str(tmp_path / "server_logs"))


# The money shares of the paper test (tag paper-test-v1, Dec 3-16). Strategy tests check each strategy's rules, so
# they run with these shares whatever settings.py says after the Dec 16 review; tests marked "live_settings" check
# settings.py itself.
PAPER_V1_ALLOC = {"day": 0.10, "momo": 0.15, "daily": 0.14, "swing": 0.19, "crypto": 0.10, "options": 0.10,
                  "calm": 0.12, "ibs": 0.10, "overnight": 0.0}


def pytest_configure(config):
    config.addinivalue_line("markers", "live_settings: runs with settings.py as it is, not the paper test shares")


@pytest.fixture(autouse=True)
def paper_test_shares(request, monkeypatch):
    if request.node.get_closest_marker("live_settings") or os.environ.get("BOT_PROFILE") == "day2":
        return
    monkeypatch.setattr(S, "ALLOC", dict(PAPER_V1_ALLOC))
    monkeypatch.setattr(S, "PENSION_ON", True)
