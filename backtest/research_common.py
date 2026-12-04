"""
Shared tools for the research labs (lab12 to lab15). Research only: nothing here is used by the bot.

Standards (same as lab4): point in time universes, next bar execution, costs per side, walk forward
parameter choice, bootstrap and deflated Sharpe for luck, comparison with SPY and the bot's own
strategies, and the effect of adding the new idea to the whole bot.
"""

import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

from lab4 import bootstrap, deflated_sharpe, long_daily  # noqa: E402,F401  (long_daily used by other labs)

OUT = os.environ.get("BT_OUT", os.path.join(os.path.dirname(HERE), "results"))
TRIALS_BEFORE = 60          # ideas tried in earlier lab rounds

# market episodes used in every lab (start, end inclusive)
EPISODES = {
    "2008 crash": ("2007-10-09", "2009-03-09"),
    "2011 debt scare": ("2011-04-29", "2011-10-03"),
    "2015/16 selloff": ("2015-07-20", "2016-02-11"),
    "2018 Q4": ("2018-09-20", "2018-12-24"),
    "2020 Covid": ("2020-02-19", "2020-03-23"),
    "2020 rebound": ("2020-03-24", "2020-08-31"),
    "2022 bear": ("2022-01-03", "2022-10-12"),
    "2023/24 bull": ("2023-01-01", "2024-12-31"),
    "2025 tariff drop": ("2025-02-19", "2025-04-08"),
}


# ------------------------------------------------------------------------- metrics

def full_stats(r, trades=None):
    """r: daily returns. trades: DataFrame with column ret (one row per closed trade)."""
    r = r.dropna()
    if len(r) < 20:
        return {}
    eq = (1 + r).cumprod()
    years = max((r.index[-1] - r.index[0]).days / 365.25, 1e-9)
    sd = r.std()
    out = {
        "cagr": eq.iloc[-1] ** (1 / years) - 1,
        "dd": (eq / eq.cummax() - 1).min(),
        "sharpe": r.mean() / sd * np.sqrt(252) if sd > 0 else 0.0,
        "vol": sd * np.sqrt(252),
        "exposure": float((r != 0).mean()),
        "start": r.index[0], "end": r.index[-1],
    }
    if trades is not None and len(trades):
        t = trades["ret"]
        out.update(trades=len(t), per_year=len(t) / years, win=float((t > 0).mean()), avg=float(t.mean()))
    else:
        out.update(trades=0, per_year=0.0, win=np.nan, avg=np.nan)
    return out


def row(name, r, trades=None, exposure=None):
    m = full_stats(r, trades)
    if not m:
        return f"| {name} | no data | | | | | | | |"
    ex = exposure if exposure is not None else m["exposure"]
    win = "" if np.isnan(m["win"]) else f"{m['win']*100:.0f}%"
    return (f"| {name} | {m['cagr']*100:.1f}% | {m['sharpe']:.2f} | {m['dd']*100:.1f}% | {m['vol']*100:.0f}% | "
            f"{win} | {m['trades']} ({m['per_year']:.0f}/yr) | {ex*100:.0f}% | {m['start']:%Y}-{m['end']:%Y} |")


HEAD = ["| strategy | CAGR | Sharpe | worst drop | volatility | win rate | trades | exposure | years |",
        "|---|---|---|---|---|---|---|---|---|"]


def episodes_table(series, md):
    md += ["| strategy | " + " | ".join(EPISODES) + " |", "|---|" + "---|" * len(EPISODES)]
    for name, r in series.items():
        cells = []
        for a, b in EPISODES.values():
            x = r[(r.index >= a) & (r.index <= b)].dropna()
            cells.append(f"{((1 + x).prod() - 1) * 100:+.1f}%" if len(x) > 5 and x.index[0] <= pd.Timestamp(a) + pd.Timedelta(days=10) else "")
        md.append(f"| {name} | " + " | ".join(cells) + " |")
    md.append("")


def per_year(r):
    y = (1 + r.dropna()).groupby(r.dropna().index.year).prod() - 1
    return ", ".join(f"{k} {v*100:+.0f}%" for k, v in y.items())


# ------------------------------------------------------------------------- walk forward and robustness

def walk_forward(grid, first_year, look=3, min_days=200):
    """grid: name -> daily returns. Each year use the setting with the best Sharpe over the previous
    `look` years (only data before that year). Returns (out of sample returns, picks per year)."""
    df = pd.DataFrame(grid).fillna(0)
    out, picks = [], {}
    for y in range(first_year, df.index[-1].year + 1):
        past = df[(df.index.year >= y - look) & (df.index.year < y)]
        if len(past) < min_days:
            continue
        sh = past.mean() / past.std().replace(0, np.nan)
        if sh.dropna().empty:
            continue
        best = sh.idxmax()
        picks[y] = best
        out.append(df.loc[df.index.year == y, best])
    return (pd.concat(out) if out else pd.Series(dtype=float)), picks


