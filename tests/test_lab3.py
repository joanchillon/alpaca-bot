import os
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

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


def test_sweep_parks_and_returns_cash():
    from collections import defaultdict
    import bot
    import settings as S
    import strategies as st

    class Api:
        def __init__(self):
            self.sent = []

        def latest_prices(self, syms):
            return {s: 100.0 for s in syms}

        def submit_order(self, **o):
            self.sent.append(o)
            return {"id": "x", "status": "new"}

    class C(bot.Ctx):
        def __init__(self, cash, held):
            self.api = Api()
            self.now = datetime(2026, 12, 3, 20, 54, tzinfo=timezone.utc)      # 15:54 New York
            self.now_et = self.now.astimezone(bot.ET)
            self.state, self.log, self.new_orders, self.orders = {"crisis": {"month": "2026-12"}}, [], [], []
            self.spent = defaultdict(float)
            self.equity, self.real_cash, self.market_open, self.paused = 100000.0, cash, True, False
            self.positions = {"SGOV": {"qty": str(held), "market_value": str(held * 100), "current_price": "100"}} if held else {}
            self.sweep_value = held * 100.0
            self.cash = cash + self.sweep_value

    keep = 100000 * (sum(S.ALLOC[k] for k in S.SWEEP_KEEP_FOR) + S.SWEEP_BUFFER)
    c = C(keep + 20000, 0)                       # 20k idle: park it
    st.sweep(c)
    assert c.api.sent[0]["symbol"] == "SGOV" and c.api.sent[0]["side"] == "buy" and c.api.sent[0]["qty"] in ("199", "200")
    c = C(keep - 10000, 300)                     # 10k short: sell 100 shares
    st.sweep(c)
    assert c.api.sent[0]["side"] == "sell" and c.api.sent[0]["qty"] == "100"
    c = C(keep + 1000, 300)                      # small gap: leave it alone
    st.sweep(c)
    assert c.api.sent == []


@pytest.mark.usefixtures("crypto_share")
def test_crisis_sleeve_monthly_split():
    from collections import defaultdict
    import bot
    import settings as S
    import strategies as st

    class Api:
        def __init__(self):
            self.sent = []

        def latest_prices(self, syms):
            return {s: 100.0 for s in syms}

        def history_bars(self, syms, tf, start, now):
            g = {"TLT": 1.0005, "GLD": 1.0005, "BIL": 1.0001}
            return {s: [{"c": 100 * g.get(s, 0.999) ** i} for i in range(200)] for s in syms}

        def submit_order(self, **o):
            self.sent.append(o)
            return dict(o, id="x", status="new")

    class C(bot.Ctx):
        def __init__(self):
            self.api = Api()
            self.now = datetime(2026, 12, 3, 20, 54, tzinfo=timezone.utc)
            self.now_et = self.now.astimezone(bot.ET)
            self.state, self.log, self.new_orders, self.orders = {}, [], [], []
            self.spent = defaultdict(float)
            keep = 100000 * (sum(S.ALLOC[k] for k in S.SWEEP_KEEP_FOR) + S.SWEEP_BUFFER)
            self.equity, self.real_cash, self.market_open, self.paused = 100000.0, keep + 30000, True, False
            self.positions, self.sweep_value = {}, 0.0
            self.cash = self.real_cash

    c = C()
    st.sweep(c)
    buys = {o["symbol"]: int(o["qty"]) for o in c.api.sent if o["side"] == "buy"}
    # TLT and GLD beat T-bills (BIL rises 0.05%/day too, so they must rise faster): only if strictly above
    assert set(buys) == {"TLT", "GLD", "SGOV"}
    assert buys["TLT"] == buys["GLD"] == 49          # 1/6 of the ~29.9k idle money each, at $100
    assert c.state["crisis"]["month"] == "2026-12"


def test_day_traded_symbols_are_left_alone():
    from collections import defaultdict
    import bot

    class Api:
        def orders(self, status="all", after=None, nested=True):
            return [{"symbol": "PANW", "client_order_id": "day-in-PANW-1"}, {"symbol": "AAPL", "client_order_id": "swing-AAPL-1"}]

    class C(bot.Ctx):
        def __init__(self):
            self.api = Api()
            self.now = datetime(2026, 12, 3, 20, 26, tzinfo=timezone.utc)
            self.now_et = self.now.astimezone(bot.ET)
            self._day_today = None

    assert C().day_today == {"PANW"}
