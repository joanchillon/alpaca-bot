"""
Lab 13 (research only): sector and industry momentum.

Edge: industries that did best over the last months tend to keep doing better for a while
(Moskowitz and Grinblatt 1999). Proposed reasons: news about an industry spreads slowly, and money
flows into what has worked. Known weak points: sharp reversals at market turns (2009, 2020).

Rules (checked once a month, on the last trading day's close, traded at the next day's open):
  rank the sectors by their return over the last L months (optionally skipping the last month),
  hold the best N equally; filter "abs": a picked sector whose return is below T-bills goes to
  T-bills; filter "spy": everything to T-bills when SPY is below its 10 month average.
Costs per side: sector SPDR ETFs 0.03%, industry ETFs 0.05%, French industry portfolios 0.10%.

Data: Yahoo daily (adjusted) for the ETFs, Kenneth French's industry portfolios (1926 on) as a
long, independent check of the signal. Sector ETFs are a fixed list (no survivorship issue: none
closed); the industry ETF list is today's survivors, flagged as a weakness.

Writes results/lab13_sector.md and results/daily_lab13_sector.csv.
"""

import json
import os
import sys
import time
import traceback

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import research_common as R  # noqa: E402
import research_rotation as Q  # noqa: E402

SECTORS = ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY", "XLRE", "XLC"]
INDUSTRIES = ["SOXX", "IBB", "IGV", "XBI", "XHB", "ITB", "XME", "XOP", "XRT", "KRE", "KBE", "IAI", "ITA",
              "IYT", "XPH", "IHI", "IYZ", "GDX", "PBJ", "FDN", "PHO", "IYR", "OIH", "TAN"]
PRESET = {"L": 6, "skip": 0, "N": 3, "filter": "abs"}            # fixed before any run


def make_target(C, cash_index, L, skip, N, filt, spy=None, tb=None):
    """Returns target_fn(t) for the rotation engine. Uses only closes up to day t."""
    c = C.to_numpy()
    d = 21
    tbc = (1 + tb).cumprod().to_numpy() if tb is not None else None
    spy_c = spy.reindex(C.index).to_numpy() if spy is not None else None
    cols = list(C.columns)

    def fn(t):
        a, b = t - (L + skip) * d, t - skip * d
        if a < 0:
            return {}
        past = c[a]
        now = c[b]
        mom = np.where((past > 0) & (now > 0), now / past - 1, np.nan)
        # need a full lookback of real prices (new ETFs join once they have it)
        ok = ~np.isnan(mom)
        if ok.sum() < N:
            return {}
        if filt == "spy" and spy_c is not None and t >= 210:
            if spy_c[t] < np.nanmean(spy_c[t - 209:t + 1]):
                return {}
        order = np.argsort(-np.where(ok, mom, -np.inf))[:N]
        out = {}
        bill = tbc[b] / tbc[a] - 1 if tbc is not None else 0.0
        for j in order:
            if filt == "abs" and mom[j] <= bill:
                continue
            out[cols[j]] = 1.0 / N
        return out
    return fn


def equal_all(C):
    c = C.to_numpy()
    cols = list(C.columns)

    def fn(t):
        ok = [cols[j] for j in range(len(cols)) if c[t, j] > 0 and t >= 130 and c[t - 126, j] > 0]
        return {s: 1 / len(ok) for s in ok} if ok else {}
    return fn


def exposure(W, cash_syms=()):
    w = W.drop(columns=[s for s in cash_syms if s in W], errors="ignore")
    return float((w.abs().sum(axis=1) > 0.01).mean())


