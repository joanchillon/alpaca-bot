"""
Lab round 4: a tougher, more honest backtest.

1. Survivorship: dips and swing on the S&P 500 as it was on each day (stocks that later collapsed,
   were bought out or dropped from the index included), not today's survivors.
2. Long history: calm, pension and overnight back to the 1990s (free daily data), so 2000 and 2008 count.
3. Luck: bootstrap ranges (resampled history) and a deflated Sharpe ratio that accounts for the ~60 ideas tried.
4. Walk forward: each year, pick the rule settings that did best in the 3 years before, trade them that year.
5. Fills: the wheel's put leg with real option prices (2024 on) vs the model.
6. Everything together with the live money shares.

Writes results/lab4.md (and daily_lab4.csv).
"""

import io
import json
import math
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import engine as E  # noqa: E402
import universes as U  # noqa: E402
import lab as L  # noqa: E402
import lab2 as L2  # noqa: E402
import lab3 as L3  # noqa: E402

OUT = L.OUT
CACHE = os.path.expanduser("~/.btcache/long")
TRIALS = 60                      # ideas tried across all lab rounds, for the luck adjustment
DIPS = {"kind": "rsi2", "slots": 10, "spy_filter": True, "rsi_buy": 5, "slip": 0.0005}
SWING = {"kind": "breakout", "slots": 10, "spy_filter": True, "entry_days": 55, "exit_days": 20, "slip": 0.0005}


# =========================================================================== helpers

def stats(r):
    r = r.dropna()
    if len(r) < 20:
        return {}
    m = E.metrics(r)
    return {"cagr": m["cagr"], "dd": m["max_dd"], "sharpe": m["sharpe"]}


def fmt(m):
    if not m:
        return "| | |"
    return f"{m['cagr']*100:.1f}% | {m['dd']*100:.1f}% | {m['sharpe']:.2f}"


def bootstrap(r, n=2000, block=20, seed=1):
    """Stationary block bootstrap: rebuild many alternative histories from 20 day chunks of the real one."""
    r = r.dropna().values
    if len(r) < 100:
        return None
    rng = np.random.default_rng(seed)
    T = len(r)
    years = T / 252
    cagr, dd = [], []
    for _ in range(n):
        idx = np.empty(T, dtype=int)
        i = 0
        while i < T:
            start = rng.integers(T)
            ln = rng.geometric(1 / block)
            k = np.arange(start, start + ln) % T
            idx[i:i + ln] = k[:T - i]
            i += ln
        x = r[idx]
        eq = np.cumprod(1 + x)
        cagr.append(eq[-1] ** (1 / years) - 1)
        dd.append((eq / np.maximum.accumulate(eq) - 1).min())
    cagr, dd = np.array(cagr), np.array(dd)
    return {"p5": np.percentile(cagr, 5), "p50": np.percentile(cagr, 50), "p95": np.percentile(cagr, 95),
            "lose": (cagr < 0).mean(), "dd_p5": np.percentile(dd, 5)}


def deflated_sharpe(r, trials=TRIALS, sr_spread=0.5):
    """Bailey and Lopez de Prado: chance the true Sharpe is above zero after picking the best of many tries.
    sr_spread = how much annual Sharpe ratios varied between the ideas tried (about 0.5 in our labs)."""
    from math import erf, sqrt
    r = r.dropna()
    r = r[r != 0] if (r == 0).mean() > 0.5 else r          # part time strategies: judge the days invested
    n = len(r)
    if n < 50 or r.std() == 0:
        return None
    sr = r.mean() / r.std()                                   # per period
    skew, kurt = r.skew(), r.kurt() + 3
    g = 0.5772156649
    from statistics import NormalDist
    nd = NormalDist()
    per = sr_spread / sqrt(252)
    sr0 = per * ((1 - g) * nd.inv_cdf(1 - 1 / trials) + g * nd.inv_cdf(1 - 1 / (trials * math.e)))
    z = (sr - sr0) * sqrt(n - 1) / sqrt(max(1e-12, 1 - skew * sr + (kurt - 1) / 4 * sr ** 2))
    return 0.5 * (1 + erf(z / sqrt(2)))


