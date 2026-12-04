"""
Lab 15 (research only): statistical arbitrage, pairs trading (distance method).

Edge: two stocks whose prices moved together for a year tend to come back together after they
drift apart (Gatev, Goetzmann and Rouwenhorst 2006). It is paid for providing liquidity to whoever
pushed one of them. The same paper and later work (Do and Faff 2010) found the profits shrank a lot
after the early 2000s, and that waiting one day to trade cuts them sharply.

Rules (each month a new group of pairs starts; 6 groups run at once, each gets 1/6 of the money):
  formation: the last 252 trading days. Universe = the N S&P 500 members (as they were then) with
  the most dollar volume and a full year of prices. Prices are scaled to 1 at the start; the pairs
  with the smallest sum of squared differences are picked (each stock in one pair at most).
  trading: the next 126 days. When a pair's gap (scaled price difference) closes beyond k standard
  deviations of its formation gap, buy the cheap one and short the dear one (half the pair's money
  each) at the NEXT day's open; close at the next open after the gap crosses zero, at the end of the
  126 days, or when a leg is delisted (at its last close). A pair can reopen.
  Money in a pair that is not open earns nothing (committed capital, as in the paper).
  Costs 0.05% a side per leg, short borrow 0.5% a year.

Data: Alpaca daily bars, point in time S&P 500 membership (delisted stocks included).

Writes results/lab15_pairs.md and results/daily_lab15_pairs.csv.
"""

import json
import os
import sys
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import research_common as R  # noqa: E402
from lab4 import sp500_members  # noqa: E402

COST = 0.0005
BORROW = 0.005 / 252
FORM, TRADE = 252, 126
PRESET = {"universe": 200, "pairs": 20, "k": 2.0, "delay": 1}       # fixed before any run


def pick_pairs(c_form, n_pairs):
    """c_form: formation closes (days x stocks), no gaps. Returns [(a, b, sigma)] by smallest SSD."""
    p = c_form / c_form[0]
    sq = (p ** 2).sum(axis=0)
    ssd = sq[:, None] + sq[None, :] - 2 * p.T @ p
    np.fill_diagonal(ssd, np.inf)
    iu = np.triu_indices(len(sq), 1)
    vals = ssd[iu]
    order = np.argsort(vals)
    used, out = set(), []
    for k in order:
        a, b = iu[0][k], iu[1][k]
        if a in used or b in used:
            continue
        sd = np.std(p[:, a] - p[:, b])
        if sd <= 0:
            continue
        used.update((a, b))
        out.append((a, b, sd))
        if len(out) >= n_pairs:
            break
    return out


