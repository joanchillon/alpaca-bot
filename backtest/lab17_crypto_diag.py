"""
Lab 17 (research only, read only): why do crypto backtest results change between runs?

Compares the crypto hourly bars in the shared data cache with two fresh downloads of the same
history (explicit end, nothing written to the cache), checks gaps and differences, and reruns the
lab 4 crypto rule on each copy. Also rebuilds the crypto part that lab 4 must have used, from the
saved whole bot series (lab 16 output).

Writes results/lab17_crypto_diag.md.
"""

import os
import pickle
import sys
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import engine as E  # noqa: E402
import research_common as R  # noqa: E402
import universes as U  # noqa: E402
from alpaca_api import DATA, Alpaca  # noqa: E402
from data import CACHE, _frame  # noqa: E402

START = datetime(2021, 1, 1, tzinfo=timezone.utc)


def cached():
    out = {}
    for s in U.CRYPTO:
        p = os.path.join(CACHE, "crypto1h", s.replace("/", "_") + ".pkl")
        if os.path.exists(p):
            with open(p, "rb") as f:
                df = pickle.load(f)
            out[s] = (df, os.path.getmtime(p))
    return out


def fresh(api, end):
    params = {"symbols": ",".join(U.CRYPTO), "timeframe": "1Hour", "start": START.isoformat().replace("+00:00", "Z"),
              "end": end.isoformat().replace("+00:00", "Z"), "limit": 10000}
    raw = api._paged_bars(f"{DATA}/v1beta3/crypto/us/bars", params)
    return {s: _frame(raw.get(s, [])) for s in U.CRYPTO}


def utc(df):
    df = df.copy()
    idx = df.index
    df.index = (idx.tz_convert("UTC") if idx.tz is not None else idx).tz_localize(None)
    return df


def strategy(hourly, days):
    """Lab 4 crypto: daily Turtle 20/10 plus crash buying, weekends folded into the next stock market day."""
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
    return cr[cr.index >= "2021-01-01"]


def main():
    t0 = time.time()
    md = ["# Lab 17: crypto reproducibility check (research only, read only)", "",
          f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC.", ""]
    api = Alpaca(feed="sip")
    end = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    C = cached()
    F1 = fresh(api, end)
    time.sleep(5)
    F2 = fresh(api, end)
    md += ["## 1. The bars themselves", "",
           "| coin | copy | bars | first | last | missing hours (gaps) | longest gap (h) |", "|---|---|---|---|---|---|---|"]
    copies = {}
    for s in U.CRYPTO:
        for name, df in (("cache", utc(C[s][0]) if s in C else None), ("fresh 1", utc(F1[s])), ("fresh 2", utc(F2[s]))):
            if df is None or not len(df):
                md.append(f"| {s} | {name} | none | | | | |")
                continue
            copies.setdefault(name, {})[s] = df
            step = df.index.to_series().diff().dt.total_seconds().div(3600).dropna()
            md.append(f"| {s} | {name} | {len(df)} | {df.index[0]:%Y-%m-%d %H:%M} | {df.index[-1]:%Y-%m-%d %H:%M} | "
                      f"{int((step - 1).clip(lower=0).sum())} | {step.max():.0f} |")
        if s in C:
            md.append(f"| {s} | cache file last written | {datetime.fromtimestamp(C[s][1], timezone.utc):%Y-%m-%d %H:%M} UTC | | | | |")
    md.append("")
    md += ["## 2. Do the copies agree on the same hours?", "",
           "| coin | pair | common hours | hours only in first | hours only in second | hours with a different close | largest close difference | first differing hour |",
           "|---|---|---|---|---|---|---|---|"]
    for s in U.CRYPTO:
        for a, b in (("cache", "fresh 1"), ("fresh 1", "fresh 2")):
            if s not in copies.get(a, {}) or s not in copies.get(b, {}):
                continue
            x, y = copies[a][s], copies[b][s]
            lo, hi = max(x.index[0], y.index[0]), min(x.index[-1], y.index[-1])
            x, y = x[(x.index >= lo) & (x.index <= hi)], y[(y.index >= lo) & (y.index <= hi)]
            com = x.index.intersection(y.index)
            d = (x.loc[com, "c"] / y.loc[com, "c"] - 1).abs()
            bad = d[d > 1e-9]
            md.append(f"| {s} | {a} vs {b} | {len(com)} | {len(x.index.difference(y.index))} | {len(y.index.difference(x.index))} | "
                      f"{len(bad)} | {d.max()*100:.3f}% | {bad.index[0] if len(bad) else ''} |")
    md.append("")
    # differing hours by year (cache vs fresh), BTC
    for s in U.CRYPTO:
        if s in copies.get("cache", {}):
            x, y = copies["cache"][s], copies["fresh 1"][s]
            only_c = x.index.difference(y.index)
            only_f = y.index.difference(x.index)
            com = x.index.intersection(y.index)
            dif = com[(x.loc[com, "c"] / y.loc[com, "c"] - 1).abs().to_numpy() > 1e-9]
            yr = pd.DataFrame({"only in cache": pd.Series(1, index=only_c).groupby(only_c.year).sum(),
                               "only in fresh": pd.Series(1, index=only_f).groupby(only_f.year).sum(),
                               "different close": pd.Series(1, index=dif).groupby(dif.year).sum()}).fillna(0).astype(int)
            md += [f"{s}, cache vs fresh by year:", "", R.to_md(yr), ""]

    # ---- the strategy on each copy
    from data import Data
    days = Data().daily(["SPY"])["SPY"].index
    md += ["## 3. The lab 4 crypto rule on each copy", "", "| data | CAGR 2021 on | Sharpe | per year |", "|---|---|---|---|"]
    res = {}
    for name in ("cache", "fresh 1", "fresh 2"):
        h = copies.get(name)
        if not h:
            continue
        r = strategy(h, days)
        r2 = strategy(h, days)
        res[name] = r
        m = R.full_stats(r)
        md.append(f"| {name} | {m['cagr']*100:.1f}% | {m['sharpe']:.2f} | {R.per_year(r)} |")
        if not r.equals(r2):
            md.append(f"| {name} (second run, same data) | DIFFERENT: the rule is not deterministic | | |")
    try:
        d16 = pd.read_csv(os.path.join(R.OUT, "daily_lab16_idle_cash.csv"), index_col=0, parse_dates=True)
        implied = d16["crypto part (rebuilt)"] + (d16["Bot as lab 4 (12.9%)"] - d16["Bot rebuilt today"]) / 0.10
        implied = implied[implied.index >= "2021-01-01"].dropna()
        m = R.full_stats(implied)
        md.append(f"| what lab 4 used (from its saved total) | {m['cagr']*100:.1f}% | {m['sharpe']:.2f} | {R.per_year(implied)} |")
        res["lab 4"] = implied
    except Exception as e:
        md.append(f"| lab 4 implied | not available ({e}) | | |")
    md.append("")
    if "fresh 1" in res:
        md += ["Largest daily difference between copies: " + ", ".join(
            f"{k} vs fresh 1 {(v - res['fresh 1'].reindex(v.index).fillna(0)).abs().max()*100:.2f}%" for k, v in res.items() if k != "fresh 1") + ".", ""]
    with open(os.path.join(R.OUT, "lab17_crypto_diag.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    print(f"total {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
