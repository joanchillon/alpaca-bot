"""
Lab 19 (research only, no API keys needed): buy LEAPS calls, sell at +20% or after a month.

Joan's rule: buy a long dated call (LEAPS) on SPY, sell it when it is up 20%, otherwise sell it a
month (21 trading days) after buying; then buy the next one. Tested also: sell at one month only,
and hold until +20% (up to 6 months).

There is no free history of real LEAPS prices before 2024, so prices come from a model:
  * SPY raw (unadjusted) close, its real dividends (yield from the last 12 months of payouts),
    13 week T-bill rate.
  * Volatility: VIX (30 day implied vol of the S&P 500) turned into a long dated vol with a mean
    reverting term structure (long run level 20%, speed 2 a year), plus a skew: strikes below the
    price get more vol, above get less (slope 0.20 per unit of log moneyness). Sensitivity runs use
    plain VIX and no skew.
  * Black Scholes with dividends. Costs: half the bid ask spread paid on each trade, 0.75% of the
    premium in the base case (1.5% and 3% in sensitivity runs).
Signals and fills at the daily close. With less than 100% in the option, the option share is kept at that level each day (an approximation). Each new option gets the strike and time to expiry set by the
setting (e.g. 12 months, at the money). Unused money earns T-bills.

Writes results/lab19_leaps.md and results/daily_lab19_leaps.csv.
"""

import math
import os
import sys
import time

import numpy as np
import pandas as pd
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
OUT = os.environ.get("BT_OUT", os.path.join(os.path.dirname(HERE), "results"))
os.makedirs(OUT, exist_ok=True)

EPISODES = {
    "2000/02 bear": ("2000-03-24", "2002-10-09"), "2008 crash": ("2007-10-09", "2009-03-09"),
    "2011": ("2011-04-29", "2011-10-03"), "2018 Q4": ("2018-09-20", "2018-12-24"),
    "2020 Covid": ("2020-02-19", "2020-03-23"), "2022 bear": ("2022-01-03", "2022-10-12"),
    "2025 tariff drop": ("2025-02-19", "2025-04-08"),
}


# ------------------------------------------------------------------------- data (Yahoo, raw prices)

