"""
Lab 12b: two questions answered from the daily return files earlier labs saved (no market data needed).
A. Does volatility management (Moreira and Muir 2017) improve SPY? Judged against holding SPY with the same
   average exposure (the fair test, Cederburg et al. 2020), 1995 on, split 2010.
B. Does combining the bot's sleeves beat SPY at the same risk, and which sleeves earn their place?
Run: python backtest/lab12b.py > results/lab12b.txt
"""
import math
import os

import numpy as np
import pandas as pd

R = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "results") + "/"
ld = lambda f, c: pd.read_csv(R + f, index_col=0, parse_dates=True)[c]


def st(r):
    eq = (1 + r).cumprod()
    y = len(r) / 252
    return eq.iloc[-1] ** (1 / y) - 1, (eq / eq.cummax() - 1).min(), r.mean() / r.std() * math.sqrt(252)


fmt = lambda t: f"{t[0]*100:.1f}% / {t[1]*100:.1f}% / {t[2]:.2f}"


def part_a():
    spy = ld("daily_lab9.csv", "SPY buy and hold")
    spy = spy[spy.index >= "1994-01-03"]
    cash = ld("daily_lab5.csv", "T-bills only (BIL)").reindex(spy.index).fillna(0)   # 0 before mid 2007
    cost = 0.0002

    def run(w):
        wl = w.reindex(spy.index).fillna(0).shift(1).fillna(0)     # decided at yesterday's close
        return wl * spy + (1 - wl) * cash - wl.diff().abs().fillna(0) * cost, wl

    def band(w, b=0.1):
        out, cur = [], 0.0
        for x in w.fillna(0).values:
            if abs(x - cur) > b:
                cur = x
            out.append(cur)
        return pd.Series(out, index=w.index)

    rv20 = spy.rolling(20).std() * math.sqrt(252)
    rv60 = spy.rolling(60).std() * math.sqrt(252)
    tgt = rv20.expanding(252).median()                        # target: median volatility seen so far
    px = spy.add(1).cumprod()
    trend = (px > px.rolling(200).mean()).astype(float)
    S = {"SPY buy and hold": (spy, pd.Series(1.0, index=spy.index)),
         "vol managed 20d": run(band((tgt / rv20).clip(upper=1))),
         "vol managed 60d": run(band((tgt / rv60).clip(upper=1))),
         "200d trend": run(trend),
         "trend x vol managed 20d": run(band(trend * (tgt / rv20).clip(upper=1))),
         "vol managed 20d, a day later": run(band((tgt / rv20).clip(upper=1)).shift(1))}
    print("A. CAGR / worst drop / Sharpe, then SPY+cash held at the same average exposure")
    for k, (r, w) in S.items():
        for name, (a, b) in {"1995-2026": ("1995", "2027"), "1995-2009": ("1995", "2010"), "2010-2026": ("2010", "2027")}.items():
            rr, ww = r[(r.index >= a) & (r.index < b)], w[(w.index >= a) & (w.index < b)]
            e = ww.mean()
            static = e * spy[rr.index] + (1 - e) * cash[rr.index]
            print(f"  {k:30s} {name}  {fmt(st(rr))}   exposure {e:.2f}   same exposure static: {fmt(st(static))}")


def part_b():
    S = {"dips": ld("daily_lab4.csv", "Daily dips | 100 most traded S&P members at the time"),
         "swing": ld("daily_lab4.csv", "Swing live rules | 100 most traded"),
         "ibs": ld("daily_lab9.csv", "IBS mean reversion (SPY)"),
         "calm": ld("daily_lab.csv", "08 calm after the storm"),
         "overnight_weak": ld("daily_lab2.csv", "QQQ weak close < 25%"),
         "momo": ld("daily_intraday.csv", "noise_qqq_longshort"),
         "wheel": ld("daily_wheel.csv", "bot_iv110"),
         "pension": ld("daily_lab4.csv", "long | Pension month end (SPY vs TLT)")}
    W = {"dips": .14, "swing": .19, "ibs": .10, "calm": .03, "overnight_weak": .125, "momo": .15, "wheel": .10, "pension": .12}
    spy, bil = ld("daily_lab9.csv", "SPY buy and hold"), ld("daily_lab5.csv", "T-bills only (BIL)")
    df = pd.DataFrame(S)
    df = df[(df.index >= "2019-01-02") & (df.index <= "2026-11-28")].fillna(0)
    spy, bil = spy.reindex(df.index).fillna(0), bil.reindex(df.index).fillna(0)
    print("\nB. 2019 to Nov 2026 (all sleeves have data), CAGR / worst drop / Sharpe. No crypto, no T-bill interest.")
    for k in df:
        print(f"  {k:15s} {fmt(st(df[k]))}   corr with SPY {df[k].corr(spy):.2f}")
    tot = sum(df[k] * W[k] for k in W)
    v = tot.std() / spy.std()
    print(f"  ALL at live shares       {fmt(st(tot))}   beta {np.cov(tot, spy)[0, 1] / spy.var():.2f}")
    print(f"  SPY                      {fmt(st(spy))}")
    print(f"  SPY at the same risk ({v:.2f} SPY, rest T-bills) {fmt(st(v * spy + (1 - v) * bil))}")
    for k in W:
        w2 = {j: W[j] for j in W if j != k}
        s = sum(w2.values())
        print(f"  without {k:15s} {fmt(st(sum(df[j] * w2[j] / s * sum(W.values()) for j in w2)))}")
    print(df.corr().round(2).to_string())


if __name__ == "__main__":
    part_a()
    part_b()
