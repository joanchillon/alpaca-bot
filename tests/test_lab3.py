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


def test_reprice_options():
    from datetime import datetime, timezone
    import bot
    import strategies as st

    class Api:
        def __init__(self):
            self.cancelled, self.sent = [], []

        def cancel_order(self, i):
            self.cancelled.append(i)

        def submit_order(self, **o):
            self.sent.append(o)
            return {"id": "new", "status": "new"}

    class C(bot.Ctx):
        def __init__(self):
            self.api = Api()
            self.now = datetime(2026, 12, 3, 17, 0, tzinfo=timezone.utc)
            self.now_et = self.now.astimezone(bot.ET)
            self.state, self.log, self.new_orders, self.orders = {}, [], [], []
            from collections import defaultdict
            self.spent = defaultdict(float)
            self.cash = 50000.0

    ctx = C()
    old = {"id": "a", "symbol": "SOFI270108P00012500", "side": "sell", "type": "limit", "qty": "1", "filled_qty": "0",
           "limit_price": "0.35", "created_at": "2026-12-03T16:00:00Z"}
    young = dict(old, id="b", symbol="BAC270108P00040000", created_at="2026-12-03T16:50:00Z")
    ctx.orders = [old, young]
    st.reprice_options(ctx)
    assert ctx.api.cancelled == ["a"]
    assert ctx.api.sent[0]["limit_price"] == "0.32" and ctx.api.sent[0]["symbol"] == "SOFI270108P00012500"
    assert ctx.spent["options"] == 1250
