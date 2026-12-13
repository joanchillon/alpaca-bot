"""No code fetches from sources whose terms forbid it or are not cleared yet (DECISIONS #37, condition audit Dec 13)."""
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORBIDDEN = ("finance.yahoo", "stooq.com")


def test_no_code_names_a_forbidden_source():
    files = subprocess.run(["git", "ls-files", "*.py", "*.yml", "*.sh"], cwd=ROOT, capture_output=True, text=True,
                           check=True).stdout.split()
    hits = []
    for f in files:
        if f == "tests/test_no_forbidden_sources.py":
            continue
        text = open(os.path.join(ROOT, f), encoding="utf-8", errors="ignore").read()
        hits += [f"{f}: {s}" for s in FORBIDDEN if s in text]
    assert hits == []


def test_long_daily_refuses():
    sys.path.insert(0, os.path.join(ROOT, "backtest"))
    import lab4
    with pytest.raises(RuntimeError, match="#37"):
        lab4.long_daily("SPY")