def study(md, series, label, O, C, cost, tb, spy, start, wf_from, preset_name, trials_so_far):
    """Preset, controls, grid, walk forward and episodes for one universe."""
    md += [f"## {label}", "", f"From {start}. {C.shape[1]} assets: {', '.join(C.columns)}.", ""] + R.HEAD
    res = {}
    r0, W0, t0 = Q.run(O, C, make_target(C, None, PRESET["L"], PRESET["skip"], PRESET["N"], PRESET["filter"], spy, tb), cost, tb)
    r0 = r0[r0.index >= start]
    md.append(R.row(f"{preset_name} preset {json.dumps(PRESET)}", r0, t0[C.index[t0['exit']] >= start] if len(t0) else t0, exposure(W0[W0.index >= start])))
    rn, Wn, tn = Q.run(O, C, make_target(C, None, PRESET["L"], PRESET["skip"], PRESET["N"], "none", spy, tb), cost, tb)
    rn = rn[rn.index >= start]
    md.append(R.row("same, no filter", rn, tn, exposure(Wn[Wn.index >= start])))
    re_, We, te = Q.run(O, C, equal_all(C), cost, tb)
    re_ = re_[re_.index >= start]
    md.append(R.row("control: all sectors equal weight, monthly", re_, te))
    spy_r = spy.pct_change().reindex(r0.index).fillna(0)
    md.append(R.row("SPY buy and hold", spy_r))
    md.append("")
    md += [f"Preset minus the equal weight control: {(R.full_stats(r0)['cagr'] - R.full_stats(re_)['cagr'])*100:+.1f} "
           f"points a year; the momentum pick alone (no filter) minus control: "
           f"{(R.full_stats(rn)['cagr'] - R.full_stats(re_)['cagr'])*100:+.1f} points a year.", ""]
    grid = {}
    for L in (1, 3, 6, 9, 12):
        for skip in (0, 1):
            for N in (2, 3, 4):
                for filt in ("none", "abs", "spy"):
                    if L == 1 and skip == 1:
                        continue
                    r, _, _ = Q.run(O, C, make_target(C, None, L, skip, N, filt, spy, tb), cost, tb)
                    grid[f"L{L} s{skip} N{N} {filt}"] = r[r.index >= start]
    spy_sh = R.full_stats(spy_r)["sharpe"]
    wf, picks = R.walk_forward(grid, wf_from, look=3)
    md += ["Grid: " + R.grid_summary(grid, spy_sh), ""]
    tab = pd.DataFrame({L: {N: R.full_stats(grid[f"L{L} s0 N{N} abs"])["sharpe"] for N in (2, 3, 4)} for L in (1, 3, 6, 9, 12)})
    tab.index.name = "best N \\ lookback months (abs filter)"
    md += ["Sharpe by lookback and number held:", "", R.to_md(tab.round(2)), ""]
    tab2 = pd.DataFrame({L: {N: R.full_stats(grid[f"L{L} s0 N{N} none"])["sharpe"] for N in (2, 3, 4)} for L in (1, 3, 6, 9, 12)})
    tab2.index.name = "best N \\ lookback months (no filter)"
    md += [R.to_md(tab2.round(2)), ""]
    md += R.HEAD + [R.row(f"walk forward ({wf_from} on, best of previous 3 years)", wf),
                    R.row("preset, same years", r0[r0.index >= str(wf_from)]),
                    R.row("equal weight control, same years", re_[re_.index >= str(wf_from)]),
                    R.row("SPY, same years", spy_r[spy_r.index >= str(wf_from)]), ""]
    md += ["Walk forward picks: " + ", ".join(f"{y}: {p}" for y, p in picks.items()), ""]
    md += ["Luck checks on the preset: " + R.luck_line(r0, trials_so_far + len(grid)), ""]
    half = r0.index[len(r0) // 2]
    md += [f"First half (to {half:%Y}): Sharpe {R.full_stats(r0[r0.index < half])['sharpe']:.2f}, momentum pick minus control "
           f"{(R.full_stats(rn[rn.index < half])['cagr'] - R.full_stats(re_[re_.index < half])['cagr'])*100:+.1f} pts/yr; "
           f"second half: Sharpe {R.full_stats(r0[r0.index >= half])['sharpe']:.2f}, "
           f"{(R.full_stats(rn[rn.index >= half])['cagr'] - R.full_stats(re_[re_.index >= half])['cagr'])*100:+.1f} pts/yr.", ""]
    R.episodes_table({f"{preset_name} preset": r0, "no filter": rn, "equal weight": re_, "SPY": spy_r}, md)
    md += ["Per year, preset: " + R.per_year(r0), ""]
    series[f"{preset_name} preset"] = r0
    series[f"{preset_name} walk forward"] = wf
    series[f"{preset_name} equal weight control"] = re_
    res.update(preset=r0, wf=wf, control=re_, nofilter=rn, grid=grid, trades=t0)
    return res


def french_study(md, series, name, label, trials):
    """Same rules on Ken French's industry portfolios since 1927 (one day trading delay, 0.10% a side)."""
    df = Q.french(name)
    df = df.dropna(axis=1, thresh=int(len(df) * 0.9))
    C = (1 + df.fillna(0)).cumprod()
    O = C.copy()                    # trading at the 'open' = the next day's close: a one day delay
    ff = Q.french("F-F_Research_Data_Factors_daily")
    tb = ff["RF"].reindex(C.index).fillna(0)
    mkt = (1 + (ff["Mkt-RF"] + ff["RF"]).reindex(C.index).fillna(0)).cumprod()
    md += [f"## {label}", "", f"{C.shape[1]} industries, {C.index[0]:%Y} to {C.index[-1]:%Y}. "
           "Market = all US stocks (French). 0.10% a side.", ""] + R.HEAD
    out = {}
    for L, skip, N, filt in ((6, 0, 3, "abs"), (6, 0, 3, "none"), (12, 1, 3, "none"), (3, 0, 3, "none"), (1, 0, 3, "none")):
        n = max(3, round(N * C.shape[1] / 11))      # same share of the universe as 3 of 11 sectors
        r, W, tr = Q.run(O, C, make_target(C, None, L, skip, n, filt, None, tb), 0.001, tb)
        r = r[r.index >= "1928-01-01"]
        k = f"L{L} s{skip} top {n} {filt}"
        md.append(R.row(k, r, tr, exposure(W)))
        out[k] = r
    re_, _, _ = Q.run(O, C, equal_all(C), 0.001, tb)
    re_ = re_[re_.index >= "1928-01-01"]
    md.append(R.row("control: all industries equal weight", re_))
    mk = mkt.pct_change().reindex(re_.index).fillna(0)
    md.append(R.row("US market", mk))
    md.append("")
    md += ["Momentum pick minus equal weight, by decade (6 month lookback, no filter, points a year):", ""]
    key = [k for k in out if k.startswith("L6 s0") and k.endswith("none")][0]
    x = out[key]
    dec = []
    for d0 in range(1930, 2030, 10):
        a = x[(x.index.year >= d0) & (x.index.year < d0 + 10)]
        b = re_[(re_.index.year >= d0) & (re_.index.year < d0 + 10)]
        if len(a) > 500:
            dec.append(f"{d0}s {(R.full_stats(a)['cagr'] - R.full_stats(b)['cagr'])*100:+.1f}")
    md += [", ".join(dec), ""]
    series[f"French {name} L6 top3 abs"] = out[[k for k in out if k.startswith("L6 s0") and k.endswith("abs")][0]]
    return out, re_


def main():
    t0 = time.time()
    md = ["# Lab 13: sector and industry momentum (research only)", "",
          f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC.", "",
          "Rules: " + __doc__.split("Rules")[1].split("Data:")[0].strip().lstrip("(").replace("\n", " "), ""]
    series = {}
    O, C = Q.panel(SECTORS + ["SPY"])
    spy = C["SPY"]
    tb = Q.tbill_daily(C.index)
    Os, Cs = O[[s for s in SECTORS if s in C]], C[[s for s in SECTORS if s in C]]
    res_sec = study(md, series, "A. Sector ETFs (SPDR, 1999 on)", Os, Cs, 0.0003, tb, spy, "2000-01-01", 2003,
                    "Sector momentum", R.TRIALS_BEFORE)
    try:
        Oi, Ci = Q.panel(INDUSTRIES)
        Oi, Ci = Oi.reindex(C.index), Ci.reindex(C.index)
        res_ind = study(md, series, "B. Industry ETFs (2007 on; today's surviving funds, so a bit flattered)", Oi, Ci,
                        0.0005, tb, spy, "2007-06-01", 2010, "Industry momentum", R.TRIALS_BEFORE + 90)
    except Exception:
        traceback.print_exc()
        res_ind = None
    for name, label in (("12_Industry_Portfolios_daily", "C. French 12 industries since 1926 (independent long check)"),
                        ("49_Industry_Portfolios_daily", "D. French 49 industries since 1926")):
        try:
            french_study(md, series, name, label, R.TRIALS_BEFORE)
        except Exception:
            traceback.print_exc()
            md += [f"## {label}", "", "Download failed.", ""]
    spy_r = spy.pct_change()
    R.bot_comparison("Sector momentum preset", res_sec["preset"], md, spy_r)
    if res_ind is not None:
        R.bot_comparison("Industry momentum preset", res_ind["preset"], md, spy_r)
    tr = res_sec["trades"]
    if len(tr):
        tr.assign(entry=C.index[tr["entry"]], exit=C.index[tr["exit"]]).to_csv(
            os.path.join(R.OUT, "trades_lab13_sector.csv"), index=False, float_format="%.5g")
    R.save("lab13_sector", md, series)
    print(f"total {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
