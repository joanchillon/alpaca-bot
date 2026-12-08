"""Alpaca timestamps with any number of decimals parse the same on every Python (the server's is older than 3.11)."""
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from alpaca_api import iso_compatible, parse_time  # noqa: E402

# what Python < 3.11's fromisoformat accepts: no fraction, or exactly 3 or 6 digits, and an explicit offset
OLD_PYTHON = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{3}|\.\d{6})?[+-]\d{2}:\d{2}$")


def test_any_fraction_becomes_six_digits():
    for raw, want in [("2026-12-08T14:30:31.53974Z", "2026-12-08T14:30:31.539740+00:00"),
                      ("2026-12-08T14:30:31.052990956Z", "2026-12-08T14:30:31.052990+00:00"),
                      ("2026-12-08T14:30:31.5Z", "2026-12-08T14:30:31.500000+00:00"),
                      ("2026-12-08T14:30:31.123456Z", "2026-12-08T14:30:31.123456+00:00"),
                      ("2026-12-08T14:30:31Z", "2026-12-08T14:30:31+00:00"),
                      ("2026-12-08T09:30:31.1234-05:00", "2026-12-08T09:30:31.123400-05:00")]:
        got = iso_compatible(raw)
        assert got == want, (raw, got)
        assert OLD_PYTHON.match(got), got


def test_parse_time_value():
    assert parse_time("2026-12-08T14:30:31.052990956Z") == datetime(2026, 12, 8, 14, 30, 31, 52990, tzinfo=timezone.utc)
    assert parse_time("2026-12-08T14:30:31Z") == datetime(2026, 12, 8, 14, 30, 31, tzinfo=timezone.utc)


def test_server_code_parses_order_times_only_through_parse_time():
    """The order-time parsing in the server programs goes through parse_time, never a bare fromisoformat."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in ("daytrader.py", "own.py"):
        src = open(os.path.join(root, "server", name), encoding="utf-8").read()
        for line in src.splitlines():
            if "fromisoformat" in line:
                assert "clock[" in line, f"{name}: {line.strip()}"
