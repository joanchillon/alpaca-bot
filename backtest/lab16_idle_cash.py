"""
Lab 16 (research only): what stands behind the whole bot's 12.9%, and trend plus crisis rule hybrids
for the idle cash.

A. Rebuilds the lab 4 "everything together" series from its parts and checks it matches the saved
   one, then shows each part's share, the Sharpe on trading days only, and a version closer to the
   live rules (overnight with the SPY filter and close position sizing; crisis rule on idle cash).
B. Idle cash rules, all decided at the month end close and traded at the next open, 0.03% a side,
   unused money in T-bills (13 week yield). Chosen before running, no tuning:
   R0 T-bills only
   R1 crisis rule (live): TLT, IEF, GLD, UUP, SH, DBC; each with a 126 day return above T-bills
      gets 1/6; the rest T-bills.
   R2 trend (lab 14 preset): 10 ETFs, 12 month return above T-bills, inverse volatility, long only.
   R3 half R1, half R2.
   R4 wider crisis rule: R1's six plus SPY, EFA, EEM, IWM, VNQ, 1/11 each when above T-bills over
      126 days; the five stock ETFs only while SPY is above its 200 day average.
   R5 switch: R2 while SPY is above its 200 day average at the month end, else R1.
   Pass mark (set before running): in every crash episode no more than 2 points worse than R1,
   worst drop no more than 2 points worse than R1, and a higher return than R1 overall.

Writes results/lab16_idle_cash.md and results/daily_lab16_idle_cash.csv.
"""

import os
import sys
import time
import traceback

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import engine as E  # noqa: E402
import research_common as R  # noqa: E402
import research_rotation as Q  # noqa: E402
import lab14_tsmom as T  # noqa: E402
import universes as U  # noqa: E402
from lab4 import long_daily  # noqa: E402

CRISIS = ["TLT", "IEF", "GLD", "UUP", "SH", "DBC"]
RISK = ["SPY", "EFA", "EEM", "IWM", "VNQ"]
SHARES = {"Daily dips": 0.14, "Swing": 0.19, "Calm after the storm": 0.03, "Options wheel (model)": 0.10,
          "QQQ momentum": 0.15, "Crypto trend + crash buying": 0.10, "Pension month end": 0.12, "IBS (SPY)": 0.10}
IDLE = 0.17 * 0.5 + 0.19 * 0.4 + 0.15 * 0.5          # same idle share as lab 4 (about 24%)
CRASH = {k: v for k, v in R.EPISODES.items() if k not in ("2020 rebound", "2023/24 bull")}


def load(f, col):
    x = pd.read_csv(os.path.join(R.OUT, f), index_col=0, parse_dates=True)[col]
    return x[x.index >= "2016-01-01"]


def crypto_series(days):
    """Same as lab 4: Turtle style trend on BTC, ETH, SOL plus crash buying, weekends folded into Monday."""
    from data import Data
    D = Data()
    hourly = D.crypto_hourly(U.CRYPTO)
    cr, _ = E.crypto(hourly, {"tf": "1D", "rule": "donchian", "entry": 20, "exit": 10})
    crash = pd.Series(0.0, index=cr.index)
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
            d = c.index[k + 48].normalize()
            if d in crash.index:
                crash[d] += (c.iloc[k + 48] / o.iloc[k + 1] - 1 - 0.006) / 3
    cr = cr.add(crash, fill_value=0)
    nxt = days[np.minimum(days.searchsorted(cr.index), len(days) - 1)]
    cr = (1 + cr).groupby(nxt).prod() - 1
    return cr[cr.index >= "2016-01-01"]


def overnight_live(days):
    """Overnight as live: QQQ and IWM, only while SPY is above its 200 day average, full size after a close
    in the bottom 25% of the day's range, half size otherwise (lab 6b). Return on its own money."""
    LH = {s: long_daily(s) for s in ("SPY", "QQQ", "IWM")}
    sp = LH["SPY"]["c"]
    up = sp > sp.rolling(200).mean()
    parts = []
    for sym in ("QQQ", "IWM"):
        df = LH[sym]
        pos = (df["c"] - df["l"]) / (df["h"] - df["l"]).replace(0, np.nan)
        w = pd.Series(np.where(pos < 0.25, 1.0, 0.5), index=df.index).where(up.reindex(df.index).fillna(False), 0.0)
        on = df["o"].shift(-1) / df["c"] - 1 - 2 * 0.00005
        parts.append((w * on).shift(1).rename(sym))
    r = pd.concat(parts, axis=1).fillna(0)
    return r.reindex(days).fillna(0)


def trading_days_stats(x):
    x = x[x.index.dayofweek < 5]
    return R.full_stats(x)


