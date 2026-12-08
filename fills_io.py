"""The one way to read data/fills.csv (A 1.x). The file is raw and is never rewritten: every reader comes here.

Labels are corrected when reading, not in the file: if the bot's own order log (data/orders.csv) says an order was
placed by another strategy, the fill is credited to that strategy (for example swing closes that carry no strategy
prefix and were first written as "daily"). The label as written stays available as "strategy_recorded".
"""

import csv
import os

import settings as S


def order_book(data):
    """Order id -> strategy, from <data>/orders.csv (the bot's log of every order it placed, closes included).
    Closing orders carry no strategy prefix in their order id, so this log is the only reliable owner for them."""
    path = os.path.join(data, "orders.csv")
    if not os.path.exists(path):
        return {}
    known = set(S.ALLOC) | {"sweep"}
    with open(path) as f:
        return {r["order_id"]: r["strategy"] for r in csv.DictReader(f)
                if r.get("order_id") and r.get("strategy") in known}


def load_fills(data, path=None):
    """Rows of <data>/fills.csv (or path) as dicts, with "strategy" corrected from the order log and the written
    label kept in "strategy_recorded". Never writes anything."""
    path = path or os.path.join(data, "fills.csv")
    if not os.path.exists(path):
        return []
    book = order_book(data)
    with open(path) as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["strategy_recorded"] = r.get("strategy", "")
        owner = book.get(r.get("order_id") or "")
        if owner:
            r["strategy"] = owner
    return rows


def load_fills_file(path):
    """Same as load_fills, for a fills.csv path (its orders.csv is read from the same folder)."""
    return load_fills(os.path.dirname(os.path.abspath(path)), path)
