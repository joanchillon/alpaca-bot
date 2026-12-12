"""A 3.1: research workflows only ever see the data only account's keys, never the trading keys."""

import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOWED = {"ALPACA_DATA_KEY_ID", "ALPACA_DATA_SECRET_KEY"}


@pytest.mark.parametrize("workflow", ["lab.yml", "backtest.yml"])
def test_research_workflows_use_only_the_data_key(workflow):
    with open(os.path.join(ROOT, ".github", "workflows", workflow), encoding="utf-8") as f:
        text = f.read()
    used = set(re.findall(r"secrets\.([A-Za-z0-9_]+)", text))
    assert used, f"{workflow} reads no secrets: the check below would prove nothing"
    assert used <= ALLOWED, f"{workflow} reads {sorted(used - ALLOWED)}"
    assert "secrets[" not in text and "toJSON(secrets)" not in text      # no dynamic access to every secret
    assert "secrets: inherit" not in text                                 # a reusable workflow call would get them all
