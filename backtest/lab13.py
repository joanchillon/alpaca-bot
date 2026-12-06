"""
Lab 13: out of sample checks of the two sleeves that help the bot's mix most (lab 12b): QQQ intraday momentum
("momo", server/momentum.py) and IBS mean reversion (server/ibs.py). Research only; nothing live changes.

The rules are the live ones and are not tuned here. The checks:
1. Out of sample in time. Momentum: Zarattini, Aziz & Barbon posted the rule in May 2024, so June 2024 on is
   data nobody could have fitted to; the 5 minute history is extended back to 2016 (before the 2019 used so far).
   IBS: popular from about 2010 to 2013, so 2014 on is after publication; daily history from 1994.
2. Out of sample in place: the same rules on other funds they were not chosen on.
3. Costs: momentum was run with 0.5 bp a side (daily_intraday.csv) in the mix and 2 bp in an older run that
   showed about zero. Here every cost from 0 to 3 bp, plus a version where the short leg (PSQ, a small inverse
   fund with a wider spread) pays 3 bp.
4. Neighbouring settings (lookback, band width; IBS thresholds) to see if the live ones are a lucky peak.
5. Regimes known in advance: the last 20 days' volatility (terciles from the past year) and SPY vs its 200 day average.
6. Significance: t statistic of the mean daily return and a block bootstrap share of losing histories.
Writes results/lab13.md and results/daily_lab13.csv.
"""
import math
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import engine as E  # noqa: E402
import lab as L  # noqa: E402
from lab4 import long_daily, bootstrap  # noqa: E402
from lab9b import ibs_positions  # noqa: E402

OUT = L.OUT
MOM_PUB = pd.Timestamp("2024-06-01")
IBS_PUB = pd.Timestamp("2014-01-01")


def st(r):
    r = r.dropna()
    if len(r) < 60 or r.std() == 0:
        return None
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    t = r.mean() / r.std() * math.sqrt(len(r))
    return {"cagr": eq.iloc[-1] ** (1 / yrs) - 1, "dd": (eq / eq.cummax() - 1).min(),
            "sh": r.mean() / r.std() * math.sqrt(252), "t": t}


def row(name, r, extra=""):
    m = st(r)
    if m is None:
        return f"| {name} | no data | | | |" + (" " + extra if extra else "")
    return f"| {name} | {m['cagr']*100:.1f}% | {m['dd']*100:.1f}% | {m['sh']:.2f} | {m['t']:.1f} |" + (" " + extra if extra else "")


def intraday_from(D, symbols, start):
    """5 minute bars from `start` in their own cache (the shared cache starts in 2019 and would not backfill)."""
    def fetch(chunk, tf, since, end):
        return D.api.stock_bars(chunk, tf, since, end)
    d = D._fetch("5min_2016", symbols, "5Min", start, fetch)
    out = {}
    for s, df in d.items():
        if not len(df):
            continue
        x = df.copy()
        x.index = x.index.tz_convert(E_TZ).tz_localize(None)
        t = x.index.hour * 60 + x.index.minute
        out[s] = x[(t >= 570) & (t < 960)]
    return out


E_TZ = "America/New_York"


def regimes(spy_c, idx):
    r = spy_c.pct_change()
    v20 = r.rolling(20).std()
    lo, hi = v20.rolling(252).quantile(1 / 3), v20.rolling(252).quantile(2 / 3)
    vol = pd.Series(np.where(v20 < lo, "calm", np.where(v20 > hi, "stormy", "normal")), index=spy_c.index)
    vol = vol.where(lo.notna())
    up = (spy_c > spy_c.rolling(200).mean()).map({True: "SPY above 200d", False: "SPY below 200d"})
    # known at yesterday's close
    return vol.shift().reindex(idx), up.shift().reindex(idx)


def regime_table(md, series, spy_c):
    md += ["| strategy | calm | normal | stormy | SPY above 200d | SPY below 200d |", "|---|---|---|---|---|---|"]
    for name, r in series.items():
        vol, up = regimes(spy_c, r.index)
        cells = []
        for lab_, g in (("calm", vol), ("normal", vol), ("stormy", vol), ("SPY above 200d", up), ("SPY below 200d", up)):
            x = r[g == lab_]
            cells.append(f"{x.mean()*252*100:.1f}%/yr (t {x.mean()/x.std()*math.sqrt(len(x)):.1f})" if len(x) > 30 and x.std() > 0 else "")
        md.append(f"| {name} | " + " | ".join(cells) + " |")
    md.append("")


