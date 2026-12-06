"""Shared test setup. The server's pause switch reads GitHub through git (A 2.2); tests never touch the network:
they see "running" unless a test sets something else."""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, ROOT)

import switch  # noqa: E402


@pytest.fixture(autouse=True)
def pause_state_running(monkeypatch):
    monkeypatch.setattr(switch, "read_remote", lambda: "running\n")
    monkeypatch.setattr(switch, "_cache", {"t": 0.0, "good_t": 0.0, "state": None, "paused": True, "why": None})
