"""
Lab 12: stock factor signals and their combination, on the S&P 500 as it was each day (2016 on).

Question: do well documented cross sectional signals (12-1 month momentum, low volatility, 1 month reversal)
give large US stocks an edge over (a) SPY, (b) simply holding every stock in the same universe equally, and
(c) random picks from the same universe; and does combining them beat each one alone?

Rules were written down before the first run and are not tuned afterwards:
* Universe: the 100 most traded S&P 500 members at the time (60 day dollar volume), as in labs 4 to 7.
  Also all S&P 500 members at the time as a check.
* Signals at the month's last close, bought at that close (the bot trades near the close; lab 11 measured
  the cost of deciding at 15:25 at about 0.5 to 1%/yr). A one day later version checks for look ahead.
* 20 stocks, equal weight. Costs 0.05% per side (lab default) and a 0.15% per side stress test.
  * MOM: highest 12 month return skipping the last month.
  * LOWVOL: lowest 1 year daily volatility.
  * REV: lowest last month return.
  * COMBO: average of the three percentile ranks (momentum high, volatility low, last month low).
  * COMBO2: momentum and low volatility only.
* Regime variant: everything sold to cash while SPY is below its 200 day average (checked daily).
* Crypto: the live Turtle rule (20/10 daily) against holding the same coins, and against BTC.
Writes results/lab12.md and results/daily_lab12.csv.
"""
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import engine as E  # noqa: E402
import lab as L  # noqa: E402
import universes as U  # noqa: E402
from lab4 import sp500_members, top_by_dollar_volume, deflated_sharpe, bootstrap  # noqa: E402

OUT = L.OUT
K = 20
TRIALS = 80          # ideas tried across all lab rounds including this one
CUT = pd.Timestamp("2021-01-01")


def month_ends(idx):
    s = pd.Series(idx, index=idx)
    return s.groupby(idx.to_period("M")).transform("max") == s


def stats(r):
    r = r.dropna()
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    return {"cagr": eq.iloc[-1] ** (1 / yrs) - 1, "dd": (eq / eq.cummax() - 1).min(),
            "sh": r.mean() / r.std() * math.sqrt(252) if r.std() > 0 else 0.0, "vol": r.std() * math.sqrt(252)}


def alpha_beta(r, m):
    x = pd.concat([r.astype(float).rename("r"), m.astype(float).rename("m")], axis=1).dropna()
    y, X = x["r"].to_numpy(dtype=float), x["m"].to_numpy(dtype=float)
    b = np.cov(y, X)[0, 1] / X.var(ddof=1)
    a = y.mean() - b * X.mean()
    res = y - a - b * X
    se = res.std(ddof=2) / math.sqrt(len(y))
    return a * 252, b, a / se if se > 0 else 0.0


def book_monthly(sel, me):
    """Weights picked at month ends, held until the next month end (1/K each)."""
    w = sel.astype(float) / K
    w.loc[~me.values] = np.nan
    return w.ffill().fillna(0)


def rank_pct(x, mask):
    return x.where(mask).rank(axis=1, pct=True)