def main():
    from data import Data
    D = Data()
    md = ["# Lab 13: out of sample checks of QQQ momentum and IBS", "",
          f"Run {pd.Timestamp.now('UTC'):%Y-%m-%d %H:%M} UTC. CAGR, worst drop and Sharpe on the sleeve's own money; "
          "t = t statistic of the mean daily return (about 2 or more is the usual bar).", ""]
    daily_out = {}

    # ============================================================ 1. QQQ momentum
    syms = ["QQQ", "SPY", "IWM", "DIA"]
    i5 = intraday_from(D, syms, datetime(2016, 1, 1, tzinfo=timezone.utc))
    dd = D.daily(syms + ["PSQ"])
    spy_c = dd["SPY"]["c"]
    first = {s: i5[s].index[0].date() for s in i5}
    md += ["## 1. QQQ intraday momentum (live rules: 14 day noise band, checks every 30 min, 2% vol target, short via PSQ)", "",
           f"5 minute history from: {first}.", "",
           "### Costs and time periods (QQQ)", "",
           "| version | CAGR | worst drop | Sharpe | t | before 2019 | 2019 to May 2024 | June 2024 on (after publication) |",
           "|---|---|---|---|---|---|---|---|"]
    base = {"kind": "noise", "short": True}
    q5, qd = i5["QQQ"], dd["QQQ"]

    def periods(r):
        cells = []
        for a, b in ((None, "2019-01-01"), ("2019-01-01", MOM_PUB), (MOM_PUB, None)):
            x = r
            if a is not None:
                x = x[x.index >= pd.Timestamp(a)]
            if b is not None:
                x = x[x.index < pd.Timestamp(b)]
            m = st(x)
            cells.append("" if m is None else f"{m['cagr']*100:.1f}% (Sharpe {m['sh']:.2f}, t {m['t']:.1f})")
        return " | ".join(cells) + " |"

    live_r = None
    for name, p in (("no costs", {"slip": 0.0}),
                    ("0.5 bp a side (used in the mix so far)", {"slip": 0.00005}),
                    ("1 bp a side", {"slip": 0.0001}),
                    ("2 bp a side (older run)", {"slip": 0.0002}),
                    ("3 bp a side", {"slip": 0.0003})):
        r, t = E.noise_momentum(q5, qd, {**base, **p})
        daily_out[f"momo QQQ {name}"] = r
        if name.startswith("1 bp"):
            live_r, live_t = r, t
        md.append(row(name, r, periods(r)))
    # short leg through PSQ costs more: rerun long only and short only and add a short side penalty
    r_long, t_long = E.noise_momentum(q5, qd, {**base, "short": False, "slip": 0.0001})
    r_short = live_r - r_long
    n_short_days = (r_short != 0)
    psq_extra = 0.0002 * 2                       # 2 bp more each side on PSQ days (one round trip a day at most)
    dvol = qd["c"].pct_change().rolling(14).std().shift().reindex(live_r.index)
    size = (0.02 / dvol).clip(upper=1.0).fillna(0)
    r_psq = live_r - n_short_days * size * psq_extra
    daily_out["momo QQQ 1 bp, PSQ leg 3 bp"] = r_psq
    md.append(row("1 bp a side, PSQ leg 3 bp", r_psq, periods(r_psq)))
    md.append(row("long only, 1 bp", r_long, periods(r_long)))
    md.append(row("short side only (PSQ), 1 bp", r_short, periods(r_short)))
    md.append("")
    if len(live_t):
        lt = live_t.copy()
        lt["year"] = pd.to_datetime(lt["date"]).dt.year
        g = lt.groupby("year")["ret"].agg(["size", "mean", lambda x: (x > 0).mean()])
        g.columns = ["trades", "avg trade", "win rate"]
        g["avg trade"] = (g["avg trade"] * 100).round(3).astype(str) + "%"
        g["win rate"] = (g["win rate"] * 100).round(0).astype(int).astype(str) + "%"
        per = (live_r.groupby(live_r.index.year).apply(lambda x: (1 + x).prod() - 1) * 100).round(1)
        g["sleeve return"] = per.reindex(g.index).astype(str) + "%"
        md += ["### Per year (QQQ, 1 bp a side)", "", g.to_markdown(), ""]

    md += ["### Same rule on other funds (1 bp a side; not chosen on these)", "",
           "| fund | CAGR | worst drop | Sharpe | t | before 2019 | 2019 to May 2024 | June 2024 on |", "|---|---|---|---|---|---|---|---|"]
    for s in ("SPY", "IWM", "DIA"):
        if s in i5 and s in dd:
            r, _ = E.noise_momentum(i5[s], dd[s], {**base, "slip": 0.0001})
            daily_out[f"momo {s} 1 bp"] = r
            md.append(row(s, r, periods(r)))
    md.append("")

    md += ["### Neighbouring settings (QQQ, 1 bp a side)", "",
           "| lookback days | band x0.8 | band x1.0 (live) | band x1.2 |", "|---|---|---|---|"]
    for lb in (10, 14, 20, 30):
        cells = []
        for band in (0.8, 1.0, 1.2):
            r, _ = E.noise_momentum(q5, qd, {**base, "slip": 0.0001, "lookback": lb, "band": band})
            m = st(r)
            cells.append(f"{m['cagr']*100:.1f}% / Sharpe {m['sh']:.2f}" if m else "")
        md.append(f"| {lb}{' (live)' if lb == 14 else ''} | " + " | ".join(cells) + " |")
    md.append("")

    b = bootstrap(live_r)
    if b:
        md += [f"Block bootstrap (QQQ, 1 bp): 5% worst case {b['p5']*100:.1f}%/yr, median {b['p50']*100:.1f}%, "
               f"chance of a losing history {b['lose']*100:.0f}%.", ""]
    md += ["### Regimes (QQQ, 1 bp; regime known at the previous close)", ""]
    regime_table(md, {"QQQ momentum": live_r}, spy_c)

    # ============================================================ 2. IBS
    md += ["## 2. IBS mean reversion (live: buy when the day's close is in the bottom 20% of its range, sell above 80%)", ""]
    funds = ["SPY", "QQQ", "IWM", "DIA", "EFA", "EWJ", "EWG", "EWU", "XLK", "XLF", "XLE", "XLV", "TLT", "GLD"]
    LH = {}
    for s in funds:
        try:
            LH[s] = long_daily(s)
        except Exception as e:
            print(s, "failed", e)
    md += ["### Long history, signal and fill at the close, 0.5 bp a side (later rows test places it was not chosen on)", "",
           "| fund | CAGR | worst drop | Sharpe | t | before 2014 | 2014 on (after publication) | 2020 on | buy and hold 2014 on |",
           "|---|---|---|---|---|---|---|---|---|"]
    lspy = LH["SPY"]["c"]
    for s, df in LH.items():
        df = df[df.index >= "1994-01-01"]
        c = df["c"]
        ibs = (c - df["l"]) / (df["h"] - df["l"]).replace(0, np.nan)
        pos = ibs_positions(ibs, 0.2, 0.8)
        r = L.close_to_close(pd.DataFrame({"S": pos}), pd.DataFrame({"S": c}), L.ETF)
        r = r[r.index >= df.index[0] + pd.Timedelta(days=30)]
        daily_out[f"ibs {s} close"] = r
        cells = []
        for a, b_ in ((None, IBS_PUB), (IBS_PUB, None), (pd.Timestamp("2020-01-01"), None)):
            x = r if a is None else r[r.index >= a]
            x = x if b_ is None else x[x.index < b_]
            m = st(x)
            cells.append("" if m is None else f"{m['cagr']*100:.1f}% (t {m['t']:.1f})")
        bh = st(c.pct_change()[c.index >= IBS_PUB])
        md.append(row(s, r, " | ".join(cells) + f" | {bh['cagr']*100:.1f}% |"))
    md.append("")

    md += ["### Rolling 5 year Sharpe of SPY IBS (close version)", ""]
    r = daily_out["ibs SPY close"]
    roll = (r.rolling(1260).mean() / r.rolling(1260).std() * math.sqrt(252)).dropna()
    yearly = roll.groupby(roll.index.year).last().round(2)
    md += [" | ".join(f"{y}: {v}" for y, v in yearly.items()), ""]

    md += ["### Live version: signal at 15:45 from 5 minute bars, fill at the close (2016 on)", "",
           "| fund | version | CAGR | worst drop | Sharpe | t | 2016 to 2019 | 2020 on |", "|---|---|---|---|---|---|---|---|"]
    for s in ("SPY", "QQQ", "IWM", "DIA"):
        x = i5[s]
        t = x.index.hour * 60 + x.index.minute
        y = x[t < 945]
        g = y.groupby(y.index.normalize())
        ibs_live = (g["c"].last() - g["l"].min()) / (g["h"].max() - g["l"].min()).replace(0, np.nan)
        dly = dd[s][dd[s].index >= "2016-01-01"]
        c = dly["c"]
        ibs_close = (c - dly["l"]) / (dly["h"] - dly["l"]).replace(0, np.nan)
        for vname, ibs, cost in (("close signal, 0.5 bp", ibs_close, L.ETF), ("15:45 signal, 0.5 bp", ibs_live.reindex(c.index), L.ETF),
                                 ("15:45 signal, 2 bp", ibs_live.reindex(c.index), 0.0002),
                                 ("15:45 signal, bought next open", None, L.ETF)):
            if ibs is None:      # next open entry and exit: no same bar look ahead at all
                pos = ibs_positions(ibs_live.reindex(c.index), 0.2, 0.8)
                o = dly["o"]
                held = pos.shift().fillna(0)          # decided yesterday 15:45, in from today's open
                ret = np.where(held.shift().fillna(0) == 1, c.pct_change(), 0.0)   # full days held close to close
                ret = pd.Series(ret, index=c.index)
                first_day = (held == 1) & (held.shift().fillna(0) == 0)
                last_day = (held == 0) & (held.shift().fillna(0) == 1)
                ret[first_day] = (c / o - 1)[first_day] - cost
                ret[last_day] = (o / c.shift() - 1)[last_day] - cost
                r = ret.fillna(0)
            else:
                pos = ibs_positions(ibs, 0.2, 0.8)
                r = L.close_to_close(pd.DataFrame({"S": pos}), pd.DataFrame({"S": c}), cost)
            if s == "SPY":
                daily_out[f"ibs SPY {vname}"] = r
            a, b_ = st(r[r.index < "2020-01-01"]), st(r[r.index >= "2020-01-01"])
            md.append(row(f"{s} | {vname}", r, f"{a['cagr']*100:.1f}% | {b_['cagr']*100:.1f}% |" if a and b_ else " | |"))
    md.append("")

    md += ["### IBS thresholds around the live 0.2 / 0.8 (SPY, close version, 2014 on only)", "",
           "| buy below \\ sell above | 0.7 | 0.8 | 0.9 |", "|---|---|---|---|"]
    df = LH["SPY"]
    df = df[df.index >= "2013-01-01"]
    c = df["c"]
    ibs = (c - df["l"]) / (df["h"] - df["l"]).replace(0, np.nan)
    for lo in (0.1, 0.2, 0.3):
        cells = []
        for hi in (0.7, 0.8, 0.9):
            r = L.close_to_close(pd.DataFrame({"S": ibs_positions(ibs, lo, hi)}), pd.DataFrame({"S": c}), L.ETF)
            m = st(r[r.index >= IBS_PUB])
            cells.append(f"{m['cagr']*100:.1f}% / {m['sh']:.2f}" if m else "")
        md.append(f"| {lo} | " + " | ".join(cells) + " |")
    md.append("")
    md += ["### Regimes (1994 on for IBS, 2016 on for momentum)", ""]
    regime_table(md, {"IBS SPY (close)": daily_out["ibs SPY close"], "QQQ momentum 1 bp": live_r}, lspy)

    # ============================================================ 3. the two together
    both = pd.DataFrame({"momo": live_r, "ibs": daily_out["ibs SPY 15:45 signal, 0.5 bp"]}).dropna()
    both = both[both.index >= "2016-03-01"]
    combo = both.mean(axis=1)
    spy_r = lspy.pct_change().reindex(both.index).fillna(0)
    md += ["## 3. The two together (half each, 2016 on, IBS live 15:45 version, momentum 1 bp)", "",
           f"Correlation of daily returns: {both['momo'].corr(both['ibs']):.2f}; momentum vs SPY {both['momo'].corr(spy_r):.2f}, "
           f"IBS vs SPY {both['ibs'].corr(spy_r):.2f}.", "",
           "| | CAGR | worst drop | Sharpe | t |", "|---|---|---|---|---|",
           row("momentum alone", both["momo"]), row("IBS alone", both["ibs"]), row("half each", combo),
           row("half each, June 2024 on", combo[combo.index >= MOM_PUB]), row("SPY", spy_r), ""]

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "lab13.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    pd.DataFrame(daily_out).to_csv(os.path.join(OUT, "daily_lab13.csv"), float_format="%.6g")
    print("\n".join(md))


if __name__ == "__main__":
    main()
