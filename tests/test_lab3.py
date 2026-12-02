import os
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import strategies  # noqa: E402

UTC = timezone.utc


def hourly(prices, end):
    t0 = end - timedelta(hours=len(prices))
    return [{"t": t0 + timedelta(hours=i), "c": p} for i, p in enumerate(prices)]


def test_crash_signal():
    now = datetime(2026, 12, 2, 12, 5, tzinfo=UTC)
    assert strategies.crash_signal(hourly([100, 100, 99, 95, 93, 91], now), now)[0] < -0.08
    assert strategies.crash_signal(hourly([100, 100, 99, 97, 96, 95], now), now) is None
    old = now + timedelta(hours=3)                       # data 3 hours old: ignore
    assert strategies.crash_signal(hourly([100, 100, 99, 95, 93, 91], now), old) is None


class Cal:
    def __init__(self, days):
        self.days = days

    def calendar(self, start, end):
        return [{"date": d} for d in self.days if str(start) <= d <= str(end)]


class Ctx:
    def __init__(self, today, days):
        self.now_et = datetime(today.year, today.month, today.day, 15, 50, tzinfo=ZoneInfo("America/New_York"))
        self.api = Cal(days)
        self.state = {}


def test_pension():
    days = [f"2026-11-{d:02d}" for d in (20, 23, 24, 25, 27, 30)]
    spy = [(date(2026, 10, 30), 100.0), (date(2026, 11, 23), 99.0)]
    tlt_up = [(date(2026, 10, 30), 100.0), (date(2026, 11, 23), 103.0)]
    ctx = Ctx(date(2026, 11, 23), days)                  # 4 trading days left after the 23rd
    assert strategies.pension_check(ctx, spy, tlt_up) is True
    ctx.now_et = ctx.now_et.replace(day=30)              # last day: sell at the close
    assert strategies.pension_check(ctx, spy, tlt_up) is False
    ctx2 = Ctx(date(2026, 11, 23), days)
    assert strategies.pension_check(ctx2, spy, [(date(2026, 10, 30), 100.0), (date(2026, 11, 23), 100.0)]) is False