# =========================================================================== 1. survivorship

def sp500_members(trading_days):
    h = pd.read_csv(os.path.join(HERE, "ref", "sp500_history.csv"))
    h["date"] = pd.to_datetime(h["date"])
    h = h.sort_values("date")
    rows = {d: set(t.split(",")) for d, t in zip(h["date"], h["tickers"])}
    keys = sorted(rows)
    out, k = {}, 0
    for d in trading_days:
        while k + 1 < len(keys) and keys[k + 1] <= d:
            k += 1
        out[d] = rows[keys[k]] if keys[k] <= d else set()
    syms = sorted(set().union(*out.values()))
    m = pd.DataFrame(False, index=trading_days, columns=syms)
    for d, s in out.items():
        m.loc[d, list(s)] = True
    return m


def top_by_dollar_volume(daily, member, n=100):
    dv = pd.DataFrame({s: (daily[s]["c"] * daily[s]["v"]).rolling(60).mean() for s in member.columns if s in daily})
    dv = dv.reindex(member.index)
    dv = dv.where(member[dv.columns])
    rank = dv.rank(axis=1, ascending=False)
    return rank.le(n)


# =========================================================================== 2. long history

def long_daily(sym):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"{sym}.csv")
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < 3 * 86400:
        return pd.read_csv(path, index_col=0, parse_dates=True)
    df = None
    try:
        from urllib.parse import quote
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(sym)}"
        r = requests.get(url, params={"period1": 0, "period2": int(time.time()), "interval": "1d", "events": "div,split"},
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
        j = r.json()["chart"]["result"][0]
        q = j["indicators"]["quote"][0]
        adj = j["indicators"]["adjclose"][0]["adjclose"]
        df = pd.DataFrame({"o": q["open"], "h": q["high"], "l": q["low"], "c": q["close"], "v": q["volume"], "adj": adj},
                          index=pd.to_datetime(j["timestamp"], unit="s").normalize())
        f = df["adj"] / df["c"]
        for k in "ohlc":
            df[k] = df[k] * f
        df["v"] = df["v"].fillna(0)                     # indexes like ^VIX have no volume
        df = df.drop(columns="adj").dropna()
        src = "yahoo"
    except Exception as e:
        print(sym, "yahoo failed:", e, flush=True)
    if df is None or len(df) < 1000:
        r = requests.get("https://stooq.com/q/d/l/", params={"s": f"{sym.lower()}.us", "i": "d"}, timeout=60)
        df = pd.read_csv(io.StringIO(r.text))
        df = df.rename(columns={"Date": "t", "Open": "o", "High": "h", "Low": "l", "Close": "c", "Volume": "v"})
        df = df.set_index(pd.to_datetime(df["t"])).drop(columns="t")
        src = "stooq"
    df = df[~df.index.duplicated()].sort_index()
    df.to_csv(path)
    print(sym, src, df.index[0].date(), len(df), flush=True)
    return df


# =========================================================================== 4. walk forward

def walk_forward(series_by_param, live_key, first_year=2019, look=3):
    """series_by_param: name -> daily returns. Each year pick the best Sharpe of the previous `look` years."""
    df = pd.DataFrame(series_by_param).fillna(0)
    out, picks = [], {}
    for y in range(first_year, df.index[-1].year + 1):
        past = df[(df.index.year >= y - look) & (df.index.year < y)]
        if len(past) < 200:
            continue
        sh = past.mean() / past.std().replace(0, np.nan)
        best = sh.idxmax()
        picks[y] = best
        out.append(df.loc[df.index.year == y, best])
    wf = pd.concat(out)
    live = df.loc[wf.index, live_key]
    return wf, live, picks


# =========================================================================== 5. real option fills

def real_put_leg(D, daily, start="2024-03-01"):
    """Each month, each wheel stock: sell the ~30 day put with strike near 92% (about 0.25 delta) at the real
    closing price minus 3% for the spread, buy back at 50% profit (real daily closes) or hold to expiry; if
    finished in the money, take the loss (assignment then sale). Same trades priced by the backtest model."""
    from alpaca_api import DATA
    api = D.api
    rows = []
    import settings as S
    for sym in S.WHEEL_UNIVERSE:                       # the stocks the bot really trades
        if sym not in daily:
            continue
        c = daily[sym]["c"]
        rv = np.log(c).diff().rolling(20).std() * math.sqrt(252)
        cc = c[c.index >= start]
        firsts = cc.groupby([cc.index.year, cc.index.month]).head(1)
        for d, S in firsts.items():
            d0 = d.date()
            if d0 > date.today() - timedelta(days=50):
                continue
            try:
                cons = api._req("GET", f"{api.base}/v2/options/contracts", params={
                    "underlying_symbols": sym, "type": "put", "status": "inactive",
                    "expiration_date_gte": str(d0 + timedelta(days=25)), "expiration_date_lte": str(d0 + timedelta(days=40)),
                    "strike_price_gte": str(round(S * 0.85, 2)), "strike_price_lte": str(round(S * 0.98, 2)), "limit": 200,
                }).get("option_contracts") or []
            except Exception as e:
                print(sym, d0, e)
                continue
            if not cons:
                continue
            con = min(cons, key=lambda x: (abs(float(x["strike_price"]) - S * 0.92), x["expiration_date"]))
            osym, K, exp = con["symbol"], float(con["strike_price"]), date.fromisoformat(con["expiration_date"])
            try:
                page = api._req("GET", f"{DATA}/v1beta1/options/bars", params={
                    "symbols": osym, "timeframe": "1Day", "start": str(d0), "end": str(exp), "limit": 1000})
            except Exception as e:
                print(sym, d0, e)
                continue
            bars = (page.get("bars") or {}).get(osym) or []
            if not bars or bars[0]["t"][:10] != str(d0):
                continue
            prem = bars[0]["c"] * 0.97
            exit_px, how = None, "expiry"
            for b in bars[1:]:
                if b["c"] * 1.03 <= prem * 0.5:
                    exit_px, how = b["c"] * 1.03, "50% profit"
                    break
            S_exp = c[c.index <= pd.Timestamp(exp)].iloc[-1]
            if exit_px is None:
                exit_px = max(K - S_exp, 0.0)
                how = "assigned" if S_exp < K else "expired"
            real = (prem - exit_px) * 100
            # the model, same contract, same exit rule on modelled prices
            T0 = (exp - d0).days / 365
            sig = lambda dd: max(0.15, rv.loc[:dd].iloc[-1] * 1.1)
            mprem = E.bs(S, K, T0, sig(d), "put") * 0.97
            mexit, mhow = None, "expiry"
            for dd, sx in c[(c.index > d) & (c.index <= pd.Timestamp(exp))].items():
                T = max((exp - dd.date()).days, 0) / 365
                v = E.bs(sx, K, T, sig(dd), "put") * 1.03 if T > 0 else max(K - sx, 0)
                if v <= mprem * 0.5:
                    mexit, mhow = v, "50% profit"
                    break
            if mexit is None:
                mexit = max(K - S_exp, 0.0)
            model = (mprem - mexit) * 100
            rows.append({"date": d0, "symbol": sym, "K": K, "S": S, "real_prem": prem, "model_prem": mprem,
                         "real_pl": real, "model_pl": model, "real_exit": how, "collateral": K * 100})
        print("options", sym, sum(1 for r in rows if r["symbol"] == sym), flush=True)
    return pd.DataFrame(rows)


# =========================================================================== main

def main():
    from data import Data
    D = Data()
    t0 = time.time()
    md = ["# Lab round 4: a tougher backtest", "", f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC", ""]
    series = {}

    # ---------------------------------------------------------------- 1
    base = D.daily(sorted(set(U.LARGE) | set(U.ETFS)))
    spy = base["SPY"][base["SPY"].index >= "2015-01-01"]
    days = spy.index
    member = sp500_members(days)
    print(f"S&P 500 history: {member.shape[1]} tickers since 2015", flush=True)
    all_syms = sorted(set(member.columns) | set(U.LARGE))
    daily = D.daily(all_syms)
    have = [s for s in member.columns if s in daily and len(daily[s]) > 20]
    missing = [s for s in member.columns if s not in have]
    # share of member-days we have data for
    cov = member[have].sum().sum() / max(member.sum().sum(), 1)
    print(f"data for {len(have)} of {member.shape[1]} ({cov:.1%} of member days); {time.time()-t0:.0f}s", flush=True)
    top100 = top_by_dollar_volume(daily, member[have], 100)

    md += ["## 1. Survivorship: the S&P 500 as it really was each day", "",
           f"S&P 500 members since 2015: {member.shape[1]} tickers; Alpaca has prices for {len(have)} "
           f"({cov:.0%} of member days). Missing ones are mostly old tickers that changed name; they slightly "
           "flatter the result still.", "",
           "| strategy | stocks | CAGR | worst drop | Sharpe | before 2023 | 2023 on |", "|---|---|---|---|---|---|---|"]
    uni_large = {s: daily[s] for s in U.LARGE if s in daily}
    uni_pit = {s: daily[s] for s in have}
    for name, p in (("Daily dips", DIPS), ("Swing", SWING)):
        for label, uni, mem in (("today's 100 biggest (old test)", uni_large, None),
                                ("100 most traded S&P members at the time", uni_pit, top100),
                                ("all S&P 500 members at the time", uni_pit, member[have])):
            r, t = E.daily_portfolio(uni, spy, {**p, "member": mem})
            r = r[r.index >= "2016-01-01"]
            key = f"{name} | {label}"
            series[key] = r
            m, mi, mo = stats(r), stats(r[r.index < E.SPLIT]), stats(r[r.index >= E.SPLIT])
            md.append(f"| {name} | {label} | {fmt(m)} | {mi.get('cagr',0)*100:.1f}% | {mo.get('cagr',0)*100:.1f}% |")
            print(key, f"{m['cagr']*100:.1f}%", flush=True)
    md += ["", f"Not found on Alpaca (sample): {', '.join(missing[:40])}", ""]

    # ---------------------------------------------------------------- 2
    md += ["## 2. Long history (free daily data, 1993 on)", "",
           "| strategy | period | CAGR | worst drop | Sharpe | CAGR before 2016 | 2016 on | buy and hold same years |",
           "|---|---|---|---|---|---|---|---|"]
    try:
        LH = {s: long_daily(s) for s in ("SPY", "QQQ", "IWM", "TLT")}
        lspy, lqqq, liwm, ltlt = LH["SPY"], LH["QQQ"], LH["IWM"], LH["TLT"]

        def row(name, r, bench):
            r = r.dropna()
            r = r[r.index >= r.index[0] + pd.Timedelta(days=400)]
            b = bench.reindex(r.index).fillna(0)
            m, a, z, bm = stats(r), stats(r[r.index < "2016-01-01"]), stats(r[r.index >= "2016-01-01"]), stats(b)
            series[f"long | {name}"] = r
            md.append(f"| {name} | {r.index[0].year} to {r.index[-1].year} | {fmt(m)} | {a.get('cagr',0)*100:.1f}% | "
                      f"{z.get('cagr',0)*100:.1f}% | {bm.get('cagr',0)*100:.1f}% (worst {bm.get('dd',0)*100:.0f}%) |")

        row("Calm after the storm (SPY)", L2.calm(lspy)[0], lspy["c"].pct_change())
        pos = lambda df: (df["c"] - df["l"]) / (df["h"] - df["l"]).replace(0, np.nan)
        for nm, df in (("SPY", lspy), ("QQQ", lqqq), ("IWM", liwm)):
            row(f"Overnight weak close ({nm})", L2.overnight(df, pos(df) < 0.25)[0], df["c"].pct_change())
            row(f"Overnight every night ({nm}, baseline)", L2.overnight(df, df["c"].notna())[0], df["c"].pct_change())
        both = lspy.index.intersection(ltlt.index)
        tp = L3.pension(lspy.reindex(both), ltlt.reindex(both))
        w = pd.Series(0.0, index=both)
        rb = pd.Series(both, index=both).groupby(both.to_period("M")).cumcount(ascending=False)
        for d in tp[tp.spread < -0.02].date:
            w[(both >= d) & (both.to_period("M") == d.to_period("M")) & (rb >= 1)] = 1.0
        rp = L.close_to_close(pd.DataFrame({"S": w}), pd.DataFrame({"S": lspy["c"].reindex(both)}), L.ETF)
        row("Pension month end (SPY vs TLT)", rp, lspy["c"].pct_change())
        x = tp
        md += ["", f"Pension months since {both[0].year}: bonds won by 2%+: {int((x.spread < -0.02).sum())} months, "
               f"SPY +{x[x.spread < -0.02].last_days.mean()*100:.2f}% in the last 4 days; stocks won by 2%+: "
               f"{x[x.spread > 0.02].last_days.mean()*100:.2f}%. Before 2016: "
               f"{x[(x.spread < -0.02) & (x.date < '2016-01-01')].last_days.mean()*100:.2f}% vs "
               f"{x[(x.spread > 0.02) & (x.date < '2016-01-01')].last_days.mean()*100:.2f}%."]
        yr = pd.DataFrame({k.split(' | ')[1]: (1 + v).groupby(v.index.year).prod() - 1 for k, v in series.items()
                           if k.startswith("long |") and "baseline" not in k})
        md += ["", "Bad years check (%):", "", "| year | " + " | ".join(yr.columns) + " | SPY |",
               "|---" * (len(yr.columns) + 2) + "|"]
        spy_y = (1 + lspy["c"].pct_change()).groupby(lspy.index.year).prod() - 1
        for y in (2000, 2001, 2002, 2008, 2011, 2015, 2018, 2020, 2022):
            if y in yr.index:
                md.append(f"| {y} | " + " | ".join("" if pd.isna(v) else f"{v*100:.1f}" for v in yr.loc[y]) +
                          f" | {spy_y.get(y, np.nan)*100:.1f} |")
    except Exception as e:
        import traceback
        traceback.print_exc()
        md.append(f"Long history download failed: {e}")
    md.append("")

    # ---------------------------------------------------------------- 3 (+6 inputs)
    def load(f, col):
        try:
            x = pd.read_csv(os.path.join(OUT, f), index_col=0, parse_dates=True)[col]
            return x[x.index >= "2016-01-01"]
        except Exception as e:
            print("missing", f, col, e)
            return None

    pit = lambda n: series.get(f"{n} | 100 most traded S&P members at the time")
    r_sw, _ = E.daily_portfolio(uni_pit, spy, {**SWING, "member": top100, "trend": True, "spy_exit": True})
    series["Swing live rules | 100 most traded"] = r_sw[r_sw.index >= "2016-01-01"]
    live = {
        "Daily dips (no survivorship)": pit("Daily dips"),
        "Swing (no survivorship)": series["Swing live rules | 100 most traded"],
        "IBS mean reversion (SPY)": load("daily_lab9.csv", "IBS mean reversion (SPY)"),
        "Calm after the storm": load("daily_lab.csv", "08 calm after the storm"),
        "Overnight weak close (QQQ)": load("daily_lab2.csv", "QQQ weak close < 25%"),
        "QQQ momentum": load("daily_intraday.csv", "noise_qqq_longshort"),
        "Options wheel (model)": load("daily_wheel.csv", "bot_iv110"),
        "Pension month end (long)": series.get("long | Pension month end (SPY vs TLT)"),
    }
    try:
        hourly = D.crypto_hourly(U.CRYPTO)
        cr, _ = E.crypto(hourly, {"tf": "1D", "rule": "donchian", "entry": 20, "exit": 10})
        # crash buying on the same money: a coin down 8%+ in 4 hours, bought next hour, sold 48 hours later, 1/3 each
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
        # crypto trades every day; fold weekend days into the next stock market day
        nxt = days[np.minimum(days.searchsorted(cr.index), len(days) - 1)]
        cr = (1 + cr).groupby(nxt).prod() - 1
        live["Crypto trend + crash buying"] = cr[cr.index >= "2016-01-01"]
    except Exception as e:
        import traceback
        traceback.print_exc()
    md += ["## 3. How much could be luck", "",
           "Bootstrap: 2,000 alternative histories rebuilt from 20 day chunks of the real one. "
           f"Deflated Sharpe: chance the edge is real after trying about {TRIALS} ideas (above 95% is convincing, "
           "under 50% means it could easily be luck).", "",
           "| strategy | CAGR (real) | 5% worst case CAGR | median | 5% best | chance of losing money | bad case worst drop | deflated Sharpe |",
           "|---|---|---|---|---|---|---|---|"]
    for name, r in live.items():
        if r is None or len(r.dropna()) < 100:
            md.append(f"| {name} | no data | | | | | | |")
            continue
        r = r.dropna()
        b, ds, m = bootstrap(r), deflated_sharpe(r), stats(r)
        md.append(f"| {name} | {m['cagr']*100:.1f}% | {b['p5']*100:.1f}% | {b['p50']*100:.1f}% | {b['p95']*100:.1f}% | "
                  f"{b['lose']*100:.0f}% | {b['dd_p5']*100:.0f}% | {ds*100:.0f}% |" if b and ds is not None else f"| {name} | | | | | | | |")
    md.append("")

    # ---------------------------------------------------------------- 4
    md += ["## 4. Walk forward (settings re-picked every year from the 3 years before)", "",
           "| strategy | walk forward CAGR | Sharpe | fixed live settings CAGR | Sharpe | settings picked by year |",
           "|---|---|---|---|---|---|"]
    try:
        grids = {}
        g = {}
        for rsi in (5, 10, 15):
            for slots in (5, 10):
                r, _ = E.daily_portfolio(uni_pit, spy, {**DIPS, "rsi_buy": rsi, "slots": slots, "member": top100})
                g[f"rsi<{rsi}, {slots} slots"] = r[r.index >= "2016-01-01"]
        grids["Daily dips"] = (g, "rsi<5, 10 slots")
        g = {}
        for en, ex in ((20, 10), (40, 20), (55, 20), (100, 50)):
            r, _ = E.daily_portfolio(uni_pit, spy, {**SWING, "entry_days": en, "exit_days": ex, "member": top100})
            g[f"{en}/{ex}"] = r[r.index >= "2016-01-01"]
        grids["Swing"] = (g, "55/20")
        sp = base["SPY"].reindex(days)
        g = {f"ratio {ra}, hold {h}": L2.calm(sp, ra, h)[0] for ra in (0.5, 0.6, 0.7) for h in (10, 20, 40)}
        grids["Calm after the storm"] = (g, "ratio 0.6, hold 20")
        qq = base["QQQ"].reindex(days)
        posq = (qq["c"] - qq["l"]) / (qq["h"] - qq["l"]).replace(0, np.nan)
        g = {f"below {q:.0%}": L2.overnight(qq, posq < q)[0] for q in (0.2, 0.25, 0.33, 0.5)}
        g["every night"] = L2.overnight(qq, qq["c"].notna())[0]
        grids["Overnight (QQQ)"] = (g, "below 25%")
        for name, (g, key) in grids.items():
            wf, lv, picks = walk_forward(g, key)
            a, b = stats(wf), stats(lv)
            md.append(f"| {name} | {a['cagr']*100:.1f}% | {a['sharpe']:.2f} | {b['cagr']*100:.1f}% | {b['sharpe']:.2f} | "
                      + "; ".join(f"{y}: {p}" for y, p in picks.items()) + " |")
    except Exception as e:
        import traceback
        traceback.print_exc()
        md.append(f"walk forward failed: {e}")
    md.append("")

    # ---------------------------------------------------------------- 5
    md += ["## 5. Option fills: real prices vs the model (put leg, 2024 on)", ""]
    try:
        t = real_put_leg(D, daily)
        t.to_csv(os.path.join(OUT, "lab4_options.csv"), index=False, float_format="%.4g")
        if len(t):
            g = t.groupby("symbol").agg(trades=("real_pl", "size"), real_profit=("real_pl", "sum"),
                                        model_profit=("model_pl", "sum"), real_prem=("real_prem", "mean"),
                                        model_prem=("model_prem", "mean"))
            months = (pd.Timestamp(t.date.max()) - pd.Timestamp(t.date.min())).days / 30.4
            per_year = lambda col: t[col].sum() / t["collateral"].mean() / (months / 12) / len(t.symbol.unique())
            md += [f"{len(t)} real puts. Profit per contract: real ${t.real_pl.sum():,.0f} vs model ${t.model_pl.sum():,.0f}. "
                   f"About {per_year('real_pl')*100:.1f}%/yr real vs {per_year('model_pl')*100:.1f}%/yr model on the cash set aside. "
                   f"Exits: {t.real_exit.value_counts().to_dict()}", "", g.round(2).to_markdown(), ""]
    except Exception as e:
        import traceback
        traceback.print_exc()
        md.append(f"options check failed: {e}")
    md.append("")

    # ---------------------------------------------------------------- 6
    md += ["## 6. Everything together (live money shares, rebalanced daily)", ""]
    shares = {"Daily dips (no survivorship)": 0.14, "Swing (no survivorship)": 0.19, "Calm after the storm": 0.03,
              "Options wheel (model)": 0.10, "QQQ momentum": 0.15, "Crypto trend + crash buying": 0.10,
              "Pension month end (long)": 0.12, "IBS mean reversion (SPY)": 0.10}
    parts = {k: live[k] for k in shares if live.get(k) is not None}
    df = pd.DataFrame(parts).fillna(0)
    df = df[df.index >= "2016-01-01"]
    total = sum(df[k] * shares[k] for k in parts)
    for col in ("QQQ every night (baseline)", "IWM every night (baseline)"):   # day trading money, every night
        ov = load("daily_lab2.csv", col)
        if ov is not None:
            total = total + 0.125 * ov.reindex(total.index).fillna(0)
    try:                                         # idle cash swept into T-bills (BIL as the stand in for SGOV)
        bil = long_daily("BIL")["c"].pct_change().reindex(total.index).fillna(0)
        idle = 0.17 * 0.5 + 0.19 * 0.4 + 0.15 * 0.5          # rough idle shares of dips, swing, pension/calm sleeves
        total = total + idle * bil
        md.append(f"Includes T-bill interest on about {idle:.0%} of the account kept idle (BIL, {stats(bil)['cagr']*100:.1f}%/yr).")
    except Exception as e:
        print("BIL", e)
    series["ALL together"] = total
    m, b = stats(total), bootstrap(total)
    spy_r = spy["c"].pct_change().reindex(total.index)
    sm = stats(spy_r)
    md += [f"Without day trading (stocks in play, unproven) and with crypto only from 2021: CAGR {m['cagr']*100:.1f}%, "
           f"worst drop {m['dd']*100:.1f}%, Sharpe {m['sharpe']:.2f}. SPY: {sm['cagr']*100:.1f}%, {sm['dd']*100:.1f}%, {sm['sharpe']:.2f}.",
           f"Bootstrap: 5% worst case {b['p5']*100:.1f}%/yr, median {b['p50']*100:.1f}%, 5% best {b['p95']*100:.1f}%; "
           f"bad case worst drop {b['dd_p5']*100:.0f}%.", "",
           "Correlation between strategies (daily):", "", pd.DataFrame(parts).corr().round(2).to_markdown(), ""]
    yr = (1 + total).groupby(total.index.year).prod() - 1
    md += ["Per year: " + ", ".join(f"{y} {v*100:.1f}%" for y, v in yr.items()), ""]

    with open(os.path.join(OUT, "lab4.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    pd.DataFrame(series).to_csv(os.path.join(OUT, "daily_lab4.csv"), float_format="%.6g")
    print(f"total {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