def grid_summary(grid, bench=None):
    """How the whole parameter grid did, not just the best setting."""
    sh = {k: full_stats(v).get("sharpe", np.nan) for k, v in grid.items()}
    cg = {k: full_stats(v).get("cagr", np.nan) for k, v in grid.items()}
    s = pd.Series(sh).dropna()
    c = pd.Series(cg).dropna()
    txt = (f"{len(s)} settings: Sharpe median {s.median():.2f} (worst {s.min():.2f}, best {s.max():.2f}); "
           f"CAGR median {c.median()*100:.1f}%; {(s > 0).mean():.0%} of settings made money")
    if bench is not None:
        txt += f"; {(s > bench).mean():.0%} beat SPY's Sharpe ({bench:.2f}) over the same years"
    return txt + "."


def luck_line(r, trials):
    b, ds = bootstrap(r.dropna()), deflated_sharpe(r.dropna(), trials=trials)
    if b is None:
        return "too little data for the luck checks."
    return (f"bootstrap 5% worst case {b['p5']*100:.1f}%/yr, median {b['p50']*100:.1f}%, chance of losing money "
            f"{b['lose']*100:.0f}%; deflated Sharpe {ds*100:.0f}% (after about {trials} ideas tried)."
            if ds is not None else f"bootstrap 5% worst case {b['p5']*100:.1f}%/yr.")


# ------------------------------------------------------------------------- the bot's own strategies

def bot_series():
    """Daily returns of the bot's existing strategies from earlier labs (2016 on), plus the combined bot."""
    def load(f, col):
        try:
            x = pd.read_csv(os.path.join(OUT, f), index_col=0, parse_dates=True)[col]
            return x[x.index >= "2016-01-01"]
        except Exception as e:
            print("missing", f, col, e, flush=True)
            return None
    parts = {
        "Daily dips": load("daily_lab4.csv", "Daily dips | 100 most traded S&P members at the time"),
        "Swing": load("daily_lab4.csv", "Swing live rules | 100 most traded"),
        "IBS (SPY)": load("daily_lab9.csv", "IBS mean reversion (SPY)"),
        "Overnight (QQQ)": load("daily_lab2.csv", "QQQ every night (baseline)"),
        "QQQ momentum": load("daily_intraday.csv", "noise_qqq_longshort"),
        "Options wheel": load("daily_wheel.csv", "bot_iv110"),
        "Pension": load("daily_lab4.csv", "long | Pension month end (SPY vs TLT)"),
        "Whole bot": load("daily_lab4.csv", "ALL together"),
    }
    return {k: v for k, v in parts.items() if v is not None}


def bot_comparison(name, r, md, spy_r):
    """Correlation with each bot strategy and the effect of giving the new idea 10% of the account."""
    bots = bot_series()
    r = r.dropna()
    md += [f"### {name}: fit with the bot", ""]
    if not bots:
        md += ["Bot return series not found.", ""]
        return {}
    corr = {k: r.corr(v.reindex(r.index)) for k, v in bots.items()}
    corr["SPY"] = r.corr(spy_r.reindex(r.index))
    md.append("Daily correlation: " + ", ".join(f"{k} {v:+.2f}" for k, v in corr.items() if pd.notna(v)) + ".")
    out = {"corr_bot": corr.get("Whole bot", np.nan), "corr_spy": corr["SPY"]}
    whole = bots.get("Whole bot")
    if whole is not None:
        idx = whole.index.intersection(r.index)
        if len(idx) > 250:
            w0 = whole.reindex(idx).fillna(0)
            x = r.reindex(idx).fillna(0)
            md += ["", "| | CAGR | Sharpe | worst drop |", "|---|---|---|---|"]
            for lab, s in (("bot as is", w0), ("bot 90% + this 10%", 0.9 * w0 + 0.1 * x),
                           ("bot 80% + this 20%", 0.8 * w0 + 0.2 * x)):
                m = full_stats(s)
                md.append(f"| {lab} | {m['cagr']*100:.1f}% | {m['sharpe']:.2f} | {m['dd']*100:.1f}% |")
                out[lab] = m
            md.append(f"\nSame years ({idx[0]:%Y-%m} to {idx[-1]:%Y-%m}). The 10% is taken pro rata from the other sleeves.")
    md.append("")
    return out


def save(name, md, series):
    with open(os.path.join(OUT, f"{name}.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    pd.DataFrame(series).to_csv(os.path.join(OUT, f"daily_{name}.csv"), float_format="%.6g")


def to_md(df):
    try:
        return df.to_markdown()
    except Exception:
        return "```\n" + df.to_string() + "\n```"
