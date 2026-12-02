"""
Lab round 2: are the round 1 survivors real? Small rule changes, plain baselines, a realistic
version of the overnight trade (signal at 15:45, fill at the close, out at the open), and blends.
Writes results/lab2.md.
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

OUT = L.OUT


def overnight(df, sig, cost=L.ETF):
    on = df["o"].shift(-1) / df["c"] - 1
    r = (on - 2 * cost).where(sig, 0)
    return r.shift(1).fillna(0), int(sig.sum())


def weak_close_live(df, i5, q=0.25):
    """Signal from what is known at 15:45: price vs the day's range so far. Fill at the close, out at next open."""
    sig = pd.Series(False, index=df.index)
    for d, x in i5.groupby(i5.index.normalize()):
        t = x.index.hour * 60 + x.index.minute
        y = x[t < 945]                       # bars that finished by 15:45
        if len(y) < 60:
            continue
        hi, lo, p = y["h"].max(), y["l"].min(), y["c"].iloc[-1]
        if hi > lo and (p - lo) / (hi - lo) < q and d in sig.index:
            sig[d] = True
    return sig


def calm(spy_df, ratio=0.6, hold=20, q=0.8, look=30):
    c = spy_df["c"]
    r1 = c.pct_change()
    v20, v5 = r1.rolling(20).std(), r1.rolling(5).std()
    spike = (v20 > v20.rolling(252).quantile(q)).rolling(look).max() > 0
    sig = (spike & (v5 < ratio * v20)).astype(float)
    entries = sig.diff().clip(lower=0)
    w = sum(entries.shift(i).fillna(0) for i in range(hold)).clip(upper=1)
    return L.close_to_close(pd.DataFrame({"S": w}), pd.DataFrame({"S": c}), L.ETF), int(entries.sum())


def leaders(P, spy, k=10, hold=5, pct=0.7, look=5, trend=True):
    c = P["c"]
    mom = c.shift(look) / c.shift(126) - 1
    lead = mom.rank(axis=1, pct=True) >= pct
    mask = lead
    if trend:
        up = (spy["c"] > spy["c"].rolling(200).mean()).reindex(c.index).fillna(False)
        mask = lead.mul(up, axis=0).astype(bool)
    sel = L.top_k(c.pct_change(look), mask, k, ascending=True)
    return L.close_to_close(L.hold_book(sel, hold, k), c, L.STK), L.trade_count(sel)