def yahoo(sym):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{requests.utils.quote(sym)}"
    for attempt in range(4):
        try:
            r = requests.get(url, params={"period1": 0, "period2": int(time.time()), "interval": "1d", "events": "div,split"},
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
            j = r.json()["chart"]["result"][0]
            q = j["indicators"]["quote"][0]
            idx = pd.to_datetime(j["timestamp"], unit="s").normalize()
            df = pd.DataFrame({"c": q["close"]}, index=idx).dropna()
            df = df[~df.index.duplicated()].sort_index()
            div = pd.Series({pd.to_datetime(int(k), unit="s").normalize(): v["amount"]
                             for k, v in (j.get("events", {}).get("dividends", {}) or {}).items()}, dtype=float).sort_index()
            print(sym, df.index[0].date(), len(df), flush=True)
            return df["c"], div
        except Exception as e:
            print(sym, "retry", e, flush=True)
            time.sleep(5)
    raise RuntimeError(sym)


# ------------------------------------------------------------------------- option model

def ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs_call(S, K, T, r, q, v):
    if T <= 1e-6:
        return max(S - K, 0.0)
    d1 = (math.log(S / K) + (r - q + 0.5 * v * v) * T) / (v * math.sqrt(T))
    d2 = d1 - v * math.sqrt(T)
    return S * math.exp(-q * T) * ncdf(d1) - K * math.exp(-r * T) * ncdf(d2)


def vol_for(vix, T, S, K, r, q, term=True, skew=0.20):
    v30 = vix / 100
    if term:
        theta, kappa = 0.20 ** 2, 2.0
        var = theta + (v30 ** 2 - theta) * (1 - math.exp(-kappa * T)) / (kappa * T)
        v = math.sqrt(max(var, 0.0025))
    else:
        v = v30
    F = S * math.exp((r - q) * T)
    v = v - skew * math.log(K / F)
    return max(v, 0.05)


# ------------------------------------------------------------------------- strategy

def run(S, vix, r, q, months=12, money=1.0, tp=0.20, hold=21, max_hold=None, cost=0.0075,
        term=True, skew=0.20, alloc=1.0):
    """One option at a time. money = strike / spot at purchase (0.9 = 10% in the money).
    tp = take profit (None = off); hold = sell after this many trading days (None = off);
    max_hold = cap when hold is None. alloc = share of the money put into the option, the rest in T-bills.
    Returns daily returns of the account and a trade list."""
    idx = S.index
    s, vx, rr, qq = S.to_numpy(), vix.to_numpy(), r.to_numpy(), q.to_numpy()
    n = len(idx)
    ret = np.zeros(n)
    trades = []
    t = 0
    pos = None
    while t < n - 1:
        if pos is None:
            K = round(s[t] * money)
            T = months / 12
            v = vol_for(vx[t], T, s[t], K, rr[t], qq[t], term, skew)
            p = bs_call(s[t], K, T, rr[t], qq[t], v)
            if p <= 0.01:
                t += 1
                continue
            pos = {"K": K, "exp": idx[t] + pd.Timedelta(days=int(T * 365)), "t0": t, "paid": p * (1 + cost), "last": p}
            ret[t] += -alloc * cost + (1 - alloc) * rr[t - 1] / 252   # half the spread is lost when buying
            t += 1
            continue
        T = max((pos["exp"] - idx[t]).days / 365, 0.0)
        v = vol_for(vx[t], max(T, 1 / 365), s[t], pos["K"], rr[t], qq[t], term, skew)
        mid = bs_call(s[t], pos["K"], T, rr[t], qq[t], v)
        day = mid / pos["last"] - 1
        ret[t] = alloc * day + (1 - alloc) * rr[t - 1] / 252
        pos["last"] = mid
        held = t - pos["t0"]
        gain = mid * (1 - cost) / pos["paid"] - 1
        out = (tp is not None and gain >= tp) or (hold is not None and held >= hold) or \
              (max_hold is not None and held >= max_hold) or T < 30 / 365
        if out:
            ret[t] -= alloc * cost
            trades.append((idx[pos["t0"]], idx[t], held, gain, "target" if (tp is not None and gain >= tp) else "time"))
            pos = None
        t += 1
    r_s = pd.Series(ret, index=idx)
    tr = pd.DataFrame(trades, columns=["entry", "exit", "days", "ret", "why"])
    return r_s, tr


# ------------------------------------------------------------------------- stats

def stats(r, tr=None):
    r = r.dropna()
    eq = (1 + r).cumprod()
    yrs = (r.index[-1] - r.index[0]).days / 365.25
    out = {"CAGR": eq.iloc[-1] ** (1 / yrs) - 1 if eq.iloc[-1] > 0 else -1.0, "Sharpe": r.mean() / r.std() * np.sqrt(252) if r.std() > 0 else 0,
           "worst drop": (eq / eq.cummax() - 1).min(), "vol": r.std() * np.sqrt(252)}
    if tr is not None and len(tr):
        out.update({"trades": len(tr), "win": (tr["ret"] > 0).mean(), "hit +20%": (tr["why"] == "target").mean(),
                    "avg trade": tr["ret"].mean(), "worst trade": tr["ret"].min(), "avg days": tr["days"].mean()})
    return out


def row(name, r, tr=None):
    m = stats(r, tr)
    t = ""
    if "trades" in m:
        t = (f"{m['trades']} | {m['win']*100:.0f}% | {m['hit +20%']*100:.0f}% | {m['avg trade']*100:+.1f}% | "
             f"{m['worst trade']*100:.0f}% | {m['avg days']:.0f}")
    else:
        t = " | | | | | "
    return f"| {name} | {m['CAGR']*100:.1f}% | {m['Sharpe']:.2f} | {m['worst drop']*100:.0f}% | {m['vol']*100:.0f}% | {t} |"


HEAD = ["| setting | CAGR | Sharpe | worst drop | volatility | trades | win rate | hit +20% | avg trade | worst trade | avg days held |",
        "|---|---|---|---|---|---|---|---|---|---|---|"]


def episodes(series, md):
    md += ["| | " + " | ".join(EPISODES) + " |", "|---|" + "---|" * len(EPISODES)]
    for k, r in series.items():
        cells = []
        for a, b in EPISODES.values():
            x = r[(r.index >= a) & (r.index <= b)]
            cells.append(f"{((1 + x).prod() - 1) * 100:+.0f}%" if len(x) > 5 else "")
        md.append(f"| {k} | " + " | ".join(cells) + " |")
    md.append("")


def main():
    t0 = time.time()
    spy, div = yahoo("SPY")
    vix, _ = yahoo("^VIX")
    irx, _ = yahoo("^IRX")
    idx = spy.index[spy.index >= "1994-01-01"]
    S = spy.reindex(idx)
    V = vix.reindex(idx).ffill()
    R = (irx.reindex(idx).ffill() / 100).clip(lower=0)
    d12 = pd.Series([div[(div.index > d - pd.Timedelta(days=365)) & (div.index <= d)].sum() for d in idx], index=idx)
    Q = (d12 / S).clip(0, 0.05).fillna(0.015)
    spy_tr = (S + div.reindex(idx, fill_value=0.0)) / S.shift(1) - 1
    spy_tr = spy_tr.fillna(0)
    rf = R.shift(1).fillna(0) / 252

    md = ["# Lab 19: LEAPS calls on SPY, sell at +20% or after a month (research only)", "",
          f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC, {idx[0]:%Y-%m} to {idx[-1]:%Y-%m}.", "",
          __doc__.split("There is")[1].split("Writes")[0].strip().replace("\n", " "), ""]
    series = {}

    # 1. Joan's rule, all money in the option (the most literal reading)
    md += ["## 1. Joan's rule: +20% target or 1 month, all of the money in the option", ""] + HEAD
    base = {}
    for months in (12, 24):
        for money, lab in ((0.9, "10% in the money"), (1.0, "at the money"), (1.1, "10% out of the money")):
            r, tr = run(S, V, R, Q, months, money)
            k = f"{months} months, {lab}"
            base[k] = (r, tr)
            md.append(row(k, r, tr))
    md.append(row("SPY buy and hold (with dividends)", spy_tr))
    md.append("")

    # 2. the same at an equal risk size: 25% of the money in the option, 75% in T-bills
    md += ["## 2. Same rule with 25% of the money in the option (rest in T-bills)", "",
           "An at the money 12 month LEAPS moves about 3 to 4 times as much as SPY, so 25% is roughly SPY sized risk.", ""] + HEAD
    for months in (12, 24):
        for money, lab in ((0.9, "10% ITM"), (1.0, "ATM")):
            r, tr = run(S, V, R, Q, months, money, alloc=0.25)
            k = f"25% in {months}m {lab}"
            md.append(row(k, r, tr))
            series[k] = r
    md.append(row("SPY buy and hold", spy_tr))
    md.append("")

    # 3. other readings of the rule
    md += ["## 3. Other readings of 'sell a month later on a 20% gain' (12 months, at the money, all in)", ""] + HEAD
    r_b, tr_b = base["12 months, at the money"]
    md.append(row("+20% target or 1 month (base)", r_b, tr_b))
    r, tr = run(S, V, R, Q, 12, 1.0, tp=None, hold=21)
    md.append(row("sell at 1 month, no target", r, tr))
    r, tr = run(S, V, R, Q, 12, 1.0, tp=0.20, hold=None, max_hold=126)
    md.append(row("hold until +20% (at most 6 months)", r, tr))
    r, tr = run(S, V, R, Q, 12, 1.0, tp=0.20, hold=None, max_hold=None)
    md.append(row("hold until +20% or 1 month before expiry", r, tr))
    r, tr = run(S, V, R, Q, 12, 1.0, tp=None, hold=None, max_hold=None)
    md.append(row("no target, roll 1 month before expiry (plain LEAPS holding)", r, tr))
    md.append("")

    # 4. does the +20% target add anything? compare to the same exposure without it, and leverage matched SPY
    md += ["## 4. Is the +20% target an edge?", ""]
    r_nt, tr_nt = run(S, V, R, Q, 12, 1.0, tp=None, hold=21, alloc=0.25)
    r_t, tr_t = run(S, V, R, Q, 12, 1.0, alloc=0.25)
    lev = 2.0 * spy_tr - (rf + 0.005 / 252)
    md += HEAD + [row("25% in 12m ATM, +20% target or 1 month", r_t, tr_t),
                  row("25% in 12m ATM, 1 month, no target", r_nt, tr_nt),
                  row("SPY at 1x", spy_tr), row("SPY at 2x, daily, borrowing at T-bills + 0.5%", lev), ""]
    if len(tr_t):
        hit = tr_t[tr_t["why"] == "target"]
        miss = tr_t[tr_t["why"] == "time"]
        md += [f"Trades that hit +20%: {len(hit)} (avg {hit['ret'].mean()*100:+.1f}%, {hit['days'].mean():.0f} days). "
               f"Trades sold at 1 month: {len(miss)} (avg {miss['ret'].mean()*100:+.1f}%, worst {miss['ret'].min()*100:.0f}%).", ""]

    # 5. sensitivity to the model and costs
    md += ["## 5. Sensitivity to the price model and costs (12 months, at the money, all in, base rule)", ""] + HEAD
    for lab, kw in (("base (term structure, skew, 0.75% half spread)", {}),
                    ("half spread 1.5%", {"cost": 0.015}), ("half spread 3%", {"cost": 0.03}),
                    ("vol = plain VIX (no term structure)", {"term": False}), ("no skew", {"skew": 0.0})):
        r, tr = run(S, V, R, Q, 12, 1.0, **kw)
        md.append(row(lab, r, tr))
    md.append("")

    # 6. market conditions and per year
    md += ["## 6. Market conditions (account return in each episode)", ""]
    ep = {"all in, 12m ATM": base["12 months, at the money"][0], "all in, 12m 10% ITM": base["12 months, 10% in the money"][0],
          "25% in, 12m ATM": series["25% in 12m ATM"], "SPY": spy_tr}
    episodes(ep, md)
    rb = base["12 months, at the money"][0]
    y = (1 + rb).groupby(rb.index.year).prod() - 1
    ys = (1 + spy_tr).groupby(spy_tr.index.year).prod() - 1
    md += ["Per year, all in 12m ATM vs SPY: " + ", ".join(f"{k} {v*100:+.0f}% ({ys[k]*100:+.0f}%)" for k, v in y.items()), ""]
    half = rb.index[len(rb) // 2]
    md += [f"First half (to {half:%Y}): Sharpe {stats(rb[rb.index < half])['Sharpe']:.2f}; second half {stats(rb[rb.index >= half])['Sharpe']:.2f}.", ""]

    series.update({"all in 12m ATM": rb, "all in 12m ITM": base["12 months, 10% in the money"][0], "SPY": spy_tr})
    pd.DataFrame(series).to_csv(os.path.join(OUT, "daily_lab19_leaps.csv"), float_format="%.6g")
    tr_b.to_csv(os.path.join(OUT, "trades_lab19_leaps.csv"), index=False, float_format="%.5g")
    with open(os.path.join(OUT, "lab19_leaps.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    print(f"total {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
