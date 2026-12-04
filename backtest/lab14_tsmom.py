"""
Lab 14 (research only): multi asset time series momentum (trend following).

Edge: an asset that went up over the last year tends to keep going up next month, and the same for
down (Moskowitz, Ooi and Pedersen 2012; Hurst, Ooi and Pedersen "A century of evidence on trend
following"). Proposed reasons: slow reaction to news, then herding; hedgers and central banks that
trade against prices. It tends to do well in long crises (2008, 2022) and badly at sharp turns.

Rules (last trading day of each month, traded at the next open):
  signal: an asset's return over the last L months minus T-bills over the same months; positive =
  long, negative = flat (or short in the long short version). "blend" = average of the 1, 3, 6
  and 12 month signals (so the position can be partial).
  size: "equal" 1/N each; "invvol" weights inversely proportional to 3 month volatility, scaled so
  that all assets long would be 100% invested; "vt10" scales the whole book to 10% expected yearly
  volatility (3 month covariance), capped at 100% (or 150%) gross.
  Unused money earns T-bills. Costs 0.03% a side, short borrow 0.5% a year.

Data: Yahoo daily (adjusted) for 10 ETFs; each asset joins once it has a full lookback.

Writes results/lab14_tsmom.md and results/daily_lab14_tsmom.csv.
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
import research_rotation as Q  # noqa: E402

ASSETS = ["SPY", "IWM", "EFA", "EEM", "VNQ", "TLT", "IEF", "GLD", "DBC", "UUP"]
COST = 0.0003
BORROW = 0.005 / 252
PRESET = {"L": 12, "size": "invvol", "side": "long", "cap": 1.0}        # fixed before any run


def make_target(C, tb, L, size, side, cap):
    c = C.to_numpy()
    lr = np.log(C).diff().to_numpy()
    tbc = (1 + tb).cumprod().to_numpy()
    cols = list(C.columns)
    d = 21

    def sig(t, months):
        a = t - months * d
        if a < 0:
            return np.full(len(cols), np.nan)
        m = np.where((c[a] > 0) & (c[t] > 0), c[t] / c[a] - 1, np.nan)
        return m - (tbc[t] / tbc[a] - 1)

    def fn(t):
        if t < 64:
            return {}
        if L == "blend":
            s = np.nanmean(np.vstack([np.sign(sig(t, k)) for k in (1, 3, 6, 12)]), axis=0)
            s = np.where(np.isnan(sig(t, 12)), np.nan, s)           # needs 12 months of data like the rest
        else:
            s = np.sign(sig(t, L))
        ok = ~np.isnan(s)
        if side == "long":
            s = np.where(s > 0, s, 0.0)
        elif side == "always":                                       # control: ignore the trend
            s = np.where(ok, 1.0, np.nan)
        if ok.sum() == 0:
            return {}
        x = lr[t - 62:t + 1]
        vol = np.nanstd(x, axis=0) * np.sqrt(252)
        ok &= vol > 0
        if size == "equal":
            base = np.where(ok, 1.0 / ok.sum(), 0.0)
        else:
            inv = np.where(ok, 1 / np.where(vol > 0, vol, np.nan), 0.0)
            inv = np.nan_to_num(inv)
            base = inv / inv.sum()
        w = np.nan_to_num(base * s)
        if size.startswith("vt"):
            target = int(size[2:]) / 100
            xx = np.nan_to_num(x[:, ok])
            cov = np.cov(xx.T) * 252 if xx.shape[1] > 1 else np.array([[np.var(xx) * 252]])
            wv = w[ok]
            pv = float(np.sqrt(max(wv @ cov @ wv, 1e-12)))
            w = w * (target / pv)
        gross = np.abs(w).sum()
        if gross > cap:
            w = w * cap / gross
        return {cols[j]: float(w[j]) for j in range(len(cols)) if abs(w[j]) > 1e-4}
    return fn


def fixed_mix(C, mix):
    cols = set(C.columns)
    c = C

    def fn(t):
        ok = {s: x for s, x in mix.items() if s in cols and c[s].iloc[t] > 0}
        tot = sum(ok.values())
        return {s: x / tot for s, x in ok.items()} if tot else {}
    return fn


def run(O, C, fn, tb):
    r, W, tr = Q.run(O, C, fn, COST, tb)
    r = r - (-W.clip(upper=0)).sum(axis=1).shift(1).fillna(0) * BORROW
    return r, W, tr


def main():
    t0 = time.time()
    md = ["# Lab 14: multi asset time series momentum (research only)", "",
          f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC.", "",
          "Rules: " + __doc__.split("Rules")[1].split("Data:")[0].strip().lstrip("(").replace("\n", " "), ""]
    series = {}
    O, C = Q.panel(ASSETS)
    O, C = O[O.index >= "2002-01-01"], C[C.index >= "2002-01-01"]
    tb = Q.tbill_daily(C.index)
    start = "2004-01-01"
    first = {s: C[s].first_valid_index() for s in C}
    md += ["Assets and first day: " + ", ".join(f"{s} {d:%Y-%m}" for s, d in first.items()), ""]
    spy_r = C["SPY"].pct_change().fillna(0)

    P = PRESET
    r0, W0, tr0 = run(O, C, make_target(C, tb, P["L"], P["size"], P["side"], P["cap"]), tb)
    r0 = r0[r0.index >= start]
    expo = float((W0[W0.index >= start].abs().sum(axis=1)).mean())
    md += ["## Results", "", f"From {start}. Exposure column = average share of money in the assets (the rest in T-bills).", ""] + R.HEAD
    md.append(R.row(f"TSMOM preset {json.dumps(P)}", r0, tr0[C.index[tr0['exit']] >= start] if len(tr0) else tr0, expo))
    variants = {}
    for lab, args in (("long short, same sizing", (12, "invvol", "ls", 1.0)),
                      ("blend 1/3/6/12, long only", ("blend", "invvol", "long", 1.0)),
                      ("blend, long short", ("blend", "invvol", "ls", 1.0)),
                      ("12 months, vol target 10%, cap 150%", (12, "vt10", "long", 1.5)),
                      ("12 months, equal weight", (12, "equal", "long", 1.0))):
        r, W, tr = run(O, C, make_target(C, tb, *args), tb)
        r = r[r.index >= start]
        variants[lab] = r
        md.append(R.row(lab, r, tr, float(W[W.index >= start].abs().sum(axis=1).mean())))
    ctrl, _, _ = run(O, C, fixed_mix(C, {s: 1 for s in ASSETS}), tb)
    ctrl = ctrl[ctrl.index >= start]
    md.append(R.row("control: all assets equal weight, always held", ctrl))
    inv_all, _, _ = run(O, C, make_target(C, tb, 12, "invvol", "always", 1.0), tb)
    inv_all = inv_all[inv_all.index >= start]
    md.append(R.row("control: inverse volatility, always long (risk parity)", inv_all))
    sf, _, _ = run(O, C, fixed_mix(C, {"SPY": 0.6, "IEF": 0.4}), tb)
    md.append(R.row("60% SPY / 40% IEF", sf[sf.index >= start]))
    md.append(R.row("SPY buy and hold", spy_r[spy_r.index >= start]))
    md.append("")

    grid = {}
    for L in (1, 3, 6, 12, "blend"):
        for size in ("equal", "invvol", "vt10"):
            for side in ("long", "ls"):
                for cap in ((1.0, 1.5) if size == "vt10" else (1.0,)):
                    r, _, _ = run(O, C, make_target(C, tb, L, size, side, cap), tb)
                    grid[f"L{L} {size} {side} cap{cap}"] = r[r.index >= start]
    spy_sh = R.full_stats(spy_r[spy_r.index >= start])["sharpe"]
    wf, picks = R.walk_forward(grid, 2008, look=3)
    md += ["## Robustness", "", "Grid: " + R.grid_summary(grid, spy_sh), ""]
    tab = pd.DataFrame({str(L): {f"{sz} {sd}": R.full_stats(grid[f"L{L} {sz} {sd} cap1.0"])["sharpe"]
                                 for sz in ("equal", "invvol", "vt10") for sd in ("long", "ls")}
                        for L in (1, 3, 6, 12, "blend")})
    tab.index.name = "sizing, side \\ lookback months"
    md += ["Sharpe by setting:", "", R.to_md(tab.round(2)), ""]
    md += R.HEAD + [R.row("walk forward (2008 on, best of previous 3 years)", wf),
                    R.row("preset, same years", r0[r0.index >= "2008-01-01"]),
                    R.row("risk parity control, same years", inv_all[inv_all.index >= "2008-01-01"]),
                    R.row("SPY, same years", spy_r[spy_r.index >= "2008-01-01"]), ""]
    md += ["Walk forward picks: " + ", ".join(f"{y}: {p}" for y, p in picks.items()), ""]
    md += ["Luck checks on the preset: " + R.luck_line(r0, R.TRIALS_BEFORE + 170 + len(grid)), ""]
    half = r0.index[len(r0) // 2]
    md += [f"First half (to {half:%Y}): Sharpe {R.full_stats(r0[r0.index < half])['sharpe']:.2f}; "
           f"second half: {R.full_stats(r0[r0.index >= half])['sharpe']:.2f}.", ""]
    md += ["## Market conditions", ""]
    R.episodes_table({"TSMOM preset": r0, "long short": variants["long short, same sizing"],
                      "risk parity control": inv_all, "60/40": sf[sf.index >= start], "SPY": spy_r[spy_r.index >= start]}, md)
    md += ["Per year, preset: " + R.per_year(r0), ""]
    # overlap with the bot's crisis sleeve (cash sweep), from lab 5
    try:
        cs = pd.read_csv(os.path.join(R.OUT, "daily_lab5.csv"), index_col=0, parse_dates=True)["mom 126d, monthly"]
        both = pd.concat([r0, cs], axis=1).dropna()
        md += [f"Correlation with the bot's crisis sleeve (lab 5, idle cash): {both.iloc[:, 0].corr(both.iloc[:, 1]):+.2f}.", ""]
    except Exception as e:
        print("lab5", e)
    R.bot_comparison("TSMOM preset", r0, md, spy_r)
    R.bot_comparison("TSMOM long short", variants["long short, same sizing"], md, spy_r)
    series.update({"TSMOM preset": r0, "TSMOM walk forward": wf, "TSMOM long short": variants["long short, same sizing"],
                   "risk parity control": inv_all})
    R.save("lab14_tsmom", md, series)
    print(f"total {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
