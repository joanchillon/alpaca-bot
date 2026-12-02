"""
Lab round 3: who is on the winning side of other people's forced or emotional trades?

A. Tax loss sellers: December dumping of the year's losers -> January rebound
B. Pension rebalancing: after stocks beat bonds in a month, funds sell stocks in the last days
C. Volatility insurance: hedgers overpay for protection; sellers (SVXY) collect it
D. Leveraged ETF and margin flows: big down days force selling into the close -> buy, sell next open
E. Option dealers: hedging flows around monthly option expiration (third Friday)

Writes results/lab3.md.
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


def events_table(name, t):
    """t: DataFrame with date, ret (strategy), bench (same period SPY)."""
    ins, out = t[t.date < E.SPLIT], t[t.date >= E.SPLIT]
    f = lambda x, k: f"{x[k].mean() * 100:.2f}%" if len(x) else ""
    return (f"| {name} | {len(t)} | {f(t, 'ret')} | {f(t, 'bench')} | {(t.ret > t.bench).mean() * 100:.0f}% | "
            f"{f(ins, 'ret')} vs {f(ins, 'bench')} | {f(out, 'ret')} vs {f(out, 'bench')} |")


def first_on_or_after(idx, ts):
    k = idx.searchsorted(ts)
    return idx[k] if k < len(idx) else None


# ---------------------------------------------------------------- A
def tax_loss(P, spy, k=10, worst=True, start_day=15, end_day=15, min_drop=None):
    c = P["c"]
    idx = c.index
    rows = []
    for y in range(2016, 2026):
        prev_end = c[c.index < pd.Timestamp(y, 1, 1)].index
        if not len(prev_end):
            continue
        base = c.loc[prev_end[-1]]
        d0 = first_on_or_after(idx, pd.Timestamp(y, 12, start_day))
        d1 = first_on_or_after(idx, pd.Timestamp(y + 1, 1, end_day))
        if d0 is None or d1 is None:
            continue
        ytd = (c.loc[d0] / base - 1).dropna()
        if min_drop is not None:
            ytd = ytd[ytd < min_drop]
        pick = ytd.sort_values(ascending=worst).index[:k]
        if not len(pick):
            continue
        r = (c.loc[d1, pick] / c.loc[d0, pick] - 1).mean() - 2 * L.STK
        rows.append((d0, r, spy["c"].loc[d1] / spy["c"].loc[d0] - 1))
    return pd.DataFrame(rows, columns=["date", "ret", "bench"])


# ---------------------------------------------------------------- B
def pension(spy, tlt, days=4, thr=0.02, mode="buy_when_bonds_won"):
    c = spy["c"]
    idx = c.index
    s = pd.Series(idx, index=idx)
    month = idx.to_period("M")
    rank_back = s.groupby(month).cumcount(ascending=False)
    first = s.groupby(month).transform("first")
    rows = []
    for d in idx[rank_back == days]:
        m0 = c.index[c.index < first[d]]
        if not len(m0):
            continue
        p0 = m0[-1]
        spread = (c[d] / c[p0] - 1) - (tlt["c"][d] / tlt["c"][p0] - 1)
        end = idx[(month == d.to_period("M"))][-1]
        nxt = idx[idx > end]
        r_end = c[end] / c[d] - 1
        r_next = c[nxt[min(3, len(nxt) - 1)]] / c[end] - 1 if len(nxt) > 3 else np.nan
        rows.append((d, spread, r_end, r_next))
    t = pd.DataFrame(rows, columns=["date", "spread", "last_days", "next_days"]).dropna()
    return t


# ---------------------------------------------------------------- C
def vol_seller(daily, spy, variant):
    sv = daily["SVXY"]["c"].reindex(spy.index)
    r1 = spy["c"].pct_change()
    if variant == "hold":
        w = sv.notna().astype(float)
    elif variant == "spy_trend":
        w = (spy["c"] > spy["c"].rolling(200).mean()).astype(float)
    elif variant == "calm":
        w = ((spy["c"] > spy["c"].rolling(200).mean()) & (r1.rolling(10).std() < r1.rolling(60).std())).astype(float)
    elif variant == "own_trend":
        w = (sv > sv.rolling(50).mean()).astype(float)
    elif variant == "after_spike":       # buy insurance sellers' price right after a storm calms (calm rule)
        v20, v5 = r1.rolling(20).std(), r1.rolling(5).std()
        spike = (v20 > v20.rolling(252).quantile(0.8)).rolling(30).max() > 0
        sig = (spike & (v5 < 0.6 * v20)).astype(float)
        e = sig.diff().clip(lower=0)
        w = sum(e.shift(i).fillna(0) for i in range(20)).clip(upper=1)
    w = w.where(sv.notna(), 0)
    return L.close_to_close(pd.DataFrame({"S": w}), pd.DataFrame({"S": sv.ffill()}), L.ETF), int(w.diff().clip(lower=0).sum())


# ---------------------------------------------------------------- D
def big_day_overnight(df, thr, up=False):
    d = df["c"].pct_change()
    sig = (d > thr) if up else (d < thr)
    on = df["o"].shift(-1) / df["c"] - 1
    return ((on - 2 * L.ETF).where(sig, 0)).shift(1).fillna(0), int(sig.sum())


# ---------------------------------------------------------------- E
def opex(spy, which="week", quarterly=False):
    c = spy["c"]
    idx = c.index
    w = pd.Series(0.0, index=idx)
    n = 0
    for p in pd.period_range(idx[0], idx[-1], freq="M"):
        if quarterly and p.month not in (3, 6, 9, 12):
            continue
        fr = pd.date_range(p.start_time, p.end_time, freq="W-FRI")
        if len(fr) < 3:
            continue
        third = fr[2]
        days = idx[(idx <= third + pd.Timedelta(days=0)) & (idx > third - pd.Timedelta(days=7))]
        if which == "after":
            days = idx[(idx > third) & (idx <= third + pd.Timedelta(days=7))]
        if not len(days):
            continue
        prev = idx[idx < days[0]]
        if not len(prev):
            continue
        hold = [prev[-1]] + list(days[:-1])     # weight at close t earns t+1
        w[hold] = 1.0
        n += 1
    return L.close_to_close(pd.DataFrame({"S": w}), pd.DataFrame({"S": c}), L.ETF), n


def main():
    from data import Data
    D = Data()
    t0 = time.time()
    syms = sorted(set(U.LARGE) | set(U.ETFS) | set(U.ORB) | {"SVXY", "VIXY"})
    daily = D.daily(syms)
    P = L.panel(daily, U.LARGE)
    PO = L.panel(daily, [s for s in U.ORB if s not in U.LARGE])
    idx = P["c"].index
    spy, qqq, iwm, tlt = (daily[s].reindex(idx) for s in ("SPY", "QQQ", "IWM", "TLT"))
    md = ["# Lab round 3: be on the other side of forced trades", "", f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC", ""]
    rows = []

    def add(group, name, out):
        r, n = out
        r, m = L.result(r, n)
        a, i, o = m["all"], m["in"], m["out"]
        rows.append((group, name, a["cagr"], a["max_dd"], a["sharpe"], i.get("cagr", 0), o.get("cagr", 0), a["exposure"], a["trades_per_year"]))
        print(name, f"{a['cagr']*100:.1f}% DD {a['max_dd']*100:.1f}%", flush=True)

    # A
    md += ["## A. Tax loss sellers (mid Dec to mid Jan)", "",
           "| test | years | avg return | SPY same days | beat SPY | before 2023 | 2023 on |", "|---|---|---|---|---|---|---|"]
    md.append(events_table("10 worst big stocks of the year", tax_loss(P, spy)))
    md.append(events_table("10 best big stocks (contrast)", tax_loss(P, spy, worst=False)))
    md.append(events_table("10 worst popular/volatile stocks", tax_loss(PO, spy)))
    md.append(events_table("10 worst popular, down 30%+", tax_loss(PO, spy, min_drop=-0.3)))
    md.append(events_table("10 worst big, buy Dec 20", tax_loss(P, spy, start_day=20)))
    md.append(events_table("10 worst popular, hold to Jan 31", tax_loss(PO, spy, end_day=31)))
    md.append("")

    # B
    t = pension(spy, tlt)
    md += ["## B. Pension month end rebalancing", "",
           "SPY minus TLT return so far in the month, 4 days before month end; what SPY did next.", "",
           "| stocks vs bonds this month | months | SPY last 4 days | SPY first 3 days next month |", "|---|---|---|---|"]
    for lab_, m in (("bonds won by 2%+", t.spread < -0.02), ("about even", t.spread.abs() <= 0.02), ("stocks won by 2%+", t.spread > 0.02)):
        x = t[m]
        md.append(f"| {lab_} | {len(x)} | {x.last_days.mean()*100:.2f}% | {x.next_days.mean()*100:.2f}% |")
    for half, x in (("before 2023", t[t.date < E.SPLIT]), ("2023 on", t[t.date >= E.SPLIT])):
        md.append(f"| {half}: bonds won / stocks won | | {x[x.spread < -0.02].last_days.mean()*100:.2f}% / {x[x.spread > 0.02].last_days.mean()*100:.2f}% | |")
    md.append("")
    w = pd.Series(0.0, index=idx)
    s_ = pd.Series(idx, index=idx)
    rb = s_.groupby(idx.to_period("M")).cumcount(ascending=False)
    for d in t[t.spread < -0.02].date:
        w[(idx >= d) & (idx.to_period("M") == d.to_period("M")) & (rb >= 1)] = 1.0
    add("strategies", "B: hold SPY last 4 days when bonds beat stocks 2%+", (L.close_to_close(pd.DataFrame({"S": w}), pd.DataFrame({"S": spy["c"]}), L.ETF), int((t.spread < -0.02).sum())))

    # C
    if "SVXY" in daily and len(daily["SVXY"]):
        for v in ("hold", "spy_trend", "calm", "own_trend", "after_spike"):
            add("strategies", f"C: short volatility (SVXY) {v}", vol_seller(daily, spy, v))
    # D
    for nm, df in (("SPY", spy), ("QQQ", qqq), ("IWM", iwm)):
        for thr in (-0.01, -0.015, -0.02):
            add("strategies", f"D: {nm} down {abs(thr):.1%}+ day, hold overnight", big_day_overnight(df, thr))
        add("strategies", f"D: {nm} up 1%+ day, hold overnight (contrast)", big_day_overnight(df, 0.01, up=True))
    # E
    add("strategies", "E: SPY only in option expiration week", opex(spy))
    add("strategies", "E: SPY only the week after expiration", opex(spy, "after"))
    add("strategies", "E: SPY only quarterly expiration week", opex(spy, quarterly=True))
    add("strategies", "SPY buy and hold", (spy["c"].pct_change().fillna(0), 0))

    md += ["## Strategies", "", "| test | CAGR | worst drop | Sharpe | CAGR before 2023 | CAGR 2023 on | invested | trades/yr |", "|---|---|---|---|---|---|---|---|"]
    for g, n, c, dd, sh, ci, co, ex, tr in rows:
        md.append(f"| {n} | {c*100:.1f}% | {dd*100:.1f}% | {sh:.2f} | {ci*100:.1f}% | {co*100:.1f}% | {ex*100:.0f}% | {tr:.0f} |")
    open(os.path.join(OUT, "lab3.md"), "w").write("\n".join(md) + "\n")
    print(f"total {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
