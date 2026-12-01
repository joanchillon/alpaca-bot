"""
How expensive were real options compared with what the wheel backtest assumed?

For each wheel stock, on the first trading day of every month since Mar 2024, find the put that
expires 28 to 45 days later with a strike near 92% of the price, read its real closing price
from Alpaca, back out its implied volatility, and compare it with the 20 day realised volatility
the backtest uses. Writes results/iv_check.csv and a short summary to results/iv_check.md.
"""

import math
import os
import sys
from datetime import date, timedelta

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import engine as E  # noqa: E402
import universes as U  # noqa: E402
from data import Data  # noqa: E402
from alpaca_api import DATA  # noqa: E402

OUT = os.environ.get("BT_OUT", os.path.join(os.path.dirname(HERE), "results"))


def implied_vol(price, S, K, T, kind):
    lo, hi = 0.01, 5.0
    if price <= max(K - S, 0) + 1e-6:
        return np.nan
    for _ in range(80):
        mid = (lo + hi) / 2
        if E.bs(S, K, T, mid, kind) < price:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def main():
    D = Data()
    api = D.api
    daily = D.daily(U.WHEEL + ["SPY"])
    rows = []
    for sym in U.WHEEL:
        df = daily[sym]
        c = df["c"]
        rv = np.log(c).diff().rolling(20).std() * math.sqrt(252)
        firsts = c[c.index >= "2024-03-01"].groupby([c[c.index >= "2024-03-01"].index.year,
                                                     c[c.index >= "2024-03-01"].index.month]).head(1)
        for d, S in firsts.items():
            d0 = d.date()
            if d0 > date.today() - timedelta(days=50):
                continue
            try:
                cons = api._req("GET", f"{api.base}/v2/options/contracts", params={
                    "underlying_symbols": sym, "type": "put", "status": "inactive",
                    "expiration_date_gte": str(d0 + timedelta(days=28)), "expiration_date_lte": str(d0 + timedelta(days=45)),
                    "strike_price_gte": str(round(S * 0.85, 2)), "strike_price_lte": str(round(S * 0.98, 2)), "limit": 200,
                }).get("option_contracts") or []
            except Exception as e:
                print(sym, d0, "contracts:", e)
                continue
            if not cons:
                continue
            target = S * 0.92
            con = min(cons, key=lambda x: (abs(float(x["strike_price"]) - target), x["expiration_date"]))
            osym, K, exp = con["symbol"], float(con["strike_price"]), con["expiration_date"]
            try:
                page = api._req("GET", f"{DATA}/v1beta1/options/bars", params={
                    "symbols": osym, "timeframe": "1Day", "start": str(d0), "end": str(d0 + timedelta(days=4)), "limit": 10})
            except Exception as e:
                print(sym, d0, "bars:", e)
                continue
            bars = (page.get("bars") or {}).get(osym) or []
            if not bars:
                continue
            px = bars[0]["c"]
            T = (date.fromisoformat(exp) - d0).days / 365
            iv = implied_vol(px, S, K, T, "put")
            # the backtest's price for the same contract
            model_sig = max(0.15, rv.loc[d] * 1.1)
            rows.append({"date": d0, "symbol": sym, "S": S, "K": K, "exp": exp, "dte": (date.fromisoformat(exp) - d0).days,
                         "real_px": px, "iv": iv, "rv20": rv.loc[d], "iv_over_rv": iv / rv.loc[d] if rv.loc[d] else np.nan,
                         "model_px": E.bs(S, K, T, model_sig, "put")})
        print(sym, sum(1 for r in rows if r["symbol"] == sym), flush=True)
    t = pd.DataFrame(rows)
    os.makedirs(OUT, exist_ok=True)
    t.to_csv(os.path.join(OUT, "iv_check.csv"), index=False, float_format="%.5g")
    if len(t):
        t["px_ratio"] = t["real_px"] / t["model_px"]
        g = t.groupby("symbol").agg(n=("iv", "size"), iv_over_rv_median=("iv_over_rv", "median"),
                                    real_over_model_median=("px_ratio", "median"))
        with open(os.path.join(OUT, "iv_check.md"), "w") as f:
            f.write("# Real option prices vs the wheel backtest's model\n\n")
            f.write(f"All: median implied/realised vol {t['iv_over_rv'].median():.2f}, "
                    f"median real price / model price {t['px_ratio'].median():.2f} ({len(t)} contracts)\n\n")
            f.write(g.round(2).to_string() + "\n")


if __name__ == "__main__":
    main()
