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
    monkeypatch.setattr(switch, "read_lease_remote", lambda: "server-main=pending\nserver-day2=github-actions\n")
    monkeypatch.setattr(switch, "_cache", {"t": 0.0, "good_t": 0.0, "state": None, "paused": True, "why": None})


@pytest.fixture(autouse=True)
def server_risk_log_in_tmp(tmp_path, monkeypatch):
    """The server programs' risk log (A 2.1b) goes to the test's own folder, never into the repo."""
    monkeypatch.setattr(orders, "SERVER_LOG_DIR", str(tmp_path / "server_logs"))


@pytest.fixture
def crypto_share(monkeypatch):
    """Crypto's share before it was retired (DECISIONS #38), for the tests of its rules and of the paper test's shares."""
    monkeypatch.setitem(S.ALLOC, "crypto", 0.10)
