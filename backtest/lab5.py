"""
Lab round 5: can the bot gain from a crisis?

A. Crisis sleeve: trend following across assets that tend to rise in crashes (bonds, gold, the dollar,
   inverse S&P) with T-bills otherwise. Several rule speeds, from 2007 (covers 2008, 2020, 2022).
B. Crash filters for overnight (skip when SPY is below its 200 day average or volatility is extreme).
C. The whole bot with the crisis sleeve (on idle cash instead of plain T-bills, or with its own money).

Writes results/lab5.md.
"""

import os
import sys
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import engine as E  # noqa: E402
import lab as L  # noqa: E402
import lab2 as L2  # noqa: E402
from lab4 import long_daily, stats, bootstrap  # noqa: E402

OUT = L.OUT
CRISIS = ["TLT", "IEF", "GLD", "UUP", "SH", "DBC"]
CRASHES = [("2008 crash", "2007-10-09", "2009-03-09"), ("2011 debt scare", "2011-04-29", "2011-10-03"),
           ("2015/16 selloff", "2015-07-20", "2016-02-11"), ("2018 Q4", "2018-09-20", "2018-12-24"),
           ("2020 Covid", "2020-02-19", "2020-03-23"), ("2022 bear", "2022-01-03", "2022-10-12"),
           ("2025 tariff drop", "2025-02-19", "2025-04-08")]


def period_ret(r, a, b):
    x = r[(r.index > pd.Timestamp(a)) & (r.index <= pd.Timestamp(b))]
    return (1 + x).prod() - 1 if len(x) else np.nan


def trend_sleeve(px, bil, look, freq, rule="mom", top=None):
    """Rebalance on `freq` ('M' month end, 'W' Friday). Hold, equally, every asset whose `look` day return beats
    T-bills (rule 'mom') or whose price is above its `look` day average (rule 'sma'); rest in T-bills."""
    c = px.ffill()
    if rule == "mom":
        score = c.pct_change(look).sub(bil.pct_change(look), axis=0)
        ok = score > 0
    else:
        ok = c > c.rolling(look).mean()
        score = c / c.rolling(look).mean() - 1
    ok = ok & c.notna()
    if top:
        rank = score.where(ok).rank(axis=1, ascending=False)
        ok = ok & rank.le(top)
    idx = c.index
    if freq == "M":
        reb = pd.Series(idx, index=idx).groupby(idx.to_period("M")).transform("max") == pd.Series(idx, index=idx)
    else:
        reb = pd.Series(idx.dayofweek == 4, index=idx)
    n = len(px.columns) if not top else top
    w = (ok.astype(float) / n).where(reb).ffill().fillna(0)
    w["BIL"] = 1 - w.sum(axis=1)
    allp = pd.concat([c, bil.rename("BIL")], axis=1).ffill()
    return L.close_to_close(w, allp, L.ETF)


