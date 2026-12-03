import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "server"))

import ibs as I  # noqa: E402

ET = ZoneInfo("America/New_York")


class Api:
    def __init__(self, day, end_low, held=0):
        self.day, self.end_low, self.held, self.orders = day, end_low, held, []

    def clock(self):
        return {"is_open": True}

    def stock_bars(self, syms, tf, start, end):
        t0 = datetime(self.day.year, self.day.month, self.day.day, 9, 30, tzinfo=ET)
        bars = []
        for i in range(78):
            p = 100 + i if i < 40 else (140 - (i - 40) * 1.2 if self.end_low else 140 + (i - 40) * 0.1)
            bars.append({"t": t0 + timedelta(minutes=5 * i), "o": p, "h": p + 0.2, "l": p - 0.2, "c": p})
        return {s: bars for s in syms}

    def positions(self):
        return [{"symbol": "IVV", "qty": str(self.held)}] if self.held else []

    def open_orders(self, nested=True):
        return []

    def account(self):
        return {"equity": "100000", "cash": "50000", "buying_power": "50000"}

    def latest_prices(self, syms):
        return {s: 500.0 for s in syms}

    def submit_order(self, **o):
        self.orders.append(o)


def run(api):
    t = datetime(api.day.year, api.day.month, api.day.day, 15, 46, tzinfo=ET)
    I.IBS(api=api, clock=lambda: t).step()


def test_buys_near_the_low():
    api = Api(datetime(2026, 12, 4).date(), end_low=True)
    run(api)
    assert api.orders and api.orders[0]["side"] == "buy" and api.orders[0]["symbol"] == "IVV"
    assert api.orders[0]["time_in_force"] == "cls" and api.orders[0]["qty"] == "20"   # 10% of 100k at $500


def test_sells_near_the_high_and_holds_otherwise():
    api = Api(datetime(2026, 12, 4).date(), end_low=False, held=20)
    run(api)
    assert api.orders and api.orders[0]["side"] == "sell" and api.orders[0]["qty"] == "20"
    api = Api(datetime(2026, 12, 4).date(), end_low=False, held=0)
    run(api)
    assert api.orders == []                     # near the high and not holding: nothing
