"""Lists fills.csv rows that were recorded twice before A 1.1 (rows with no fill_id). Read only.

It compares fills.csv with Alpaca's own FILL activities: for each (order id, time, side, qty, price), a row that
appears more times in the file than at Alpaca is a duplicate. It only reads (GET account activities); it never
changes data/fills.csv and never places or cancels anything.

Run where the account 1 keys already are (never copy them to another machine):
    python scripts/find_duplicate_fills.py data/fills.csv duplicates.csv
Output: one row per extra copy, with its line number in fills.csv. Reports use it to exclude those rows.
"""

import csv
import sys
from collections import Counter

sys.path.insert(0, __file__.rsplit("scripts", 1)[0])

import fills_io  # noqa: E402
from alpaca_api import Alpaca  # noqa: E402


def key(order_id, time_utc, side, qty, price):
    return order_id, time_utc[:19].replace("T", " "), side, round(float(qty), 9), round(float(price), 6)


def duplicates(rows, activities):
    """rows: fills.csv as dicts. activities: Alpaca FILL activities. Returns (line number, row, file count,
    Alpaca count) for every copy beyond the number Alpaca has."""
    at_alpaca = Counter(key(a.get("order_id", ""), a["transaction_time"], a["side"], a["qty"], a["price"])
                        for a in activities)
    seen, out = Counter(), []
    in_file = Counter(key(r["order_id"], r["time_utc"], r["side"], r["qty"], r["price"])
                      for r in rows if not r.get("fill_id"))
    for line, r in enumerate(rows, start=2):                      # line 1 is the header
        if r.get("fill_id"):
            continue                                              # recorded after A 1.1: unique by id
        k = key(r["order_id"], r["time_utc"], r["side"], r["qty"], r["price"])
        seen[k] += 1
        if seen[k] > at_alpaca[k]:
            out.append((line, r, in_file[k], at_alpaca[k]))
    return out


def main(fills_path, out_path):
    rows = fills_io.load_fills_file(fills_path)
    activities = Alpaca().fills()                                  # GET /v2/account/activities/FILL, all pages
    dups = duplicates(rows, activities)
    with open(out_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["line", "time_utc", "strategy", "symbol", "side", "qty", "price", "order_id",
                    "copies_in_file", "fills_at_alpaca"])
        for line, r, n_file, n_alpaca in dups:
            w.writerow([line, r["time_utc"], r["strategy"], r["symbol"], r["side"], r["qty"], r["price"],
                        r["order_id"], n_file, n_alpaca])
    print(f"{len(rows)} rows in {fills_path}, {len(activities)} fills at Alpaca, {len(dups)} extra copies -> {out_path}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