def cohort(o, c, start, cols, n_pairs, k, delay, stop=None):
    """One group: formation [start-FORM, start), trading [start, start+TRADE). Returns daily returns
    (length TRADE, on the group's own money) and trades."""
    n = c.shape[0]
    end = min(start + TRADE, n)
    cf = c[start - FORM:start][:, cols]
    pairs = pick_pairs(cf, n_pairs)
    ret = np.zeros(end - start)
    trades = []
    base = c[start - FORM, cols]
    for a_, b_, sd in pairs:
        ja, jb = cols[a_], cols[b_]
        pa0, pb0 = base[a_], base[b_]
        pos = 0                     # +1: long a short b; -1: short a long b
        pend = None                 # pending action at next open: ('open', side) or ('close',)
        ea = eb = 0.0               # entry prices
        ent_t = start
        blocked = False             # after a stop, wait until the gap is back inside k before reopening
        la = lb = 0.0               # last marks
        for t in range(start, end):
            r = 0.0
            ca, cb, oa, ob = c[t, ja], c[t, jb], o[t, ja], o[t, jb]
            gone = np.isnan(ca) or np.isnan(cb)
            # actions decided yesterday happen at today's open (delay 1)
            if pend is not None and not gone and oa > 0 and ob > 0:
                if pend[0] == "close" and pos != 0:
                    r += 0.5 * pos * ((oa / la - 1) - (ob / lb - 1)) - 2 * 0.5 * COST
                    trades.append((ja, jb, ent_t, t, 0.5 * pos * ((oa / ea - 1) - (ob / eb - 1)) - 2 * COST))
                    pos, la, lb = 0, oa, ob
                elif pend[0] == "open" and pos == 0:
                    pos, ea, eb, la, lb, ent_t = pend[1], oa, ob, oa, ob, t
                    r -= 2 * 0.5 * COST
                pend = None
            if pos != 0:
                if gone:                            # a leg disappeared: out at the last marks
                    trades.append((ja, jb, ent_t, t, 0.5 * pos * ((la / ea - 1) - (lb / eb - 1)) - 2 * COST))
                    pos = 0
                    ret[t - start] += r / n_pairs
                    break
                r += 0.5 * pos * ((ca / la - 1) - (cb / lb - 1)) - 0.5 * BORROW
                la, lb = ca, cb
            if gone:
                ret[t - start] += r / n_pairs
                break
            spread = (ca / pa0 - cb / pb0) / sd
            last_day = t == end - 1
            if blocked and abs(spread) < k:
                blocked = False
            if pos == 0 and not blocked and not last_day and t < end - 2:
                if spread > k:
                    want = ("open", -1)
                elif spread < -k:
                    want = ("open", 1)
                else:
                    want = None
                if want is not None:
                    if delay == 0:                  # same close fill (not realistic, for comparison)
                        pos, ea, eb, la, lb, ent_t = want[1], ca, cb, ca, cb, t
                        r -= 2 * 0.5 * COST
                    else:
                        pend = want
            elif pos != 0:
                crossed = (pos == 1 and spread >= 0) or (pos == -1 and spread <= 0)
                stopped = stop is not None and abs(spread) > stop
                if last_day or ((crossed or stopped) and delay == 0):
                    r -= 2 * 0.5 * COST
                    trades.append((ja, jb, ent_t, t, 0.5 * pos * ((ca / ea - 1) - (cb / eb - 1)) - 2 * COST))
                    pos = 0
                elif crossed or stopped:
                    pend = ("close",)
                if stopped:
                    blocked = True
            ret[t - start] += r / n_pairs
    return ret, trades


def simulate(O, C, member, dv, universe, n_pairs, k, delay, stop=None):
    days = C.index
    o, c = O.to_numpy(), C.to_numpy()
    mem = member.to_numpy()
    dvv = dv.to_numpy()
    n = len(days)
    ends = pd.Series(range(n), index=days).groupby([days.year, days.month]).min().to_numpy()  # first day of each month
    total = np.zeros(n)
    trades = []
    groups = 0
    for s in ends:
        if s < FORM or s + 5 >= n:
            continue
        # members at formation end with full prices over the formation year
        okm = mem[s - 1] & ~np.isnan(c[s - FORM:s]).any(axis=0) & (c[s - FORM:s] > 0).all(axis=0)
        cand = np.where(okm)[0]
        if len(cand) < 2 * n_pairs:
            continue
        liq = dvv[s - 1, cand]
        cand = cand[np.argsort(-np.nan_to_num(liq))][:universe]
        r, tr = cohort(o, c, s, list(cand), n_pairs, k, delay, stop)
        total[s:s + len(r)] += r / 6
        trades += tr
        groups += 1
    r = pd.Series(total, index=days)
    tr = pd.DataFrame(trades, columns=["a", "b", "entry", "exit", "ret"])
    return r, tr, groups


