"""
Lab round 6: better odds per bet.

For each strategy, every trade gets a set of facts known at the moment of entry (how deep the dip, the
market's mood, volume, volatility, weekday...). Facts are ranked into 5 equal groups using trades BEFORE
the cut date only; a filter is chosen from that period only, then judged on the later trades it never saw.

Strategies: daily dips and swing (S&P 500 as it was, 2016 on, cut 2021-07-01), overnight (1994 on, cut 2012),
crypto crash buying (2021 on, cut 2023-07-01).
Writes results/lab6.md.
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
import universes as U  # noqa: E402
import lab as L  # noqa: E402
import lab2 as L2  # noqa: E402
from lab4 import DIPS, SWING, long_daily, sp500_members, stats, top_by_dollar_volume  # noqa: E402

OUT = L.OUT


def quintile_table(t, feats, cut, ret="ret"):
    """Average return and win rate by quintile of each fact; quintile edges from trades before `cut`."""
    ins, out = t[t.date < cut], t[t.date >= cut]
    lines = ["| fact | group (low to high) | trades before | avg before | win before | trades after | avg after | win after |",
             "|---|---|---|---|---|---|---|---|"]
    spread = {}
    for f in feats:
        x = ins[f].dropna()
        if x.nunique() < 5:
            edges = sorted(x.unique())
            grp = lambda v: v
        else:
            edges = list(np.quantile(x, [0.2, 0.4, 0.6, 0.8]))
            grp = lambda v, e=edges: np.searchsorted(e, v, side="right")
        gi, go = ins[f].dropna().map(grp), out[f].dropna().map(grp)
        means_in = ins.loc[gi.index].groupby(gi)[ret].mean()
        means_out = out.loc[go.index].groupby(go)[ret].mean()
        spread[f] = (means_in, means_out, edges)
        for g in sorted(set(gi) | set(go)):
            a, b = ins.loc[gi.index][gi == g], out.loc[go.index][go == g]
            lo = "-inf" if g == 0 or not isinstance(edges, list) or g > len(edges) else f"{edges[g - 1]:.3g}"
            label = f"{g + 1}" + (f" (from {lo})" if isinstance(g, (int, np.integer)) and len(edges) == 4 and g > 0 else "")
            lines.append(f"| {f} | {label} | {len(a)} | {a[ret].mean()*100:.2f}% | {(a[ret] > 0).mean()*100:.0f}% | "
                         f"{len(b)} | {b[ret].mean()*100 if len(b) else float('nan'):.2f}% | {(b[ret] > 0).mean()*100 if len(b) else float('nan'):.0f}% |")
    return lines, spread


def pick_filter(spread, min_gap=0.004):
    """From the before period only: the fact whose worst quintile is furthest below the rest (and at an end)."""
    best = None
    for f, (mi, _, edges) in spread.items():
        if len(mi) < 5 or not isinstance(edges, list) or len(edges) != 4:
            continue
        for end in (0, len(mi) - 1):
            rest = mi.drop(mi.index[end]).mean()
            gap = rest - mi.iloc[end]
            if gap > min_gap and (best is None or gap > best[0]):
                best = (gap, f, end, edges)
    return best


def stock_features(daily, syms, spy, member):
    col = lambda s, k: daily[s][k][~daily[s].index.duplicated()].reindex(spy.index).astype(float)
    c = pd.DataFrame({s: col(s, "c") for s in syms})
    v = pd.DataFrame({s: col(s, "v") for s in syms}).replace(0, np.nan)
    sc = spy["c"]
    r1 = sc.pct_change()
    v20 = r1.rolling(20).std()
    F = {
        "stock 5 day return": c.pct_change(5),
        "stock 6 month return vs SPY": c.pct_change(126).sub(sc.pct_change(126), axis=0),
        "volume vs 50 day avg": v / v.rolling(50).mean(),
        "stock volatility 20d": c.pct_change().rolling(20).std(),
        "distance from 200d avg": c / c.rolling(200).mean() - 1,
    }
    M = {
        "SPY volatility rank (1y)": v20.rolling(252).rank(pct=True),
        "SPY distance from 200d avg": sc / sc.rolling(200).mean() - 1,
        "SPY 5 day return": sc.pct_change(5),
        "breadth (share above 50d avg)": (c > c.rolling(50).mean()).where(member.reindex(columns=c.columns).fillna(False)).mean(axis=1),
        "weekday": pd.Series(spy.index.dayofweek, index=spy.index),
    }
    return F, M


def attach(t, F, M):
    t = t.copy()
    for k, m in F.items():
        t[k] = [m.at[d, s] if s in m.columns and d in m.index else np.nan for d, s in zip(t.date, t.symbol)]
    for k, s in M.items():
        t[k] = t.date.map(s)
    return t


def filter_mask(F, M, f, end, edges, idx, cols):
    """True where the trade is allowed: drops the chosen worst quintile."""
    src = F.get(f)
    if src is None:
        s = M[f]
        src = pd.DataFrame(np.repeat(s.values[:, None], len(cols), axis=1), index=s.index, columns=cols)
    src = src.reindex(index=idx, columns=cols)
    return (src >= edges[0]) if end == 0 else (src < edges[-1])


def main():
    from data import Data
    D = Data()
    t0 = time.time()
    md = ["# Lab round 6: better odds per bet", "", f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC. Filters are picked "
          "from the 'before' trades only and judged on the 'after' trades.", ""]

    # ---------------------------------------------------------------- dips and swing
    base = D.daily(["SPY"])
    spy = base["SPY"][base["SPY"].index >= "2015-01-01"]
    member = sp500_members(spy.index)
    daily = D.daily(sorted(member.columns))
    have = [s for s in member.columns if s in daily and len(daily[s]) > 20]
    top100 = top_by_dollar_volume(daily, member[have], 100)
    uni = {s: daily[s] for s in have}
    F, M = stock_features(daily, have, spy, member[have])
    cut = pd.Timestamp("2021-07-01")
    for name, p, extra in (("Daily dips", DIPS, ["rsi"]), ("Swing", SWING, ["score"])):
        r, t = E.daily_portfolio(uni, spy, {**p, "member": top100})
        t = t[t.date >= "2016-01-01"]
        t = attach(t, F, M)
        if name == "Swing":
            t["score"] = -t["score"]           # 3 month momentum (positive)
        lines, spread = quintile_table(t, extra + list(F) + list(M), cut)
        md += [f"## {name}: {len(t)} trades (cut {cut.date()})", ""] + lines + [""]
        pick = pick_filter({k: v for k, v in spread.items() if k in F or k in M})
        base_r = r[r.index >= "2016-01-01"]
        bi, bo = stats(base_r[base_r.index < cut]), stats(base_r[base_r.index >= cut])
        md.append(f"Without a filter: before {bi['cagr']*100:.1f}%/yr (Sharpe {bi['sharpe']:.2f}), after {bo['cagr']*100:.1f}%/yr (Sharpe {bo['sharpe']:.2f}).")
        if pick:
            gap, f, end, edges = pick
            mask = filter_mask(F, M, f, end, edges, spy.index, have) & top100.reindex(columns=have).fillna(False)
            r2, t2 = E.daily_portfolio(uni, spy, {**p, "member": mask})
            r2 = r2[r2.index >= "2016-01-01"]
            fi, fo = stats(r2[r2.index < cut]), stats(r2[r2.index >= cut])
            rule = f"skip when {f} {'<' if end == 0 else '>='} {edges[0] if end == 0 else edges[-1]:.3g}"
            md.append(f"Filter picked from the before trades: **{rule}** (that group trailed the rest by {gap*100:.2f}% a trade). "
                      f"With it: before {fi['cagr']*100:.1f}%/yr (Sharpe {fi['sharpe']:.2f}), after {fo['cagr']*100:.1f}%/yr (Sharpe {fo['sharpe']:.2f}).")
        md.append("")
        print(name, "done", f"{time.time()-t0:.0f}s", flush=True)

    # ---------------------------------------------------------------- overnight
    md += ["## Overnight every night (QQQ, IWM and SPY nights, 1994 on, cut 2012)", ""]
    rows = []
    LH = {s: long_daily(s) for s in ("SPY", "QQQ", "IWM")}
    sp = LH["SPY"]
    spr = sp["c"].pct_change()
    v20 = spr.rolling(20).std()
    for sym, df in LH.items():
        on = df["o"].shift(-1) / df["c"] - 1 - 2 * L.ETF
        x = pd.DataFrame({"date": df.index, "ret": on.values}).dropna()
        x["weekday"] = x.date.dt.dayofweek
        x["day return"] = x.date.map(df["c"].pct_change())
        x["close position in day range"] = x.date.map((df["c"] - df["l"]) / (df["h"] - df["l"]).replace(0, np.nan))
        x["SPY volatility rank (1y)"] = x.date.map(v20.rolling(252).rank(pct=True))
        x["SPY distance from 200d avg"] = x.date.map(sp["c"] / sp["c"].rolling(200).mean() - 1)
        x["days to month end"] = x.date.map(pd.Series(df.index, index=df.index).groupby(df.index.to_period("M")).cumcount(ascending=False))
        x["symbol"] = sym
        rows.append(x)
    ov = pd.concat(rows, ignore_index=True)
    lines, spread = quintile_table(ov, ["weekday", "day return", "close position in day range", "SPY volatility rank (1y)",
                                        "SPY distance from 200d avg", "days to month end"], pd.Timestamp("2012-01-01"))
    md += lines + [""]
    pick = pick_filter(spread, min_gap=0.0003)
    if pick:
        gap, f, end, edges = pick
        keep = (ov[f] >= edges[0]) if end == 0 else (ov[f] < edges[-1])
        for lab_, part in (("before 2012", ov.date < "2012-01-01"), ("2012 on", ov.date >= "2012-01-01")):
            a, b = ov[part], ov[part & keep]
            md.append(f"Filter '{f} {'<' if end == 0 else '>='} {edges[0] if end == 0 else edges[-1]:.3g}' skipped: {lab_}: all nights "
                      f"{a.ret.mean()*1e4:.1f} bp/night ({a.ret.mean()/a.ret.std()*np.sqrt(252):.2f} Sharpe), kept nights "
                      f"{b.ret.mean()*1e4:.1f} bp ({b.ret.mean()/b.ret.std()*np.sqrt(252):.2f}), share kept {len(b)/len(a):.0%}.")
    md.append("")

    # ---------------------------------------------------------------- crypto crash buying
    hourly = D.crypto_hourly(U.CRYPTO)
    rows = []
    btc = hourly["BTC/USD"]["c"]
    btc_d = btc.resample("1D").last()
    for sym, h in hourly.items():
        st = E.BAD_DATA_BEFORE.get(sym)
        h = h[h.index >= st] if st is not None else h
        c, o = h["c"], h["o"]
        drop = c / c.shift(4) - 1
        last = -10 ** 9
        for k in np.where((drop < -0.08).values)[0]:
            if k < last + 48 or k + 49 >= len(c):
                continue
            last = k
            t = c.index[k]
            d = t.normalize()
            b30 = btc_d[:d].iloc[-1] / btc_d[:d].iloc[-31] - 1 if len(btc_d[:d]) > 31 else np.nan
            rows.append({"date": t, "symbol": sym, "ret": c.iloc[k + 48] / o.iloc[k + 1] - 1 - 0.006,
                         "drop size": drop.iloc[k], "drop in 24h": c.iloc[k] / c.iloc[max(0, k - 24)] - 1,
                         "BTC 30 day return": b30, "hour (UTC)": t.hour, "weekend": int(t.dayofweek >= 5),
                         "coin": sym})
    cx = pd.DataFrame(rows)
    md += [f"## Crypto crash buying: {len(cx)} trades (cut 2023-07-01)", ""]
    lines, spread = quintile_table(cx, ["drop size", "drop in 24h", "BTC 30 day return", "hour (UTC)", "weekend"], pd.Timestamp("2023-07-01"))
    md += lines + [""]
    md.append(f"By coin: " + ", ".join(f"{k} {v*100:.1f}% ({n})" for k, v, n in
                                       zip(cx.groupby('coin').ret.mean().index, cx.groupby('coin').ret.mean(), cx.groupby('coin').size())))
    open(os.path.join(OUT, "lab6.md"), "w").write("\n".join(md) + "\n")
    print(f"total {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
