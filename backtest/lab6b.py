"""Lab 6b: robustness of the two round 6 leads. Writes results/lab6b.md."""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import engine as E  # noqa: E402
import lab as L  # noqa: E402
from lab4 import DIPS, long_daily, sp500_members, stats, top_by_dollar_volume  # noqa: E402

OUT = L.OUT


def main():
    from data import Data
    md = ["# Lab 6b: are the two leads robust?", ""]
    # overnight sizing by close position, with the SPY 200 day filter, half QQQ half IWM
    LH = {s: long_daily(s) for s in ("SPY", "QQQ", "IWM")}
    sp = LH["SPY"]["c"]
    up = sp > sp.rolling(200).mean()
    md += ["## Overnight: how much to hold by where the day closed (QQQ + IWM, SPY filter on)", "",
           "| sizing | CAGR on its money | worst drop | Sharpe | Sharpe before 2012 | Sharpe 2012 on | average size |", "|---|---|---|---|---|---|---|"]
    variants = {"always 100%": lambda pos, d: pd.Series(1.0, index=pos.index),
                "100% below 25% of range, else 50%": lambda pos, d: np.where(pos < 0.25, 1.0, 0.5),
                "100% below 50% of range, else 50%": lambda pos, d: np.where(pos < 0.5, 1.0, 0.5),
                "100% on down days, else 50%": lambda pos, d: np.where(d < 0, 1.0, 0.5),
                "scaled: 100% at the low, 40% at the high": lambda pos, d: 1.0 - 0.6 * pos.fillna(0.5)}
    for name, fn in variants.items():
        parts = []
        for sym in ("QQQ", "IWM"):
            df = LH[sym]
            pos = (df["c"] - df["l"]) / (df["h"] - df["l"]).replace(0, np.nan)
            w = pd.Series(fn(pos, df["c"].pct_change()), index=df.index).where(up.reindex(df.index).fillna(False), 0.0)
            on = df["o"].shift(-1) / df["c"] - 1 - 2 * L.ETF
            parts.append((w * on).shift(1).rename(sym))
        r = pd.concat(parts, axis=1).dropna(how="all").fillna(0).mean(axis=1)
        r = r[r.index >= "2001-06-01"]
        m, a, b = stats(r), stats(r[r.index < "2012-01-01"]), stats(r[r.index >= "2012-01-01"])
        md.append(f"| {name} | {m['cagr']*100:.1f}% | {m['dd']*100:.1f}% | {m['sharpe']:.2f} | {a['sharpe']:.2f} | {b['sharpe']:.2f} | "
                  f"{float(np.mean(fn(pos, df['c'].pct_change()))):.0%} |")
    md.append("")

    # dips: skip when SPY is far above its 200 day average, several thresholds
    D = Data()
    spy = D.daily(["SPY"])["SPY"]
    spy = spy[spy.index >= "2015-01-01"]
    member = sp500_members(spy.index)
    daily = D.daily(sorted(member.columns))
    have = [s for s in member.columns if s in daily and len(daily[s]) > 20]
    top = top_by_dollar_volume(daily, member[have], 100)
    uni = {s: daily[s] for s in have}
    dist = spy["c"] / spy["c"].rolling(200).mean() - 1
    md += ["## Daily dips: skip new buys when SPY is more than X above its 200 day average", "",
           "| X | CAGR | worst drop | Sharpe | 2016 to mid 2021 | mid 2021 on |", "|---|---|---|---|---|---|"]
    for x in (None, 0.08, 0.10, 0.12, 0.15):
        mask = top.reindex(columns=have).fillna(False)
        if x is not None:
            ok = (dist < x).reindex(spy.index).fillna(True)
            mask = mask & pd.DataFrame(np.repeat(ok.values[:, None], len(have), axis=1), index=spy.index, columns=have)
        r, _ = E.daily_portfolio(uni, spy, {**DIPS, "member": mask})
        r = r[r.index >= "2016-01-01"]
        m, a, b = stats(r), stats(r[r.index < "2021-07-01"]), stats(r[r.index >= "2021-07-01"])
        md.append(f"| {'none' if x is None else f'{x:.0%}'} | {m['cagr']*100:.1f}% | {m['dd']*100:.1f}% | {m['sharpe']:.2f} | "
                  f"{a['cagr']*100:.1f}% ({a['sharpe']:.2f}) | {b['cagr']*100:.1f}% ({b['sharpe']:.2f}) |")
    open(os.path.join(OUT, "lab6b.md"), "w").write("\n".join(md) + "\n")


if __name__ == "__main__":
    main()
