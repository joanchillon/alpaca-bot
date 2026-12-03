"""Lab 9b: robustness of IBS mean reversion and SPY put selling. Writes results/lab9b.md."""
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
import lab as L  # noqa: E402
from lab4 import long_daily  # noqa: E402


def ibs_positions(ibs, lo, hi, trend=None):
    pos, state = [], 0
    for i, v in enumerate(ibs.fillna(0.5).values):
        if state == 0 and v < lo and (trend is None or trend.iloc[i]):
            state = 1
        elif state == 1 and v > hi:
            state = 0
        pos.append(state)
    return pd.Series(pos, index=ibs.index, dtype=float)


def st(r):
    m, a, b = E.metrics(r), E.metrics(r[r.index < "2010-01-01"]), E.metrics(r[r.index >= "2010-01-01"])
    return m, a, b


def main():
    md = ["# Lab 9b: robustness", "", "## IBS mean reversion (buy at the close below `lo` of the day's range, sell at a close above `hi`)", "",
          "| fund | lo | hi | filter | CAGR | worst drop | Sharpe | before 2010 | 2010 on | invested |", "|---|---|---|---|---|---|---|---|---|---|"]
    LH = {s: long_daily(s) for s in ("SPY", "QQQ", "IWM", "DIA")}
    for sym, df in LH.items():
        df = df[df.index >= "1994-01-01"]
        c = df["c"]
        ibs = (c - df["l"]) / (df["h"] - df["l"]).replace(0, np.nan)
        up = c > c.rolling(200).mean()
        for lo, hi, flt in ((0.2, 0.8, None), (0.15, 0.8, None), (0.25, 0.75, None), (0.2, 0.7, None), (0.2, 0.9, None), (0.2, 0.8, "SPY-style 200d")):
            pos = ibs_positions(ibs, lo, hi, up if flt else None)
            r = L.close_to_close(pd.DataFrame({"S": pos}), pd.DataFrame({"S": c}), L.ETF)
            r = r[r.index >= "1995-01-01"]
            m, a, b = st(r)
            md.append(f"| {sym} | {lo} | {hi} | {flt or ''} | {m['cagr']*100:.1f}% | {m['max_dd']*100:.1f}% | {m['sharpe']:.2f} | "
                      f"{a['cagr']*100:.1f}% | {b['cagr']*100:.1f}% | {pos.mean()*100:.0f}% |")
    md.append("")

    # live version: decide at 15:45 from 5 minute bars (2019 on), fill at the close
    from data import Data
    D = Data()
    i5 = D.intraday(["SPY", "QQQ"])
    dd = D.daily(["SPY", "QQQ"])
    md += ["## IBS with the 15:45 signal (what the bot can actually see), 2019 on", "",
           "| fund | version | CAGR | worst drop | Sharpe | trades |", "|---|---|---|---|---|---|"]
    for sym in ("SPY", "QQQ"):
        x = i5[sym]
        t = x.index.hour * 60 + x.index.minute
        y = x[t < 945]
        g = y.groupby(y.index.normalize())
        ibs_live = ((g["c"].last() - g["l"].min()) / (g["h"].max() - g["l"].min()).replace(0, np.nan))
        daily = dd[sym]
        daily = daily[daily.index >= "2019-01-01"]
        c = daily["c"]
        ibs_close = (c - daily["l"]) / (daily["h"] - daily["l"]).replace(0, np.nan)
        for name, ibs in (("signal at the close", ibs_close), ("signal at 15:45", ibs_live.reindex(c.index))):
            pos = ibs_positions(ibs, 0.2, 0.8)
            r = L.close_to_close(pd.DataFrame({"S": pos}), pd.DataFrame({"S": c}), L.ETF)
            m = E.metrics(r)
            md.append(f"| {sym} | {name} | {m['cagr']*100:.1f}% | {m['max_dd']*100:.1f}% | {m['sharpe']:.2f} | {int(pos.diff().clip(lower=0).sum())} |")
    md.append("")

    # SPY puts: real prices from Alpaca (2024 on) vs the VIX model
    api = D.api
    from alpaca_api import DATA
    spy = dd["SPY"]["c"]
    vix = long_daily("^VIX")["c"] / 100
    rows = []
    firsts = spy[spy.index >= "2024-03-01"].groupby([spy[spy.index >= "2024-03-01"].index.year, spy[spy.index >= "2024-03-01"].index.month]).head(1)
    for d, S in firsts.items():
        d0 = d.date()
        if d0 > date.today() - timedelta(days=40):
            continue
        try:
            cons = api._req("GET", f"{api.base}/v2/options/contracts", params={
                "underlying_symbols": "SPY", "type": "put", "status": "inactive",
                "expiration_date_gte": str(d0 + timedelta(days=26)), "expiration_date_lte": str(d0 + timedelta(days=35)),
                "strike_price_gte": str(round(S * 0.93)), "strike_price_lte": str(round(S * 0.97)), "limit": 500}).get("option_contracts") or []
        except Exception as e:
            print(d0, e)
            continue
        if not cons:
            continue
        con = min(cons, key=lambda k: (abs(float(k["strike_price"]) - S * 0.95), k["expiration_date"]))
        osym, K, exp = con["symbol"], float(con["strike_price"]), date.fromisoformat(con["expiration_date"])
        page = api._req("GET", f"{DATA}/v1beta1/options/bars", params={"symbols": osym, "timeframe": "1Day",
                                                                      "start": str(d0), "end": str(d0 + timedelta(days=3)), "limit": 5})
        bars = (page.get("bars") or {}).get(osym) or []
        if not bars:
            continue
        real = bars[0]["c"]
        v = vix[vix.index <= d].iloc[-1]
        model = E.bs(S, K, (exp - d0).days / 365, v * 1.1, "put")
        S_exp = spy[spy.index <= pd.Timestamp(exp)].iloc[-1]
        rows.append({"date": d0, "K": K, "S": S, "real": real, "model": model, "payoff": max(K - S_exp, 0)})
    t = pd.DataFrame(rows)
    if len(t):
        t["real_ret"] = (t.real * 0.97 - t.payoff) / t.K
        t["model_ret"] = (t.model * 0.97 - t.payoff) / t.K
        md += ["## SPY 1 month puts about 5% below: real prices vs the VIX model (2024 on)", "",
               f"{len(t)} months. Real price / model price: median {(t.real / t.model).median():.2f}. "
               f"Average return per month on the cash set aside: real {t.real_ret.mean()*100:.2f}% vs model {t.model_ret.mean()*100:.2f}%; "
               f"months lost: {(t.real_ret < 0).sum()}, worst month real {t.real_ret.min()*100:.1f}%.", "",
               t.round(3).to_markdown(index=False)]
        t.to_csv(os.path.join(L.OUT, "lab9b_spy_puts.csv"), index=False)
    open(os.path.join(L.OUT, "lab9b.md"), "w").write("\n".join(md) + "\n")


if __name__ == "__main__":
    main()
