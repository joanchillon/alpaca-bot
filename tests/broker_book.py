"""Test helper: the order history a fake broker shows the server programs (server/own.py reads it to count each
program's own shares). The fakes set positions directly, as if the program had bought them; this shows one filled
buy per position for each named program, plus every sell the program sent, filled."""


class Book(list):
    """A list of the orders sent (tests read it as before) that can also be called like Alpaca.orders()."""

    def __init__(self, positions, prefixes):
        super().__init__()
        self.positions, self.prefixes = positions, prefixes

    def __call__(self, status="all", after=None, nested=True, limit=500):
        out = []
        for p in self.positions():
            for pre in self.prefixes:
                out.append({"id": f"seed-{pre}-{p['symbol']}", "symbol": p["symbol"], "side": "buy", "qty": p["qty"],
                            "filled_qty": p["qty"], "status": "filled", "client_order_id": f"{pre}-{p['symbol']}-seed"})
        for i, o in enumerate(self):
            if o.get("side") == "sell":
                out.append(dict(o, id=f"sent-{i}", filled_qty=o["qty"], status="filled"))
        return out