def main():
    t0 = time.time()
    LH = {s: long_daily(s) for s in ["SPY", "QQQ", "IWM", "BIL"] + CRISIS}
    start = "2007-06-01"
    idx = LH["SPY"].index[LH["SPY"].index >= start]
    px = pd.DataFrame({s: LH[s]["c"] for s in CRISIS}).reindex(idx)
    bil = LH["BIL"]["c"].reindex(idx).ffill()
    spy_r = LH["SPY"]["c"].pct_change().reindex(idx).fillna(0)
    bil_r = bil.pct_change().fillna(0)

    md = ["# Lab round 5: gaining from a crisis", "", f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC. From mid 2007; "
          f"assets: {', '.join(CRISIS)} (inverse S&P is SH), T-bills = BIL. ETF costs 0.005% a side.", ""]
    sleeves = {}
    for look, freq, rule, top in ((252, "M", "mom", None), (126, "M", "mom", None), (63, "W", "mom", None),
                                  (200, "M", "sma", None), (63, "W", "mom", 2), (126, "M", "mom", 3)):
        name = f"{rule} {look}d, {'monthly' if freq == 'M' else 'weekly'}" + (f", best {top}" if top else "")
        sleeves[name] = trend_sleeve(px, bil, look, freq, rule, top)
    sleeves["T-bills only (BIL)"] = bil_r
    sleeves["Bonds and gold 50/50 always"] = 0.5 * px["TLT"].pct_change().fillna(0) + 0.5 * px["GLD"].pct_change().fillna(0)
    sleeves["SPY buy and hold"] = spy_r

    md += ["## A. Crisis sleeve on its own", "", "| rule | CAGR | worst drop | Sharpe | " + " | ".join(n for n, _, _ in CRASHES) + " | normal years (2010-2019, 2023-2024) |",
           "|---" * (5 + len(CRASHES)) + "|"]
    for name, r in sleeves.items():
        r = r[r.index >= "2008-01-01"] if False else r
        m = stats(r)
        cr = [period_ret(r, a, b) for _, a, b in CRASHES]
        yrs = (1 + r).groupby(r.index.year).prod() - 1
        normal = yrs[[y for y in yrs.index if 2010 <= y <= 2019 or y in (2023, 2024)]].mean()
        md.append(f"| {name} | {m['cagr']*100:.1f}% | {m['dd']*100:.1f}% | {m['sharpe']:.2f} | "
                  + " | ".join(f"{x*100:+.1f}%" for x in cr) + f" | {normal*100:.1f}%/yr |")
    md.append("")

    # ---------------------------------------------------------------- B. overnight filters
    md += ["## B. Overnight every night, with crash filters (from the 1990s)", "",
           "| version | CAGR | worst drop | Sharpe | 2008 | 2020 | 2022 |", "|---|---|---|---|---|---|---|"]
    for nm in ("QQQ", "IWM"):
        df = LH[nm]
        sp = LH["SPY"]["c"].reindex(df.index).ffill()
        r1 = sp.pct_change()
        up = sp > sp.rolling(200).mean()
        v20 = r1.rolling(20).std()
        calmish = v20 < v20.rolling(252).quantile(0.9)
        for label, sig in (("every night", df["c"].notna()), ("only when SPY above 200d avg", up),
                           ("skip top 10% volatility days", calmish), ("both filters", up & calmish)):
            r = L2.overnight(df, sig)[0]
            r = r[r.index >= r.index[0] + pd.Timedelta(days=400)]
            m = stats(r)
            yr = (1 + r).groupby(r.index.year).prod() - 1
            md.append(f"| {nm} {label} | {m['cagr']*100:.1f}% | {m['dd']*100:.1f}% | {m['sharpe']:.2f} | "
                      f"{yr.get(2008, np.nan)*100:.1f}% | {yr.get(2020, np.nan)*100:.1f}% | {yr.get(2022, np.nan)*100:.1f}% |")
    md.append("")

    # ---------------------------------------------------------------- C. with the whole bot
    try:
        allb = pd.read_csv(os.path.join(OUT, "daily_lab4.csv"), index_col=0, parse_dates=True)["ALL together"].dropna()
        md += ["## C. The whole bot (2016 on) with a crisis sleeve", "",
               "Idle cash version: the ~24% of the account that sits idle runs the crisis sleeve instead of plain T-bills "
               "(it can be sold any time). Own money version: the sleeve gets X% and every other strategy shrinks to make room.", "",
               "| version | CAGR | worst drop | Sharpe | 2018 Q4 | 2020 Covid | 2022 bear | 2025 drop | bad luck 5% CAGR |",
               "|---|---|---|---|---|---|---|---|---|"]
        rows = [("bot now", allb)]
        for name in [n for n in sleeves if n.startswith(("mom", "sma"))]:
            s = sleeves[name].reindex(allb.index).fillna(0)
            b = bil_r.reindex(allb.index).fillna(0)
            rows.append((f"+ {name} on idle cash", allb + 0.24 * (s - b)))
        best = max([n for n in sleeves if n.startswith(("mom", "sma"))],
                   key=lambda n: stats(sleeves[n][sleeves[n].index >= "2016-01-01"])["sharpe"])
        s = sleeves[best].reindex(allb.index).fillna(0)
        for x in (0.10, 0.20):
            rows.append((f"{x:.0%} own money in {best}", allb * (1 - x) + x * s))
        for name, r in rows:
            m, bs = stats(r), bootstrap(r)
            cr = {n: period_ret(r, a, b) for n, a, b in CRASHES}
            md.append(f"| {name} | {m['cagr']*100:.1f}% | {m['dd']*100:.1f}% | {m['sharpe']:.2f} | {cr['2018 Q4']*100:+.1f}% | "
                      f"{cr['2020 Covid']*100:+.1f}% | {cr['2022 bear']*100:+.1f}% | {cr['2025 tariff drop']*100:+.1f}% | {bs['p5']*100:.1f}% |")
        md.append("")
    except Exception as e:
        import traceback
        traceback.print_exc()
        md.append(f"whole bot part failed: {e}")
    open(os.path.join(OUT, "lab5.md"), "w").write("\n".join(md) + "\n")
    pd.DataFrame(sleeves).to_csv(os.path.join(OUT, "daily_lab5.csv"), float_format="%.6g")
    print(f"total {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
