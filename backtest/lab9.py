"""
Lab 9: famous published strategies people use, on long free data (1994 on where possible), cut 2010.
Writes results/lab9.md.
"""
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import engine as E  # noqa: E402
import lab as L  # noqa: E402
from lab4 import long_daily, bootstrap  # noqa: E402

CUT = pd.Timestamp("2010-01-01")


def run_w(w, px):
    return L.close_to_close(w, px, L.ETF)


def month_end(idx):
    s = pd.Series(idx, index=idx)
    return s.groupby(idx.to_period("M")).transform("max") == s


def main():
    syms = ["SPY", "QQQ", "IWM", "EFA", "AGG", "IEF", "TLT", "GLD", "VNQ", "DBC", "BIL"]
    LH = {s: long_daily(s) for s in syms}
    spy = LH["SPY"]
    idx = spy.index[spy.index >= "1994-01-01"]
    px = pd.DataFrame({s: LH[s]["c"] for s in syms}).reindex(idx).ffill()
    c, o, h, l = (spy[k].reindex(idx) for k in "chlo"[:1] + "hlo") if False else (spy["c"].reindex(idx), spy["o"].reindex(idx), spy["h"].reindex(idx), spy["l"].reindex(idx))
    me = month_end(idx)
    res = {}

    # 1 Antonacci dual momentum (GEM): month end, if SPY 12m return > T-bills: hold the better of SPY and EFA, else AGG
    m12 = px.pct_change(252)
    pick = pd.Series(np.where(m12["SPY"] > m12["BIL"].fillna(0.0),
                              np.where(m12["SPY"] >= m12["EFA"], "SPY", "EFA"), "AGG"), index=idx).where(me).ffill()
    res["Dual momentum (Antonacci GEM)"] = run_w(pd.DataFrame({s: (pick == s).astype(float) for s in ("SPY", "EFA", "AGG")}), px[["SPY", "EFA", "AGG"]])

    # 2 Faber GTAA: 5 assets equal weight, each held only above its 10 month (210 day) average, checked month end
    assets = ["SPY", "EFA", "IEF", "VNQ", "DBC"]
    above = (px[assets] > px[assets].rolling(210).mean()) & px[assets].notna()
    w = (above.astype(float) / len(assets)).where(me).ffill().fillna(0)
    w["BIL"] = 1 - w.sum(axis=1)
    res["Faber GTAA (10 month average, 5 assets)"] = run_w(w, px[assets + ["BIL"]])

    # 3 Golden cross: SPY when its 50 day average is above its 200 day average
    gc = (c.rolling(50).mean() > c.rolling(200).mean()).astype(float)
    res["Golden cross (SPY 50/200)"] = run_w(pd.DataFrame({"S": gc}), pd.DataFrame({"S": c}))

    # 4 Connors Double 7s: SPY above 200d, close at a 7 day low -> buy; sell at a 7 day high
    pos, state = [], 0
    lo7, hi7, s200 = c.rolling(7).min(), c.rolling(7).max(), c.rolling(200).mean()
    for i in range(len(c)):
        if state == 0 and c.iloc[i] > s200.iloc[i] and c.iloc[i] <= lo7.iloc[i]:
            state = 1
        elif state == 1 and c.iloc[i] >= hi7.iloc[i]:
            state = 0
        pos.append(state)
    res["Connors Double 7s (SPY)"] = run_w(pd.DataFrame({"S": pd.Series(pos, index=idx, dtype=float)}), pd.DataFrame({"S": c}))

    # 5 IBS mean reversion: buy SPY at the close when it closed in the bottom 20% of the day's range, sell at the next close above 80%
    ibs = (c - l) / (h - l).replace(0, np.nan)
    pos, state = [], 0
    for v in ibs.fillna(0.5):
        if state == 0 and v < 0.2:
            state = 1
        elif state == 1 and v > 0.8:
            state = 0
        pos.append(state)
    res["IBS mean reversion (SPY)"] = run_w(pd.DataFrame({"S": pd.Series(pos, index=idx, dtype=float)}), pd.DataFrame({"S": c}))

    # 6 Turnaround Tuesday: SPY down on Monday -> buy Monday close, sell Tuesday close
    mon_down = (idx.dayofweek == 0) & (c.pct_change() < 0).values
    res["Turnaround Tuesday (SPY)"] = run_w(pd.DataFrame({"S": pd.Series(mon_down.astype(float), index=idx)}), pd.DataFrame({"S": c}))

    # 7 Sell in May: SPY November to April, T-bills May to October
    win = pd.Series(np.isin(idx.month, [11, 12, 1, 2, 3, 4]), index=idx).astype(float)
    res["Sell in May (SPY Nov to Apr)"] = run_w(pd.DataFrame({"SPY": win, "BIL": 1 - win}), px[["SPY", "BIL"]])

    # 8 Connors 3 day lows: SPY above 200d and 3 lower lows in a row -> buy, sell when it closes above its 5 day average
    pos, state = [], 0
    s5 = c.rolling(5).mean()
    for i in range(len(c)):
        if state == 0 and i >= 3 and c.iloc[i] > s200.iloc[i] and l.iloc[i] < l.iloc[i - 1] < l.iloc[i - 2] < l.iloc[i - 3]:
            state = 1
        elif state == 1 and c.iloc[i] > s5.iloc[i]:
            state = 0
        pos.append(state)
    res["Connors 3 lower lows (SPY)"] = run_w(pd.DataFrame({"S": pd.Series(pos, index=idx, dtype=float)}), pd.DataFrame({"S": c}))

    # 9 SPY put selling (from lab 8): sell a 1 month put 5% below each month, priced from the VIX (+10% skew)
    try:
        vix = long_daily("^VIX")["c"].reindex(idx).ffill() / 100
        first = pd.Series(idx, index=idx).groupby(idx.to_period("M")).transform("first") == pd.Series(idx, index=idx)
        rets = pd.Series(0.0, index=idx)
        S = c.values
        for i in np.where(first.values)[0]:
            if i + 21 >= len(idx) or np.isnan(vix.iloc[i]):
                continue
            K = S[i] * 0.95
            prem = E.bs(S[i], K, 30 / 365, vix.iloc[i] * 1.1, "put") * 0.97
            rets.iloc[i + 21] += (prem - max(K - S[i + 21], 0)) / K + 0.0                       # plus T-bill interest below
        rets = rets + px["BIL"].pct_change().fillna(0)          # the cash set aside earns T-bills
        res["SPY put selling (1 month, 5% below, modelled)"] = rets
        rv = c.pct_change().rolling(20).std() * math.sqrt(252)
        rets2 = pd.Series(0.0, index=idx)
        for i in np.where(first.values)[0]:
            if i + 21 >= len(idx) or np.isnan(vix.iloc[i]) or not (vix.iloc[i] > 1.3 * rv.iloc[i]):
                continue
            K = S[i] * 0.95
            prem = E.bs(S[i], K, 30 / 365, vix.iloc[i] * 1.1, "put") * 0.97
            rets2.iloc[i + 21] += (prem - max(K - S[i + 21], 0)) / K
        res["SPY put selling, only when VIX > real vol x1.3"] = rets2 + px["BIL"].pct_change().fillna(0)
    except Exception as e:
        print("vix", e)

    res["SPY buy and hold"] = c.pct_change().fillna(0)
    res["60/40 SPY/IEF (rebalanced monthly)"] = run_w(pd.DataFrame({"SPY": 0.6, "IEF": 0.4}, index=idx), px[["SPY", "IEF"]])

    md = ["# Lab 9: famous strategies people use (free daily data, cut 2010)", "",
          "| strategy | years | CAGR | worst drop | Sharpe | CAGR before 2010 | 2010 on | Sharpe before | Sharpe after | 2008 | 2022 | bad luck 5% |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, r in res.items():
        r = r.dropna()
        r = r[r.index >= r.index[0] + pd.Timedelta(days=400)]
        m, a, b = E.metrics(r), E.metrics(r[r.index < CUT]), E.metrics(r[r.index >= CUT])
        y = (1 + r).groupby(r.index.year).prod() - 1
        bs = bootstrap(r)
        md.append(f"| {name} | {r.index[0].year} to {r.index[-1].year} | {m['cagr']*100:.1f}% | {m['max_dd']*100:.1f}% | {m['sharpe']:.2f} | "
                  f"{a['cagr']*100:.1f}% | {b['cagr']*100:.1f}% | {a['sharpe']:.2f} | {b['sharpe']:.2f} | {y.get(2008, np.nan)*100:.1f}% | "
                  f"{y.get(2022, np.nan)*100:.1f}% | {bs['p5']*100:.1f}% |")
    open(os.path.join(L.OUT, "lab9.md"), "w").write("\n".join(md) + "\n")
    pd.DataFrame(res).to_csv(os.path.join(L.OUT, "daily_lab9.csv"), float_format="%.6g")


if __name__ == "__main__":
    main()
