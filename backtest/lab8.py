"""
Lab 8: market patterns for placing bets and selling options, from the VIX (fear index), 1990 on.

A. Selling a 1 month SPY put about 5% below the price, priced from the VIX (Black Scholes), held to expiry.
   Which conditions make it pay more and blow up less? (variance risk premium)
B. What SPY did over the next 5 and 20 days after VIX patterns (spikes, panic levels, inverted term structure).
In sample before 2015, out of sample 2015 on. Writes results/lab8.md.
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
from lab4 import long_daily  # noqa: E402

CUT = pd.Timestamp("2015-01-01")


def bucket_table(df, col, val, groups, title):
    md = [f"### {title}", "", "| condition | days before 2015 | avg before | win before | worst before | days 2015 on | avg after | win after | worst after |",
          "|---|---|---|---|---|---|---|---|---|"]
    for name, mask in groups:
        a, b = df[mask & (df.index < CUT)][val].dropna(), df[mask & (df.index >= CUT)][val].dropna()
        f = lambda x: (f"{len(x)} | {x.mean()*100:.2f}% | {(x > 0).mean()*100:.0f}% | {x.min()*100:.1f}%" if len(x) else "0 | | |")
        md.append(f"| {name} | {f(a)} | {f(b)} |")
    return md + [""]


def main():
    spy = long_daily("SPY")
    vix = long_daily("^VIX")["c"]
    try:
        vix3m = long_daily("^VIX3M")["c"]
    except Exception:
        vix3m = pd.Series(dtype=float)
    c = spy["c"]
    idx = c.index[c.index >= "1993-06-01"]
    d = pd.DataFrame(index=idx)
    d["S"] = c
    d["vix"] = vix.reindex(idx).ffill() / 100
    d["vix3m"] = vix3m.reindex(idx).ffill() / 100 if len(vix3m) else np.nan
    r1 = c.pct_change()
    d["rv20"] = (r1.rolling(20).std() * math.sqrt(252)).reindex(idx)
    d["up200"] = (c > c.rolling(200).mean()).reindex(idx)
    d["vix_pct"] = d["vix"].rolling(252).rank(pct=True)
    d["vix_jump"] = d["vix"] / d["vix"].shift(1) - 1
    d["vix_vs10"] = d["vix"] / d["vix"].rolling(10).mean()

    # A. short put, 21 trading days, strike 5% below, priced at VIX (+10% for put skew), minus 3% of premium for costs
    S = d["S"].values
    out = np.full(len(d), np.nan)
    for i in range(len(d) - 21):
        sig = d["vix"].iloc[i] * 1.1
        if not sig or np.isnan(sig):
            continue
        K = S[i] * 0.95
        prem = E.bs(S[i], K, 30 / 365, sig, "put") * 0.97
        pay = max(K - S[i + 21], 0)
        out[i] = (prem - pay) / K                      # return on the cash set aside
    d["put"] = out
    d["fwd5"] = c.shift(-5).reindex(idx) / d["S"] - 1
    d["fwd20"] = c.shift(-20).reindex(idx) / d["S"] - 1
    ratio = d["vix"] / d["rv20"]
    term = d["vix"] / d["vix3m"]

    md = ["# Lab 8: VIX patterns for bets and option selling (1993 on, cut 2015)", "",
          "Option prices are modelled from the VIX (+10% for put skew), so treat levels as rough; the comparisons between "
          "conditions are the point. Each row averages one trade per day (overlapping).", ""]
    all_ = pd.Series(True, index=d.index)
    md += ["## A. Selling a 1 month SPY put 5% below the price"]
    md += bucket_table(d, "put", "put", [
        ("every day", all_),
        ("VIX well above recent real volatility (ratio > 1.3)", ratio > 1.3),
        ("VIX near real volatility (ratio < 1.0)", ratio < 1.0),
        ("VIX in its top 20% of the year", d["vix_pct"] > 0.8),
        ("VIX in its bottom 20% of the year", d["vix_pct"] < 0.2),
        ("SPY above 200d avg", d["up200"]),
        ("SPY below 200d avg", ~d["up200"]),
        ("VIX term structure normal (VIX < VIX3M)", term < 1.0),
        ("VIX term structure inverted (VIX > VIX3M)", term > 1.0),
        ("ratio > 1.3 and SPY above 200d and term normal", (ratio > 1.3) & d["up200"] & (term < 1.0)),
        ("VIX just jumped 20%+ today", d["vix_jump"] > 0.2),
        ("VIX 20%+ above its 10 day average", d["vix_vs10"] > 1.2),
    ], "Return per trade on the cash set aside (21 trading days)")

    md += ["## B. What SPY did next"]
    groups = [("every day", all_), ("VIX jumped 20%+ today", d["vix_jump"] > 0.2), ("VIX above 30", d["vix"] > 0.30),
              ("VIX above 40", d["vix"] > 0.40), ("VIX in its top 10% of the year", d["vix_pct"] > 0.9),
              ("term structure inverted (VIX > VIX3M)", term > 1.0), ("VIX 20%+ above its 10 day avg", d["vix_vs10"] > 1.2),
              ("VIX in its bottom 10% of the year", d["vix_pct"] < 0.1), ("VIX below 13", d["vix"] < 0.13)]
    md += bucket_table(d, "fwd5", "fwd5", groups, "SPY return over the next 5 trading days")
    md += bucket_table(d, "fwd20", "fwd20", groups, "SPY return over the next 20 trading days")

    # C. simple strategies from the strongest candidates (non overlapping, real money)
    md += ["## C. As strategies (one position at a time, ETF costs)", "",
           "| strategy | CAGR | worst drop | Sharpe | before 2015 | 2015 on | time invested |", "|---|---|---|---|---|---|---|"]

    def hold_after(sig, n):
        e = sig.astype(float).diff().clip(lower=0).fillna(0)
        w = sum(e.shift(i).fillna(0) for i in range(n)).clip(upper=1)
        return L.close_to_close(pd.DataFrame({"S": w}), pd.DataFrame({"S": d["S"]}), L.ETF), w.mean()

    def st(r):
        m = E.metrics(r)
        a, b = E.metrics(r[r.index < CUT]), E.metrics(r[r.index >= CUT])
        return m, a, b
    for name, sig, n in (("buy SPY 20 days after VIX jumps 20%+", d["vix_jump"] > 0.2, 20),
                         ("buy SPY 20 days when term structure inverts", term > 1.0, 20),
                         ("buy SPY 20 days when VIX tops 30", d["vix"] > 0.30, 20),
                         ("buy SPY 5 days after VIX jumps 20%+", d["vix_jump"] > 0.2, 5)):
        r, inv = hold_after(sig.fillna(False), n)
        r = r[r.index >= "1994-01-01"]
        m, a, b = st(r)
        md.append(f"| {name} | {m['cagr']*100:.1f}% | {m['max_dd']*100:.1f}% | {m['sharpe']:.2f} | {a['cagr']*100:.1f}% | {b['cagr']*100:.1f}% | {inv*100:.0f}% |")
    # put selling as a monthly strategy: sell on the first trading day each month, only when conditions hold
    first = pd.Series(d.index, index=d.index).groupby(d.index.to_period("M")).transform("first") == pd.Series(d.index, index=d.index)
    for name, cond in (("sell a put every month", all_), ("only when VIX > real vol x1.3", ratio > 1.3),
                       ("only when SPY above 200d", d["up200"]), ("only when both", (ratio > 1.3) & d["up200"])):
        m_ret = d["put"].where(first & cond.fillna(False)).dropna()
        m_ret = m_ret.reindex(d.index[first]).fillna(0.0)            # months skipped earn 0 (cash)
        eq = (1 + m_ret).cumprod()
        yrs = (eq.index[-1] - eq.index[0]).days / 365.25
        cagr = eq.iloc[-1] ** (1 / yrs) - 1
        dd = (eq / eq.cummax() - 1).min()
        a = m_ret[m_ret.index < CUT]
        b = m_ret[m_ret.index >= CUT]
        md.append(f"| put selling: {name} | {cagr*100:.1f}% | {dd*100:.1f}% | {m_ret.mean()/m_ret.std()*math.sqrt(12):.2f} | "
                  f"{((1+a).prod()**(12/len(a))-1)*100:.1f}% | {((1+b).prod()**(12/len(b))-1)*100:.1f}% | {(m_ret != 0).mean()*100:.0f}% of months |")
    open(os.path.join(L.OUT, "lab8.md"), "w").write("\n".join(md) + "\n")


if __name__ == "__main__":
    main()