def main():
    from data import Data
    D = Data()
    t0 = time.time()
    daily = D.daily(sorted(set(U.LARGE) | set(U.ETFS)))
    P = L.panel(daily, U.LARGE)
    idx = P["c"].index
    spy = daily["SPY"].reindex(idx)
    qqq = daily["QQQ"].reindex(idx)
    iwm = daily["IWM"].reindex(idx)
    i5 = D.intraday(["SPY", "QQQ"])
    rows, series = [], {}

    def add(group, name, out):
        r, n = out
        r, m = L.result(r, n)
        series[name] = r
        a, i, o = m["all"], m["in"], m["out"]
        rows.append((group, name, a["cagr"], a["max_dd"], a["sharpe"], i.get("cagr", 0), o.get("cagr", 0),
                     i.get("sharpe", 0), o.get("sharpe", 0), a["exposure"], a["trades_per_year"]))
        print(f"{name}: {a['cagr']*100:.1f}% DD {a['max_dd']*100:.1f}% in {i.get('cagr',0)*100:.1f} out {o.get('cagr',0)*100:.1f}", flush=True)

    pos = lambda df: (df["c"] - df["l"]) / (df["h"] - df["l"]).replace(0, np.nan)
    # ---- overnight
    for nm, df in (("QQQ", qqq), ("SPY", spy), ("IWM", iwm)):
        add("overnight", f"{nm} every night (baseline)", overnight(df, df["c"].notna()))
        add("overnight", f"{nm} after strong close (top 25%)", overnight(df, pos(df) > 0.75))
        for q in (0.2, 0.25, 0.33, 0.5):
            add("overnight", f"{nm} weak close < {q:.0%}", overnight(df, pos(df) < q))
    add("overnight", "QQQ weak close 25% + above 200d", overnight(qqq, (pos(qqq) < 0.25) & (qqq["c"] > qqq["c"].rolling(200).mean())))
    add("overnight", "QQQ down day (close < open)", overnight(qqq, qqq["c"] < qqq["o"]))
    add("overnight", "QQQ weak close 25%, 0.02% cost", overnight(qqq, pos(qqq) < 0.25, cost=0.0002))
    live = weak_close_live(qqq, i5["QQQ"])
    add("overnight", "QQQ weak close, live signal at 15:45 (2019+)", overnight(qqq, live))
    add("overnight", "QQQ weak close, same days, close signal (2019+)", overnight(qqq, (pos(qqq) < 0.25) & (qqq.index >= "2019-01-01")))
    live_s = weak_close_live(spy, i5["SPY"])
    add("overnight", "SPY+QQQ weak close live, half each", (
        (overnight(qqq, live)[0] + overnight(spy, live_s)[0]) / 2, int(live.sum() + live_s.sum())))

    # ---- calm after storm
    add("calm", "SPY above 200d (baseline)", (L.close_to_close(
        pd.DataFrame({"S": (spy["c"] > spy["c"].rolling(200).mean()).astype(float)}), pd.DataFrame({"S": spy["c"]}), L.ETF), 0))
    for ratio in (0.5, 0.6, 0.7):
        for hold in (10, 20, 40):
            add("calm", f"calm ratio {ratio} hold {hold}", calm(spy, ratio, hold))
    add("calm", "calm spike top 10%", calm(spy, q=0.9))
    add("calm", "calm look back 60", calm(spy, look=60))
    add("calm", "calm on QQQ", calm(qqq))

    # ---- leaders with a bad week
    for k in (5, 10, 20):
        for hold in (3, 5, 10):
            add("leaders", f"leaders k{k} hold{hold}", leaders(P, spy, k, hold))
    add("leaders", "leaders top 20% momentum", leaders(P, spy, pct=0.8))
    add("leaders", "leaders top 50% momentum", leaders(P, spy, pct=0.5))
    add("leaders", "leaders no SPY filter", leaders(P, spy, trend=False))
    add("leaders", "leaders 10 day dip", leaders(P, spy, look=10, hold=10))
    add("leaders", "plain: worst week, any stock (baseline)", leaders(P, spy, pct=0.0))

    # ---- blends with what runs now
    try:
        dd = pd.read_csv(os.path.join(OUT, "daily_daily.csv"), index_col=0, parse_dates=True)["stocks_10_spy_rsi5"]
        sw = pd.read_csv(os.path.join(OUT, "daily_swing.csv"), index_col=0, parse_dates=True).iloc[:, 0]
        base = pd.concat([dd, sw], axis=1).fillna(0)
        cur = 0.5 * base.iloc[:, 0] + 0.5 * base.iloc[:, 1]
        add("blend", "now: dips 50 + swing 50", (cur, 0))
        ov = series["QQQ weak close < 25%"]
        lead = series["leaders k10 hold5"]
        cm = series["calm ratio 0.6 hold 20"]
        j = cur.index.intersection(ov.index)
        add("blend", "dips 50 + swing 50, overnight QQQ on top (idle cash)", (cur[j] + 0.5 * ov[j], 0))
        add("blend", "dips 35 + swing 40 + leaders 25", ((0.35 * base.iloc[:, 0] + 0.4 * base.iloc[:, 1]).reindex(j).fillna(0) + 0.25 * lead[j], 0))
        add("blend", "dips 35 + swing 40 + leaders 25 + overnight on top", ((0.35 * base.iloc[:, 0] + 0.4 * base.iloc[:, 1]).reindex(j).fillna(0) + 0.25 * lead[j] + 0.5 * ov[j], 0))
        add("blend", "dips 40 + swing 40 + calm 20", ((0.4 * base.iloc[:, 0] + 0.4 * base.iloc[:, 1]).reindex(j).fillna(0) + 0.2 * cm[j], 0))
    except Exception as e:
        print("blend failed", e)

    df = pd.DataFrame(rows, columns=["group", "test", "cagr", "dd", "sharpe", "cagr_in", "cagr_out", "sh_in", "sh_out", "invested", "trades_yr"])
    md = ["# Lab round 2", "", f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC", ""]
    for g, x in df.groupby("group", sort=False):
        md += [f"## {g}", "", "| test | CAGR | worst drop | Sharpe | CAGR in | CAGR out | Sharpe in | Sharpe out | invested | trades/yr |",
               "|---|---|---|---|---|---|---|---|---|---|"]
        for _, r in x.iterrows():
            md.append(f"| {r.test} | {r.cagr*100:.1f}% | {r.dd*100:.1f}% | {r.sharpe:.2f} | {r.cagr_in*100:.1f}% | {r.cagr_out*100:.1f}% | "
                      f"{r.sh_in:.2f} | {r.sh_out:.2f} | {r.invested*100:.0f}% | {r.trades_yr:.0f} |")
        md.append("")
    yr = pd.DataFrame({n: (1 + r).groupby(r.index.year).prod() - 1 for n, r in series.items()
                       if n in ("QQQ weak close < 25%", "QQQ every night (baseline)", "calm ratio 0.6 hold 20", "leaders k10 hold5")})
    md.append("Per year (%):\n\n" + L.__dict__.get("_", "") + "| | " + " | ".join(yr.columns) + " |\n|---" + "|---" * len(yr.columns) + "|")
    for y, row in yr.iterrows():
        md.append(f"| {y} | " + " | ".join(f"{v*100:.1f}" for v in row) + " |")
    open(os.path.join(OUT, "lab2.md"), "w").write("\n".join(md) + "\n")
    pd.DataFrame(series).to_csv(os.path.join(OUT, "daily_lab2.csv"), float_format="%.6g")
    print(f"total {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