def main():
    from data import Data
    D = Data()
    spy_df = D.daily(["SPY"])["SPY"]
    spy_df = spy_df[spy_df.index >= "2015-01-01"]
    idx = spy_df.index
    member = sp500_members(idx)
    daily = D.daily(sorted(member.columns))
    have = [s for s in member.columns if s in daily and len(daily[s]) > 20]
    top = top_by_dollar_volume(daily, member[have], 100)
    allm = member[have]
    P = L.panel(daily, have)
    c = P["c"].reindex(idx)
    spy_c = spy_df["c"]
    spy_r = spy_c.pct_change()
    me = pd.Series(month_ends(idx), index=idx)
    me_mask = pd.DataFrame(np.repeat(me.values[:, None], c.shape[1], axis=1), index=idx, columns=c.columns)
    r1 = c.pct_change()

    mom = c.shift(21) / c.shift(252) - 1
    vol = r1.rolling(252, min_periods=200).std()
    rev = c / c.shift(21) - 1
    spy_up = (spy_c > spy_c.rolling(200).mean()).reindex(idx).fillna(False)

    series, notes = {}, {}

    def run(name, w, cost=L.STK, regime=False, delay=0):
        if delay:
            w = w.shift(delay).fillna(0)
        if regime:
            w = w.mul(spy_up.astype(float), axis=0)
        r = L.close_to_close(w, c, cost)
        r = r[r.index >= "2016-01-01"].fillna(0)
        series[name] = r
        notes[name] = float((w.sum(axis=1).reindex(r.index) > 0).mean())
        return r

    for uname, umask in (("top 100", top.reindex(idx).fillna(False)), ("all S&P 500", allm.reindex(idx).fillna(False))):
        ok = umask & c.notna() & mom.notna() & vol.notna()
        ew = umask & c.notna()
        w_ew = ew.astype(float).div(ew.sum(axis=1).replace(0, np.nan), axis=0)
        w_ew.loc[~me.values] = np.nan
        w_ew = w_ew.ffill().fillna(0)
        run(f"{uname} | equal weight, all stocks (benchmark)", w_ew)
        score = {
            "MOM": rank_pct(mom, ok),
            "LOWVOL": rank_pct(-vol, ok),
            "REV": rank_pct(-rev, ok),
        }
        score["COMBO"] = (score["MOM"] + score["LOWVOL"] + score["REV"]) / 3
        score["COMBO2"] = (score["MOM"] + score["LOWVOL"]) / 2
        for sname, sc in score.items():
            sel = L.top_k(sc, ok & me_mask, K, ascending=False)
            w = book_monthly(sel, me)
            run(f"{uname} | {sname}", w)
            if uname == "top 100":
                run(f"{uname} | {sname}, SPY 200d filter", w, regime=True)
                run(f"{uname} | {sname}, bought a day late", w, delay=1)
                run(f"{uname} | {sname}, 0.15% costs", w, cost=0.0015)
        if uname == "top 100":
            rng = np.random.default_rng(7)
            rand = []
            for _ in range(50):
                noise = pd.DataFrame(rng.random(c.shape), index=idx, columns=c.columns)
                sel = L.top_k(noise, ok & me_mask, K, ascending=False)
                rand.append(L.close_to_close(book_monthly(sel, me), c, L.STK))
            rand = pd.concat(rand, axis=1)
            rand = rand[rand.index >= "2016-01-01"].fillna(0)
            series["top 100 | random 20 (average of 50 draws)"] = rand.mean(axis=1)
            rand_sh = sorted(stats(rand[k])["sh"] for k in rand)
            rand_cagr = sorted(stats(rand[k])["cagr"] for k in rand)

    spy_ret = spy_r[spy_r.index >= "2016-01-01"].fillna(0)
    series["SPY buy and hold"] = spy_ret

    # ---------------------------------------------------------------- report
    md = ["# Lab 12: stock factor signals and combining them (S&P 500 as it was, 2016 on)", "",
          f"Run {pd.Timestamp.now('UTC'):%Y-%m-%d %H:%M} UTC. 20 stocks, monthly, costs 0.05% a side unless noted. "
          f"Alpha and beta are against SPY (daily, annualised alpha, t over 2 is the usual bar). "
          f"Active = return above the same universe held equally. Deflated Sharpe assumes about {TRIALS} ideas tried.", "",
          "| strategy | CAGR | worst drop | Sharpe | alpha/yr | t | beta | active/yr | info ratio | 2016-20 | 2021 on | SPY<200d days | deflated Sharpe |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    ew_name = {"top 100": "top 100 | equal weight, all stocks (benchmark)",
               "all S&P 500": "all S&P 500 | equal weight, all stocks (benchmark)"}
    for name, r in series.items():
        m = stats(r)
        a, b, t = alpha_beta(r, spy_ret)
        u = name.split(" | ")[0]
        bench = series.get(ew_name.get(u, ""), spy_ret)
        act = (r - bench.reindex(r.index).fillna(0))
        ir = act.mean() / act.std() * math.sqrt(252) if act.std() > 0 else 0.0
        a1, a2 = stats(r[r.index < CUT]), stats(r[r.index >= CUT])
        down = r[~spy_up.reindex(r.index).fillna(False)]
        ds = deflated_sharpe(r, trials=TRIALS)
        md.append(f"| {name} | {m['cagr']*100:.1f}% | {m['dd']*100:.1f}% | {m['sh']:.2f} | {a*100:.1f}% | {t:.1f} | {b:.2f} | "
                  f"{act.mean()*252*100:.1f}% | {ir:.2f} | {a1['cagr']*100:.1f}% | {a2['cagr']*100:.1f}% | "
                  f"{down.mean()*252*100:.1f}%/yr | {'' if ds is None else f'{ds*100:.0f}%'} |")
    md += ["", f"Random 20 stock picks from the top 100 (50 draws): Sharpe 5th to 95th percentile "
               f"{rand_sh[2]:.2f} to {rand_sh[47]:.2f}, CAGR {rand_cagr[2]*100:.1f}% to {rand_cagr[47]*100:.1f}%.", ""]

    # per year
    yr = pd.DataFrame(series)
    keep = [k for k in yr.columns if k.startswith("top 100 |") and "," not in k.split(" | ")[1]] + ["SPY buy and hold"]
    per = (yr[keep].groupby(yr.index.year).apply(lambda x: (1 + x).prod() - 1) * 100).round(1)
    per.columns = [k.replace("top 100 | ", "") for k in per.columns]
    md += ["Per year, top 100 (%):", "", per.to_markdown(), ""]

    # correlation of active returns (does combining help because they are independent?)
    act = pd.DataFrame({k.split(" | ")[1]: yr[k] - yr["top 100 | equal weight, all stocks (benchmark)"]
                        for k in ("top 100 | MOM", "top 100 | LOWVOL", "top 100 | REV")})
    md += ["Correlation of the three signals' returns above the equal weight universe (top 100):", "",
           act.corr().round(2).to_markdown(), ""]

    # ---------------------------------------------------------------- crypto vs holding
    try:
        hourly = D.crypto_hourly(U.CRYPTO)
        cr = {}
        cr["Turtle 20/10 (live rule), BTC ETH SOL"], _ = E.crypto(hourly, {"tf": "1D", "rule": "donchian", "entry": 20, "exit": 10})
        cr["hold BTC ETH SOL equally"], _ = E.crypto(hourly, {"tf": "1D", "rule": "hold"})
        cr["Turtle 20/10, BTC only"], _ = E.crypto({"BTC/USD": hourly["BTC/USD"]}, {"tf": "1D", "rule": "donchian", "entry": 20, "exit": 10})
        cr["hold BTC"], _ = E.crypto({"BTC/USD": hourly["BTC/USD"]}, {"tf": "1D", "rule": "hold"})
        cr["above 50 day average, BTC only"], _ = E.crypto({"BTC/USD": hourly["BTC/USD"]}, {"tf": "1D", "rule": "above_sma", "n": 50})
        md += ["## Crypto: the live rule against simply holding (daily, from Alpaca's 2021 history)", "",
               "| strategy | CAGR | worst drop | Sharpe | vol | alpha/yr vs holding the same coins | t | beta | 2021-23 | 2024 on |",
               "|---|---|---|---|---|---|---|---|---|---|"]
        hold_all = cr["hold BTC ETH SOL equally"]
        for k, r in cr.items():
            r = r.dropna()
            r = r[r.index >= r.ne(0).idxmax()]
            m = stats(r)
            bench = hold_all if "BTC ETH SOL" in k else cr["hold BTC"]
            a, b, t = alpha_beta(r, bench.reindex(r.index))
            a1, a2 = stats(r[r.index < "2024-01-01"]), stats(r[r.index >= "2024-01-01"])
            md.append(f"| {k} | {m['cagr']*100:.1f}% | {m['dd']*100:.1f}% | {m['sh']:.2f} | {m['vol']*100:.0f}% | {a*100:.1f}% | {t:.1f} | {b:.2f} | "
                      f"{a1['cagr']*100:.1f}% | {a2['cagr']*100:.1f}% |")
        md.append("")
    except Exception as e:
        import traceback
        traceback.print_exc()
        md.append(f"crypto part failed: {e}")

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "lab12.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    pd.DataFrame(series).to_csv(os.path.join(OUT, "daily_lab12.csv"), float_format="%.6g")
    print("\n".join(md))


if __name__ == "__main__":
    main()
