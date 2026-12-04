"""
Lab 18 (research only): how stable are swing's settings?

Lab 4's walk forward (2.6% vs 8.4%) tested 4 entry/exit pairs WITHOUT the live trend rules. Here:
the live rules (S&P 500 members as they were, 100 most traded, SPY filter, stock 50 day average
above 200 day, sell all when SPY is below its 200 day average, fills at the close, 0.05% a side)
over a wider grid, then:
  1. Sharpe and CAGR for every setting (is 55/20 on a plateau or a peak?)
  2. the same grid without the trend rules (how much do the trend rules matter?)
  3. walk forward with 1, 2 and 3 year look backs, and a "plateau" pick (best average of the
     setting and its neighbours) instead of the single best
  4. first half vs second half: do the best settings of 2016 to 2020 stay good in 2021 to 2026?
  5. year by year rank of the live setting

Writes results/lab18_swing.md and results/daily_lab18_swing.csv.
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
import research_common as R  # noqa: E402
from lab4 import SWING, sp500_members, top_by_dollar_volume  # noqa: E402

PAIRS = [(20, 10), (40, 10), (40, 20), (40, 30), (55, 10), (55, 20), (55, 30), (55, 50), (70, 10), (70, 20),
         (70, 30), (70, 50), (100, 10), (100, 20), (100, 30), (100, 50)]
SLOTS = (5, 10, 15)
LIVE = "55/20 k10 trend"


def neighbours(key, keys):
    en, ex, k = key
    ens = [20, 40, 55, 70, 100]
    exs = [10, 20, 30, 50]
    out = []
    for e2 in ens:
        for x2 in exs:
            for k2 in SLOTS:
                if (abs(ens.index(e2) - ens.index(en)) <= 1 and abs(exs.index(x2) - exs.index(ex)) <= 1
                        and abs(SLOTS.index(k2) - SLOTS.index(k)) <= 1 and (e2, x2, k2) in keys):
                    out.append((e2, x2, k2))
    return out


def main():
    from data import Data
    D = Data()
    t0 = time.time()
    md = ["# Lab 18: swing settings stability (research only)", "", f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC.", "",
          __doc__.split("Here:")[1].split("Writes")[0].strip(), ""]
    spy = D.daily(["SPY"])["SPY"]
    spy = spy[spy.index >= "2015-01-01"]
    member = sp500_members(spy.index)
    daily = D.daily(sorted(member.columns))
    have = [s for s in member.columns if s in daily and len(daily[s]) > 20]
    top = top_by_dollar_volume(daily, member[have], 100)
    uni = {s: daily[s] for s in have}
    grid, trades = {}, {}
    for en, ex in PAIRS:
        for k in SLOTS:
            for trend in (True, False):
                if not trend and k != 10:
                    continue
                p = {**SWING, "entry_days": en, "exit_days": ex, "slots": k, "member": top, "trend": trend, "spy_exit": trend}
                r, tr = E.daily_portfolio(uni, spy, p)
                key = f"{en}/{ex} k{k} {'trend' if trend else 'plain'}"
                grid[key] = r[r.index >= "2016-01-01"]
                trades[key] = tr
        print(f"{en}/{ex} done {time.time()-t0:.0f}s", flush=True)
    live = grid[LIVE]
    spy_r = spy["c"].pct_change().reindex(live.index).fillna(0)
    st = {k: R.full_stats(v) for k, v in grid.items()}

    # 1 and 2
    md += ["## 1. Every setting with the live trend rules (2016 to 2026)", ""]
    for k in SLOTS:
        tab = pd.DataFrame({f"exit {ex}": {f"entry {en}": (f"{st[f'{en}/{ex} k{k} trend']['sharpe']:.2f} / "
                                                           f"{st[f'{en}/{ex} k{k} trend']['cagr']*100:.1f}%")
                                           for en in (20, 40, 55, 70, 100) if (en, ex) in PAIRS}
                            for ex in (10, 20, 30, 50)}).fillna("")
        md += [f"{k} slots (Sharpe / CAGR):", "", R.to_md(tab), ""]
    tr_keys = [k for k in grid if k.endswith("trend")]
    sh = pd.Series({k: st[k]["sharpe"] for k in tr_keys})
    md += [f"Live 55/20 with 10 slots: Sharpe {st[LIVE]['sharpe']:.2f}, CAGR {st[LIVE]['cagr']*100:.1f}%, worst drop "
           f"{st[LIVE]['dd']*100:.1f}%, {len(trades[LIVE])} trades. Rank {int((sh > sh[LIVE]).sum()) + 1} of {len(sh)}; "
           f"grid median Sharpe {sh.median():.2f}, worst {sh.min():.2f}, best {sh.max():.2f} ({sh.idxmax()}).", "",
           "## 2. Same grid without the trend rules (10 slots)", ""]
    tab = pd.DataFrame({f"exit {ex}": {f"entry {en}": f"{st[f'{en}/{ex} k10 plain']['sharpe']:.2f} / {st[f'{en}/{ex} k10 plain']['cagr']*100:.1f}%"
                                       for en in (20, 40, 55, 70, 100) if (en, ex) in PAIRS} for ex in (10, 20, 30, 50)}).fillna("")
    md += [R.to_md(tab), ""]
    diff = pd.Series({f"{en}/{ex}": st[f"{en}/{ex} k10 trend"]["sharpe"] - st[f"{en}/{ex} k10 plain"]["sharpe"] for en, ex in PAIRS})
    md += [f"Trend rules change the Sharpe by {diff.median():+.2f} on the median setting (range {diff.min():+.2f} to {diff.max():+.2f}); "
           f"they help in {(diff > 0).mean():.0%} of settings.", ""]

    # 3 walk forward
    md += ["## 3. Walk forward with the live trend rules", "", "| method | years | CAGR | Sharpe | worst drop | picks |", "|---|---|---|---|---|---|"]
    tg = {k: grid[k] for k in tr_keys}
    for look, first in ((1, 2017), (2, 2018), (3, 2019)):
        wf, picks = R.walk_forward(tg, first, look=look)
        m = R.full_stats(wf)
        md.append(f"| best of previous {look} yr | {first} on | {m['cagr']*100:.1f}% | {m['sharpe']:.2f} | {m['dd']*100:.1f}% | "
                  + "; ".join(f"{y}: {p.replace(' trend', '')}" for y, p in picks.items()) + " |")
        # plateau pick: best average Sharpe of a setting and its neighbours
        df = pd.DataFrame(tg).fillna(0)
        keys = {tuple([int(k.split("/")[0]), int(k.split("/")[1].split()[0]), int(k.split(" k")[1].split()[0])]): k for k in tg}
        out, pk = [], {}
        for y in range(first, df.index[-1].year + 1):
            past = df[(df.index.year >= y - look) & (df.index.year < y)]
            s = past.mean() / past.std().replace(0, np.nan)
            score = {kk: np.nanmean([s[keys[n]] for n in neighbours(kk, keys)]) for kk in keys}
            best = keys[max(score, key=score.get)]
            pk[y] = best
            out.append(df.loc[df.index.year == y, best])
        pw = pd.concat(out)
        m = R.full_stats(pw)
        md.append(f"| plateau pick, previous {look} yr | {first} on | {m['cagr']*100:.1f}% | {m['sharpe']:.2f} | {m['dd']*100:.1f}% | "
                  + "; ".join(f"{y}: {p.replace(' trend', '')}" for y, p in pk.items()) + " |")
        lv = live[live.index.year >= first]
        m = R.full_stats(lv)
        md.append(f"| fixed live 55/20 k10 | {first} on | {m['cagr']*100:.1f}% | {m['sharpe']:.2f} | {m['dd']*100:.1f}% | |")
        g = pd.DataFrame(tg)
        g = g[g.index.year >= first]
        mm = g.mean(axis=1)
        m = R.full_stats(mm)
        md.append(f"| average of all {len(tg)} settings | {first} on | {m['cagr']*100:.1f}% | {m['sharpe']:.2f} | {m['dd']*100:.1f}% | |")
        series_wf = wf
    md.append("")

    # 4 halves
    a = pd.Series({k: R.full_stats(v[v.index < "2021-01-01"])["sharpe"] for k, v in tg.items()})
    b = pd.Series({k: R.full_stats(v[v.index >= "2021-01-01"])["sharpe"] for k, v in tg.items()})
    top5 = a.sort_values(ascending=False).index[:5]
    md += ["## 4. Do 2016 to 2020 winners stay winners in 2021 to 2026?", "",
           f"Rank correlation of Sharpe between the halves: {a.rank().corr(b.rank()):+.2f} (1 = same order, 0 = no relation).", "",
           "| setting | Sharpe 2016 to 2020 | rank | Sharpe 2021 on | rank |", "|---|---|---|---|---|"]
    for k in list(top5) + [LIVE]:
        md.append(f"| {k} | {a[k]:.2f} | {int((a > a[k]).sum()) + 1} | {b[k]:.2f} | {int((b > b[k]).sum()) + 1} |")
    md.append("")

    # 5 year by year
    yr = pd.DataFrame({k: (1 + v).groupby(v.index.year).prod() - 1 for k, v in tg.items()})
    rank = yr.rank(axis=1, ascending=False)
    md += ["## 5. The live setting year by year", "", "| year | live 55/20 k10 | rank of " + str(len(tg)) + " | grid median | best setting that year | SPY |",
           "|---|---|---|---|---|---|"]
    spy_y = (1 + spy_r).groupby(spy_r.index.year).prod() - 1
    for y in yr.index:
        md.append(f"| {y} | {yr.loc[y, LIVE]*100:+.1f}% | {int(rank.loc[y, LIVE])} | {yr.loc[y].median()*100:+.1f}% | "
                  f"{yr.loc[y].idxmax().replace(' trend', '')} ({yr.loc[y].max()*100:+.0f}%) | {spy_y.get(y, np.nan)*100:+.1f}% |")
    md += ["", "Luck check on the live setting: " + R.luck_line(live, R.TRIALS_BEFORE + 330 + len(grid)), ""]
    R.save("lab18_swing", md, {"swing live 55/20": live, "swing walk forward 3y": series_wf, "swing grid average": pd.DataFrame(tg).mean(axis=1)})
    print(f"total {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