def main():
    from data import Data
    D = Data()
    t0 = time.time()
    md = ["# Lab 15: pairs trading, distance method (research only)", "",
          f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC.", "",
          "Rules: " + __doc__.split("Rules")[1].split("Data:")[0].strip().lstrip("(").replace("\n", " "), ""]
    series = {}
    base = D.daily(["SPY"])
    spy = base["SPY"][base["SPY"].index >= "2015-01-01"]
    days = spy.index
    member = sp500_members(days)
    daily = D.daily(sorted(member.columns))
    have = [s for s in member.columns if s in daily and len(daily[s]) > 20]
    C = pd.DataFrame({s: daily[s]["c"] for s in have}).reindex(days).astype(float)
    O = pd.DataFrame({s: daily[s]["o"] for s in have}).reindex(days).astype(float)
    V = pd.DataFrame({s: daily[s]["v"] for s in have}).reindex(days).astype(float)
    member = member.reindex(columns=have, fill_value=False).astype(bool)
    dv = (C * V).rolling(60, min_periods=40).mean()
    spy_r = spy["c"].pct_change().fillna(0)
    print(f"prices for {len(have)}; {time.time()-t0:.0f}s", flush=True)
    start = "2016-02-01"

    P = PRESET
    r0, tr0, g = simulate(O, C, member, dv, P["universe"], P["pairs"], P["k"], P["delay"])
    r0 = r0[r0.index >= start]
    md += ["## Results", "", f"From {start} ({g} monthly groups). Exposure = share of days with any pair open.", ""] + R.HEAD
    md.append(R.row(f"pairs preset {json.dumps(P)}", r0, tr0))
    variants = {}
    for lab, args in (("same, trading at the signal close (unrealistic, shows the delay cost)", (200, 20, 2.0, 0)),
                      ("100 most traded, 20 pairs", (100, 20, 2.0, 1)),
                      ("200 most traded, 10 pairs", (200, 10, 2.0, 1)),
                      ("open at 1.5 sd", (200, 20, 1.5, 1)),
                      ("open at 2.5 sd", (200, 20, 2.5, 1)),
                      ("all members (up to 500), 20 pairs", (500, 20, 2.0, 1))):
        r, tr, _ = simulate(O, C, member, dv, *args)
        r = r[r.index >= start]
        variants[lab] = r
        md.append(R.row(lab, r, tr))
    rs, trs, _ = simulate(O, C, member, dv, 200, 20, 2.0, 1, stop=4.0)
    md.append(R.row("preset with a stop at 4 sd", rs[rs.index >= start], trs))
    md.append(R.row("SPY buy and hold", spy_r[spy_r.index >= start]))
    md.append("")
    if len(tr0):
        held = (tr0["exit"] - tr0["entry"])
        md += [f"Preset trades: average {tr0['ret'].mean()*100:+.2f}% per pair trade after costs, median hold "
               f"{held.median():.0f} days, {(tr0['ret'] < -0.10).mean():.1%} of trades lost more than 10%.", ""]
    grid = {}
    for uni in (100, 200):
        for npair in (10, 20):
            for k in (1.5, 2.0, 2.5):
                r, _, _ = simulate(O, C, member, dv, uni, npair, k, 1)
                grid[f"u{uni} p{npair} k{k}"] = r[r.index >= start]
    spy_sh = R.full_stats(spy_r[spy_r.index >= start])["sharpe"]
    wf, picks = R.walk_forward(grid, 2020, look=3)
    md += ["## Robustness", "", "Grid (all with next open trading): " + R.grid_summary(grid, spy_sh), ""]
    md += R.HEAD + [R.row("walk forward (2020 on)", wf), R.row("preset, same years", r0[r0.index >= "2020-01-01"]),
                    R.row("SPY, same years", spy_r[spy_r.index >= "2020-01-01"]), ""]
    md += ["Walk forward picks: " + ", ".join(f"{y}: {p}" for y, p in picks.items()), ""]
    md += ["Luck checks on the preset: " + R.luck_line(r0, R.TRIALS_BEFORE + 250 + len(grid)), ""]
    md += ["## Market conditions", ""]
    R.episodes_table({"pairs preset": r0, "SPY": spy_r[spy_r.index >= start]}, md)
    md += ["Per year, preset: " + R.per_year(r0), ""]
    R.bot_comparison("Pairs preset", r0, md, spy_r)
    series.update({"Pairs preset": r0, "Pairs walk forward": wf, "Pairs at the close (unrealistic)":
                   variants["same, trading at the signal close (unrealistic, shows the delay cost)"]})
    if len(tr0):
        tr0.assign(a=C.columns[tr0["a"]], b=C.columns[tr0["b"]], entry=days[tr0["entry"]], exit=days[tr0["exit"]]).to_csv(
            os.path.join(R.OUT, "trades_lab15_pairs.csv"), index=False, float_format="%.5g")
    R.save("lab15_pairs", md, series)
    print(f"total {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