def main():
    t0 = time.time()
    md = ["# Lab 16: the 12.9% in detail, and idle cash hybrids (research only)", "",
          f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC.", ""]
    series = {}
    saved = load("daily_lab4.csv", "ALL together")
    days = saved.index[saved.index.dayofweek < 5]

    # =============================================================== A. the 12.9%
    parts = {
        "Daily dips": load("daily_lab4.csv", "Daily dips | 100 most traded S&P members at the time"),
        "Swing": load("daily_lab4.csv", "Swing live rules | 100 most traded"),
        "IBS (SPY)": load("daily_lab9.csv", "IBS mean reversion (SPY)"),
        "Calm after the storm": load("daily_lab.csv", "08 calm after the storm"),
        "QQQ momentum": load("daily_intraday.csv", "noise_qqq_longshort"),
        "Options wheel (model)": load("daily_wheel.csv", "bot_iv110"),
        "Pension month end": load("daily_lab4.csv", "long | Pension month end (SPY vs TLT)"),
    }
    try:
        parts["Crypto trend + crash buying"] = crypto_series(load("daily_lab4.csv", "Daily dips | 100 most traded S&P members at the time").dropna().index)
    except Exception:
        traceback.print_exc()
    df = pd.DataFrame(parts).fillna(0)
    df = df[df.index >= "2016-01-01"]
    total = sum(df[k] * SHARES[k] for k in parts)
    ov_old = {c: load("daily_lab2.csv", c) for c in ("QQQ every night (baseline)", "IWM every night (baseline)")}
    for c, s in ov_old.items():
        total = total + 0.125 * s.reindex(total.index).fillna(0)
    bil = long_daily("BIL")["c"].pct_change().reindex(total.index).fillna(0)
    total = total + IDLE * bil
    both = pd.concat([total, saved], axis=1, keys=["rebuilt", "saved"]).fillna(0)
    diff = (both["rebuilt"] - both["saved"]).abs().max()
    m_all = R.full_stats(saved.fillna(0))
    m_rb = trading_days_stats(total)
    gap = (both["rebuilt"] - both["saved"])
    md_rebuild = [f"Rebuilt today: CAGR {m_rb['cagr']*100:.1f}%, Sharpe {m_rb['sharpe']:.2f} (trading days), worst drop "
                  f"{m_rb['dd']*100:.1f}%. Days before 2021 (no crypto) differ by at most {gap[gap.index < '2021-01-01'].abs().max():.1e}; "
                  f"from 2021 by up to {gap[gap.index >= '2021-01-01'].abs().max():.1e}, so any difference is in the crypto part "
                  "(recomputed from today's crypto data).", ""]
    if "Crypto trend + crash buying" in parts:
        cy = parts["Crypto trend + crash buying"]
        series["crypto part (rebuilt)"] = cy
        md_rebuild += ["Crypto part per year, rebuilt: " + R.per_year(cy[cy.index >= "2021-01-01"]), ""]
    series["Bot rebuilt today"] = total
    m_td = trading_days_stats(saved.fillna(0))
    md += ["## A. Where the 12.9% comes from", "",
           f"Rebuilt from its parts: largest daily difference from the saved lab 4 series {diff:.2e} "
           f"({'matches' if diff < 1e-4 else 'does not match exactly'}).", ""] + md_rebuild + [
           f"Saved series, 2016-01 to {saved.index[-1]:%Y-%m}: CAGR {m_all['cagr']*100:.1f}%, worst drop {m_all['dd']*100:.1f}%. "
           f"Sharpe as printed in lab 4: {m_all['sharpe']:.2f}. That figure is too low: the series has "
           f"{(saved.index.dayofweek >= 5).sum()} weekend rows that are all zero (they come from crypto ideas stored in the "
           f"same file), which dilute the daily average. On trading days only: Sharpe {m_td['sharpe']:.2f}, same CAGR and drop. "
           "The 1.45 in the strategy research report is this trading day figure, measured on slightly different days.", "",
           "| part | money share | CAGR on its own money | Sharpe | worst drop | approx. points of the bot's yearly return |",
           "|---|---|---|---|---|---|"]
    contrib = {}
    for k in parts:
        x = df[k][df.index.dayofweek < 5]
        m = R.full_stats(x)
        contrib[k] = SHARES[k] * x.mean() * 252
        md.append(f"| {k} | {SHARES[k]:.0%} | {m['cagr']*100:.1f}% | {m['sharpe']:.2f} | {m['dd']*100:.1f}% | {contrib[k]*100:.1f} |")
    for c, s in ov_old.items():
        x = s.reindex(days).fillna(0)
        m = R.full_stats(x)
        md.append(f"| Overnight {c.split()[0]} (every night, day trading money) | 12.5% | {m['cagr']*100:.1f}% | {m['sharpe']:.2f} | "
                  f"{m['dd']*100:.1f}% | {0.125 * x.mean() * 252 * 100:.1f} |")
    md.append(f"| Idle cash in T-bills (BIL) | {IDLE:.0%} | {R.full_stats(bil[bil.index.dayofweek < 5])['cagr']*100:.1f}% | | | "
              f"{IDLE * bil.mean() * 252 * 100:.1f} |")
    md += ["", "Points are simple (average daily return x 252 x share); they add up to a bit more than the CAGR because "
           "compounding and volatility take some away. Crypto is in from 2021 only (zero before).", "",
           "Per year: " + R.per_year(saved[saved.index.dayofweek < 5].fillna(0)), "",
           "Correlation between the parts (trading days):", "", R.to_md(df[df.index.dayofweek < 5].corr().round(2)), ""]
    md += ["What this number does NOT include or assumes:", "",
           "* No day trading results (its 10% earns nothing here; only its overnight use counts).",
           "* Overnight every night at 12.5% each in QQQ and IWM, with no SPY filter (live now has the filter and half "
           "size after strong closes).",
           "* Idle cash in plain T-bills (live now runs the crisis rule on it).",
           "* Daily dips and swing signal and fill at the close (live decides at 15:25: lab 11 found about 0.9 and 0.7 points "
           "a year less on those sleeves), and dips without the 'SPY 12% above its average' filter.",
           "* The options wheel is a model (Black Scholes, implied vol 1.1x realised, half the spread paid each way). "
           "Real 2024 to 2026 put prices earned about 20% less than the model (lab 4 section 5).",
           "* Sleeves are rebalanced to their shares every day; the real bot lets them drift.", ""]

    # ---- closer to the live rules
    ov_live = overnight_live(total.index)
    live_like = total.copy()
    for c, s in ov_old.items():
        live_like = live_like - 0.125 * s.reindex(total.index).fillna(0)
    for sym in ("QQQ", "IWM"):
        live_like = live_like + 0.125 * ov_live[sym]
    series["Bot as lab 4 (12.9%)"] = saved.fillna(0)
    series["Bot, live overnight rules"] = live_like

    # =============================================================== B. idle cash rules
    O, C = Q.panel(sorted(set(CRISIS + RISK + T.ASSETS)))
    O, C = O[O.index >= "2002-01-01"], C[C.index >= "2002-01-01"]
    tb = Q.tbill_daily(C.index)
    tbc = (1 + tb).cumprod().to_numpy()
    c = C.to_numpy()
    cols = list(C.columns)
    spy = C["SPY"].to_numpy()

    def above_bill(t, j, look=126):
        a = t - look
        return a >= 0 and c[a, j] > 0 and c[t, j] > 0 and c[t, j] / c[a, j] - 1 > tbc[t] / tbc[a] - 1

    def spy_up(t):
        return t >= 200 and spy[t] > np.nanmean(spy[t - 199:t + 1])

    def crisis_fn(t):
        return {cols[j]: 1 / len(CRISIS) for j in range(len(cols)) if cols[j] in CRISIS and above_bill(t, j)}

    def wide_fn(t):
        out = {}
        for j, s in enumerate(cols):
            if s in CRISIS and above_bill(t, j):
                out[s] = 1 / 11
            elif s in RISK and above_bill(t, j) and spy_up(t):
                out[s] = 1 / 11
        return out

    Ct = C[T.ASSETS]
    trend_t = T.make_target(Ct, tb, 12, "invvol", "long", 1.0)

    def switch_fn(t):
        return trend_t(t) if spy_up(t) else crisis_fn(t)

    def run(fn, CC=C, OO=O):
        r, W, tr = Q.run(OO, CC, fn, 0.0003, tb)
        return r, W

    start = "2007-06-01"
    rules = {}
    rules["R0 T-bills"] = tb
    rules["R1 crisis rule (live)"], W1 = run(crisis_fn)
    rules["R2 trend (lab 14 preset)"], W2 = run(trend_t, Ct, O[T.ASSETS])
    rules["R3 half crisis, half trend"] = 0.5 * rules["R1 crisis rule (live)"] + 0.5 * rules["R2 trend (lab 14 preset)"]
    rules["R4 wider crisis rule"], W4 = run(wide_fn)
    rules["R5 switch on SPY 200 day"], W5 = run(switch_fn)
    rules = {k: v[v.index >= start] for k, v in rules.items()}
    spy_r = C["SPY"].pct_change().reindex(rules["R1 crisis rule (live)"].index).fillna(0)
    md += ["## B. Idle cash rules on their own (2007-06 on)", "",
           __doc__.split("B. ")[1].split("Writes")[0].strip(), ""] + R.HEAD
    for k, v in rules.items():
        md.append(R.row(k, v))
    md.append(R.row("SPY (for scale)", spy_r))
    md.append("")
    ex = {k: (v - rules["R0 T-bills"].reindex(v.index).fillna(0)) for k, v in rules.items()}
    md += ["Sharpe over T-bills (fairer for rules that sit in cash): " +
           ", ".join(f"{k.split()[0]} {x.mean() / x.std() * np.sqrt(252):.2f}" for k, x in ex.items() if x.std() > 0) + ".", ""]
    md += ["Crash protection, return in each episode:", ""]
    R.episodes_table({**rules, "SPY": spy_r}, md)
    # pass mark
    base = rules["R1 crisis rule (live)"]
    mb = R.full_stats(base)
    md += ["Pass mark check against R1:", "", "| rule | higher return | worst drop within 2 pts | every crash within 2 pts | worst crash gap | verdict |",
           "|---|---|---|---|---|---|"]
    verdicts = {}
    for k, v in rules.items():
        if k.startswith(("R0", "R1")):
            continue
        m = R.full_stats(v)
        gaps = []
        for a, b in CRASH.values():
            x = v[(v.index >= a) & (v.index <= b)]
            y = base[(base.index >= a) & (base.index <= b)]
            if len(x) > 5:
                gaps.append(((1 + x).prod() - 1) - ((1 + y).prod() - 1))
        ok1, ok2, ok3 = m["cagr"] > mb["cagr"], m["dd"] >= mb["dd"] - 0.02, min(gaps) >= -0.02
        verdicts[k] = ok1 and ok2 and ok3
        md.append(f"| {k} | {'yes' if ok1 else 'no'} ({m['cagr']*100:.1f}% vs {mb['cagr']*100:.1f}%) | {'yes' if ok2 else 'no'} | "
                  f"{'yes' if ok3 else 'no'} | {min(gaps)*100:+.1f} pts | {'PASS' if verdicts[k] else 'fail'} |")
    md.append("")
    # down days
    dd_days = spy_r < spy_r.quantile(0.05)
    md += ["Average return on SPY's worst 5% of days: " +
           ", ".join(f"{k.split()[0]} {v.reindex(spy_r.index)[dd_days].mean()*100:+.2f}%" for k, v in rules.items()) + ".", ""]
    md += ["Average share invested (not in T-bills): " + ", ".join(
        f"{n} {float(W[W.index >= start].clip(lower=0).sum(axis=1).mean()):.0%}" for n, W in
        (("R1", W1), ("R2", W2), ("R4", W4), ("R5", W5))) + ".", ""]
    half = base.index[len(base) // 2]
    md += ["Two halves (Sharpe, CAGR): " + "; ".join(
        f"{k.split()[0]} {R.full_stats(v[v.index < half])['sharpe']:.2f}/{R.full_stats(v[v.index < half])['cagr']*100:.1f}% then "
        f"{R.full_stats(v[v.index >= half])['sharpe']:.2f}/{R.full_stats(v[v.index >= half])['cagr']*100:.1f}%"
        for k, v in rules.items()) + f" (split at {half:%Y-%m}).", ""]

    # =============================================================== C. inside the whole bot
    md += ["## C. Inside the whole bot (2016 on, trading days)", "",
           f"The bot's idle cash (about {IDLE:.0%} of the account, as in lab 4) runs each rule instead of BIL. "
           "Both bot versions shown: as lab 4, and with the live overnight rules.", "",
           "| bot version | idle cash rule | CAGR | Sharpe | worst drop | 2018 Q4 | 2020 Covid | 2022 bear | 2025 tariff drop |",
           "|---|---|---|---|---|---|---|---|---|"]
    out_bot = {}
    for bname, b in (("as lab 4", saved.fillna(0)), ("live overnight rules", live_like)):
        b = b[b.index.dayofweek < 5]
        for k, v in rules.items():
            x = b - IDLE * bil.reindex(b.index).fillna(0) + IDLE * v.reindex(b.index).fillna(0)
            m = R.full_stats(x)
            eps = []
            for ep in ("2018 Q4", "2020 Covid", "2022 bear", "2025 tariff drop"):
                a, z = R.EPISODES[ep]
                y = x[(x.index >= a) & (x.index <= z)]
                eps.append(f"{((1 + y).prod() - 1)*100:+.1f}%")
            md.append(f"| {bname} | {k} | {m['cagr']*100:.1f}% | {m['sharpe']:.2f} | {m['dd']*100:.1f}% | " + " | ".join(eps) + " |")
            out_bot[(bname, k)] = x
        md.append("| | | | | | | | | |")
    md.append("")
    series.update({k: v for k, v in rules.items()})
    series["Bot live overnight + crisis rule"] = out_bot[("live overnight rules", "R1 crisis rule (live)")]
    R.save("lab16_idle_cash", md, series)
    print(f"total {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
