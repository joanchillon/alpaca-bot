"""
Strategy lab: original, less conventional ideas, each tested with fixed rules chosen before looking.

Every idea gives daily returns on its own capital (cash only, no leverage, no shorting unless noted
as an inverse ETF). In sample = before 2023, out of sample = 2023 on. Costs per side:
single stocks 0.05%, ETFs 0.005%, crypto 0.30%.

Writes results/lab.md and results/daily_lab.csv.
Usage: python backtest/lab.py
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
import universes as U  # noqa: E402

OUT = os.environ.get("BT_OUT", os.path.join(os.path.dirname(HERE), "results"))
STK, ETF, CRY = 0.0005, 0.00005, 0.003
SECTORS = ["XLF", "XLE", "XLK", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "SMH"]


# =========================================================================== helpers

def panel(daily, syms, start="2015-01-01"):
    syms = [s for s in syms if s in daily and len(daily[s])]
    f = {k: pd.DataFrame({s: daily[s][k] for s in syms}) for k in "ohlcv"}
    for k in f:
        f[k] = f[k][f[k].index >= start].sort_index()
    return f


def hold_book(sel, n_hold, k):
    """sel: bool frame, True = picked at that close. Equal 1/k per pick, n_hold overlapping cohorts.
    Returns weights held from close t to close t+1."""
    w = sel.astype(float) / k
    book = sum(w.shift(i).fillna(0) for i in range(n_hold)) / n_hold
    return book


def top_k(score, mask, k, ascending=True):
    s = score.where(mask)
    r = s.rank(axis=1, ascending=ascending, method="first")
    return r.le(k) & s.notna()


def close_to_close(w, c, cost):
    ret = c.pct_change()
    w = w.reindex(c.index).fillna(0)
    gross = (w.shift(1) * ret).sum(axis=1)
    turn = (w - w.shift(1)).abs().sum(axis=1)
    return gross - turn.shift(0) * cost


def trade_count(sel):
    return int(sel.sum().sum())


def result(r, n_trades=0, start="2016-01-01"):
    r = r[r.index >= start].fillna(0)
    m = E.split_metrics(r, pd.DataFrame({"ret": [], "date": []}))
    years = max((r.index[-1] - r.index[0]).days / 365.25, 1e-9)
    for part in m.values():
        part.pop("trades", None)
    m["all"]["trades_per_year"] = n_trades / years
    return r, m


# =========================================================================== daily stock ideas

def s_intraday_loser_overnight(P, spy, k=10, thr=-0.02):
    """1. Stocks hammered during the day (vs SPY) bounce overnight: buy the worst k at the close, sell next open."""
    o, c = P["o"], P["c"]
    day = c / o - 1
    rel = day.sub(spy["c"] / spy["o"] - 1, axis=0)
    sel = top_k(rel, rel < thr, k, ascending=True)
    on = o.shift(-1) / c - 1                       # close t -> open t+1
    r = (sel * on).sum(axis=1) / k - sel.sum(axis=1) / k * 2 * STK
    return r.shift(1).fillna(0), trade_count(sel)


def s_overnight_weak_close(spy_df, qtile=0.25):
    """2. Index closed near the day's low (sellers spent) -> hold overnight only."""
    o, h, l, c = spy_df["o"], spy_df["h"], spy_df["l"], spy_df["c"]
    pos = (c - l) / (h - l).replace(0, np.nan)
    sig = pos < qtile
    on = o.shift(-1) / c - 1
    r = (on - 2 * ETF).where(sig, 0)
    return r.shift(1).fillna(0), int(sig.sum())


def s_breadth_washout(P, spy, thr=0.30, hold=5):
    """3. When 30%+ of big stocks close at a 10 day low at once, buy SPY and hold 5 days."""
    c = P["c"]
    low10 = c <= c.rolling(10).min()
    frac = low10.sum(axis=1) / c.notna().sum(axis=1)
    sig = (frac >= thr).astype(float)
    w = sum(sig.shift(i).fillna(0) for i in range(hold)).clip(upper=1)
    r = close_to_close(pd.DataFrame({"SPY": w}), pd.DataFrame({"SPY": spy["c"]}), ETF)
    return r, int(sig.diff().clip(lower=0).sum())


def s_quiet_pullback(P, k=10, hold=5):
    """4. Uptrend stock drifts down 3 days on shrinking volume (no real sellers) -> buy, hold 5 days."""
    c, v = P["c"], P["v"]
    down3 = (c < c.shift(1)) & (c.shift(1) < c.shift(2)) & (c.shift(2) < c.shift(3))
    vdry = (v < v.shift(1)) & (v.shift(1) < v.shift(2)) & (v < v.rolling(20).mean() * 0.8)
    trend = c > c.rolling(100).mean()
    mask = down3 & vdry & trend
    sel = top_k(v / v.rolling(20).mean(), mask, k, ascending=True)
    w = hold_book(sel, hold, k)
    return close_to_close(w, c, STK), trade_count(sel)


def s_residual_reversal(P, spy, k=10, hold=5):
    """5. Biggest 5 day losers versus the market (not absolute), in long uptrends."""
    c = P["c"]
    rel = c.pct_change(5).sub(spy["c"].pct_change(5), axis=0)
    mask = (c > c.rolling(200).mean()) & (rel < -0.05)
    sel = top_k(rel, mask, k, ascending=True)
    w = hold_book(sel, hold, k)
    return close_to_close(w, c, STK), trade_count(sel)


def s_power_day(P, spy, k=10, hold=20):
    """6. 'Power day' (likely news): +4% vs SPY on 2.5x volume, closing near the high -> buy next close, hold 20 days."""
    o, h, l, c, v = P["o"], P["h"], P["l"], P["c"], P["v"]
    rel = c.pct_change().sub(spy["c"].pct_change(), axis=0)
    vol = v / v.rolling(50).mean().shift(1)
    pos = (c - l) / (h - l).replace(0, np.nan)
    sig = (rel > 0.04) & (vol > 2.5) & (pos > 0.75)
    sel = top_k(vol, sig, k, ascending=False).shift(1).fillna(False).astype(bool)   # enter a day later
    w = hold_book(sel, hold, k)
    return close_to_close(w, c, STK), trade_count(sel)


def s_gap_down_open(P, k=10, thr=-0.03):
    """7. Uptrend stock opens 3%+ down -> buy at the open, sell at the close (panic opens get bought)."""
    o, c = P["o"], P["c"]
    gap = o / c.shift(1) - 1
    mask = (gap < thr) & (c.shift(1) > c.rolling(200).mean().shift(1))
    sel = top_k(gap, mask, k, ascending=True)
    oc = c / o - 1
    r = ((sel * oc).sum(axis=1) - sel.sum(axis=1) * 2 * STK) / k
    return r.fillna(0), trade_count(sel)


def s_calm_after_storm(spy_df, hold=20):
    """8. A volatility spike in the last 30 days that has now calmed (5d vol < 60% of 20d vol) -> buy SPY 20 days."""
    c = spy_df["c"]
    r1 = c.pct_change()
    v20, v5 = r1.rolling(20).std(), r1.rolling(5).std()
    spike = (v20 > v20.rolling(252).quantile(0.8)).rolling(30).max() > 0
    sig = (spike & (v5 < 0.6 * v20)).astype(float)
    entries = sig.diff().clip(lower=0)
    w = sum(entries.shift(i).fillna(0) for i in range(hold)).clip(upper=1)
    r = close_to_close(pd.DataFrame({"S": w}), pd.DataFrame({"S": c}), ETF)
    return r, int(entries.sum())


def s_calendar_stack(spy_df):
    """9. Hold SPY only on the turn of the month (last day to 3rd day) and the day before US holidays."""
    c = spy_df["c"]
    idx = c.index
    s = pd.Series(idx, index=idx)
    month = idx.to_period("M")
    rank_fwd = s.groupby(month).cumcount()                    # 0 = first trading day
    rank_back = s.groupby(month).cumcount(ascending=False)     # 0 = last trading day
    gap = pd.Series(idx, index=idx).shift(-1) - pd.Series(idx, index=idx)
    pre_hol = (gap > pd.Timedelta(days=1)) & ~((idx.dayofweek == 4) & (gap == pd.Timedelta(days=3)))
    # weight set at close t earns day t+1: hold days -1, +1, +2, +3 of the month and the day before a holiday
    hold_w = ((rank_back <= 1) | (rank_fwd <= 1) | pre_hol.shift(-1, fill_value=False)).astype(float)
    r = close_to_close(pd.DataFrame({"S": hold_w}), pd.DataFrame({"S": c}), ETF)
    return r, int(hold_w.diff().clip(lower=0).sum())


def s_four_asset_rotation(daily):
    """10. Each week hold the best of SPY, QQQ, TLT, GLD by 3 month return per unit of risk; cash if none positive."""
    syms = ["SPY", "QQQ", "TLT", "GLD"]
    c = pd.DataFrame({s: daily[s]["c"] for s in syms}).dropna()
    r1 = c.pct_change()
    score = c.pct_change(63) / (r1.rolling(63).std() * np.sqrt(63))
    fri = c.index.dayofweek == 4
    best = score.idxmax(axis=1, skipna=True) if False else score.fillna(-9).idxmax(axis=1)
    pick = best.where(score.max(axis=1) > 0, "CASH").where(fri)
    pick = pick.ffill().fillna("CASH")
    w = pd.DataFrame({s: (pick == s).astype(float) for s in syms})
    return close_to_close(w, c, ETF), int((pick != pick.shift()).sum())


def s_high_quiet(P, spy, k=10):
    """11. Near 52 week high AND the calmest: lowest 60d volatility within 3% of the high, weekly rebalance."""
    c = P["c"]
    near = c >= 0.97 * c.rolling(252).max()
    vol = c.pct_change().rolling(60).std()
    up = (spy["c"] > spy["c"].rolling(200).mean()).reindex(c.index).fillna(False)
    sel = top_k(vol, near.mul(up, axis=0).astype(bool), k, ascending=True)
    fri = pd.Series(c.index.dayofweek == 4, index=c.index)
    w = (sel.astype(float) / k).where(fri, np.nan).ffill().fillna(0)
    return close_to_close(w, c, STK), int(sel[fri].sum().sum())


def s_strong_weekly_loser(P, spy, k=10, hold=5):
    """12. Leaders that had a bad week: top 30% 6 month momentum, worst 5 day return, hold a week."""
    c = P["c"]
    mom = c.shift(5) / c.shift(126) - 1
    leader = mom.rank(axis=1, pct=True) >= 0.7
    up = (spy["c"] > spy["c"].rolling(200).mean()).reindex(c.index).fillna(False)
    sel = top_k(c.pct_change(5), leader.mul(up, axis=0).astype(bool), k, ascending=True)
    w = hold_book(sel, hold, k)
    return close_to_close(w, c, STK), trade_count(sel)


def s_weekend_fear(spy_df, thr=-0.01):
    """13. SPY falls 1%+ on Friday -> buy the Friday close, sell the Monday close (weekend fear overdone)."""
    c = spy_df["c"]
    sig = (c.pct_change() < thr) & (c.index.dayofweek == 4)
    w = sig.astype(float)
    return close_to_close(pd.DataFrame({"S": w}), pd.DataFrame({"S": c}), ETF), int(sig.sum())


def s_sector_laggard(daily, spy, hold=5):
    """14. Buy the worst sector ETF of the last 5 days (sectors snap back), only in bull markets."""
    c = pd.DataFrame({s: daily[s]["c"] for s in SECTORS if s in daily})
    up = (spy["c"] > spy["c"].rolling(200).mean()).reindex(c.index).fillna(False)
    sel = top_k(c.pct_change(5), pd.DataFrame(True, index=c.index, columns=c.columns).mul(up, axis=0).astype(bool),
                1, ascending=True)
    w = hold_book(sel, hold, 1)
    return close_to_close(w, c, ETF), trade_count(sel)


# =========================================================================== intraday ideas (5 min bars)

def _days(df5):
    for d, x in df5.groupby(df5.index.normalize()):
        if len(x) >= 70:
            yield d, x


def s_lunch_dip(df5, thr=-0.006):
    """15. Index down 0.6%+ from the open by noon -> buy at noon, sell at 15:55 (afternoon dip buyers)."""
    out, n, prev = {}, 0, None
    for d, x in _days(df5):
        t = x.index.hour * 60 + x.index.minute
        noon = x[t == 11 * 60 + 55]
        last = x[t == 15 * 60 + 50]
        r = 0.0
        if len(noon) and len(last):
            p = noon["c"].iloc[0]
            if p / x["o"].iloc[0] - 1 < thr:
                r = last["c"].iloc[0] / p - 1 - 2 * ETF
                n += 1
        out[d] = r
    return pd.Series(out), n


def s_gap_fade(df5, daily_df, thr=0.005, short=False):
    """16. Index gaps 0.5%+ -> fade it at 9:35 toward yesterday's close; out at the fill or 11:00."""
    pc = daily_df["c"].shift(1)
    pc.index = pc.index.normalize()
    out, n = {}, 0
    for d, x in _days(df5):
        r = 0.0
        prev = pc.get(d)
        if prev is not None and not np.isnan(prev):
            gap = x["o"].iloc[0] / prev - 1
            t = x.index.hour * 60 + x.index.minute
            after = x[(t >= 575) & (t < 660)]
            entry = x["c"].iloc[0]
            if gap < -thr and len(after):
                hit = after[after["h"] >= prev]
                ex = prev if len(hit) else after["c"].iloc[-1]
                r = ex / entry - 1 - 2 * ETF
                n += 1
            elif short and gap > thr and len(after):
                hit = after[after["l"] <= prev]
                ex = prev if len(hit) else after["c"].iloc[-1]
                r = entry / ex - 1 - 2 * ETF        # inverse ETF approximation
                n += 1
        out[d] = r
    return pd.Series(out), n


def s_afternoon_breakout(df5):
    """17. After 13:00, price clears the morning (9:30-12:00) high -> buy; stop at the morning midpoint, out 15:55."""
    out, n = {}, 0
    for d, x in _days(df5):
        t = x.index.hour * 60 + x.index.minute
        morn = x[t < 720]
        pm = x[(t >= 780) & (t <= 950)]
        r = 0.0
        if len(morn) and len(pm):
            mh, ml = morn["h"].max(), morn["l"].min()
            mid = (mh + ml) / 2
            inpos, entry = False, None
            if x[(t >= 720) & (t < 780)]["h"].max() > mh:
                out[d] = 0.0           # already broke at lunch: skip
                continue
            for _, b in pm.iterrows():
                if not inpos and b["h"] > mh:
                    entry = max(mh + 0.01, b["o"])
                    inpos = True
                    if b["l"] <= mid:
                        r = mid / entry - 1
                        break
                    continue
                if inpos and b["l"] <= mid:
                    r = mid / entry - 1
                    break
            else:
                if inpos:
                    r = pm["c"].iloc[-1] / entry - 1
            if inpos:
                r -= 2 * ETF
                n += 1
        out[d] = r
    return pd.Series(out), n


# =========================================================================== crypto ideas (UTC daily from hourly)

def crypto_daily(hourly):
    out = {}
    for s, df in hourly.items():
        x = df.resample("1D").agg({"o": "first", "h": "max", "l": "min", "c": "last", "v": "sum"}).dropna()
        if s == "SOL/USD":
            x = x[x.index >= "2024-09-01"]
        out[s] = x
    return out


def s_crypto_weekend(cd):
    """18. Bitcoin only from Friday close to Sunday close (weekend retail flows)."""
    c = cd["BTC/USD"]["c"]
    w = pd.Series((c.index.dayofweek == 4) | (c.index.dayofweek == 5), index=c.index).astype(float)
    return close_to_close(pd.DataFrame({"B": w}), pd.DataFrame({"B": c}), CRY), int((c.index.dayofweek == 4).sum())


def s_crypto_hours(hourly):
    """19. Raw pattern mining: the best 6 UTC hours for Bitcoin, picked on 2021-2022, held only then after."""
    c = hourly["BTC/USD"]["c"]
    r = c.pct_change().dropna()
    ins = r[r.index < E.SPLIT]
    by_hour = ins.groupby(ins.index.hour).mean()
    window = {h: sum(by_hour.get((h + i) % 24, 0) for i in range(6)) for h in range(24)}
    h0 = max(window, key=window.get)                 # best 6 hour block in a row: one round trip a day
    best = [(h0 + i) % 24 for i in range(6)]
    held = r.where(r.index.hour.isin(best), 0.0)
    entries = pd.Series(r.index.hour.isin(best), index=r.index).astype(int).diff().clip(lower=0)
    held = held - entries * 2 * CRY
    daily = (1 + held).groupby(held.index.normalize()).prod() - 1
    no_cost = (1 + r.where(r.index.hour.isin(best), 0.0)).groupby(r.index.normalize()).prod() - 1
    return daily, int(entries.sum()), no_cost, best


def s_crypto_laggard(cd, hold=7):
    """20. When BTC is rising but ETH or SOL is 5%+ behind over 7 days, buy the laggard for a week (catch up)."""
    c = pd.DataFrame({s: cd[s]["c"] for s in cd}).dropna(how="all")
    m7 = c.pct_change(7)
    gap = m7.sub(m7["BTC/USD"], axis=0)
    mask = (gap < -0.05) & (m7["BTC/USD"] > 0).values[:, None]
    mask["BTC/USD"] = False
    sel = top_k(gap, mask, 1, ascending=True)
    w = hold_book(sel, hold, 1)
    return close_to_close(w, c, CRY), trade_count(sel)


def s_crypto_volume_up(cd, hold=10):
    """21. A coin up on a day with 2x its usual volume (new buyers arriving) -> hold 10 days."""
    c = pd.DataFrame({s: cd[s]["c"] for s in cd})
    v = pd.DataFrame({s: cd[s]["v"] for s in cd})
    sig = (c.pct_change() > 0.03) & (v > 2 * v.rolling(30).mean().shift(1))
    sel = sig.fillna(False)
    w = hold_book(sel, hold, len(c.columns))
    return close_to_close(w, c, CRY), trade_count(sel)


# =========================================================================== main

def main():
    os.makedirs(OUT, exist_ok=True)
    from data import Data
    D = Data()
    t0 = time.time()
    daily = D.daily(sorted(set(U.LARGE) | set(U.ETFS)))
    spy = daily["SPY"][daily["SPY"].index >= "2015-01-01"]
    P = panel(daily, U.LARGE)
    spy = spy.reindex(P["c"].index)
    print(f"daily data {time.time() - t0:.0f}s", flush=True)

    res, dailies, notes = {}, {}, {}

    def run(name, fn):
        t1 = time.time()
        try:
            out = fn()
            r, n = out[0], out[1]
            r, m = result(r, n)
            res[name], dailies[name] = m, r
            a, i, o = m["all"], m["in"], m["out"]
            print(f"{name}: all {a['cagr']*100:.1f}% DD {a['max_dd']*100:.1f}% in {i.get('cagr',0)*100:.1f}% "
                  f"out {o.get('cagr',0)*100:.1f}% ({time.time()-t1:.0f}s)", flush=True)
            if len(out) > 2:
                notes[name] = out[2:]
        except Exception as e:
            traceback.print_exc()
            notes[name] = (f"FAILED {e}",)

    run("01 intraday losers, overnight bounce", lambda: s_intraday_loser_overnight(P, spy))
    run("02 SPY overnight after weak close", lambda: s_overnight_weak_close(spy))
    run("02b QQQ overnight after weak close", lambda: s_overnight_weak_close(daily["QQQ"].reindex(P["c"].index)))
    run("03 breadth washout buys SPY", lambda: s_breadth_washout(P, spy))
    run("04 quiet pullback (volume dry up)", lambda: s_quiet_pullback(P))
    run("05 losers vs market in uptrends", lambda: s_residual_reversal(P, spy))
    run("06 power day drift", lambda: s_power_day(P, spy))
    run("07 gap down open, sell close", lambda: s_gap_down_open(P))
    run("08 calm after the storm", lambda: s_calm_after_storm(spy))
    run("09 calendar stack", lambda: s_calendar_stack(spy))
    run("10 four asset rotation", lambda: s_four_asset_rotation(daily))
    run("11 near high and calmest", lambda: s_high_quiet(P, spy))
    run("12 leaders with a bad week", lambda: s_strong_weekly_loser(P, spy))
    run("13 weekend fear", lambda: s_weekend_fear(spy))
    run("14 worst sector bounces", lambda: s_sector_laggard(daily, spy))

    print("intraday...", flush=True)
    i5 = D.intraday(["SPY", "QQQ"])
    for sym in ("SPY", "QQQ"):
        run(f"15 lunch dip {sym}", lambda: s_lunch_dip(i5[sym]))
        run(f"16 gap down fade {sym}", lambda: s_gap_fade(i5[sym], daily[sym]))
        run(f"16b gap fade both ways {sym}", lambda: s_gap_fade(i5[sym], daily[sym], short=True))
        run(f"17 afternoon breakout {sym}", lambda: s_afternoon_breakout(i5[sym]))

    print("crypto...", flush=True)
    hourly = D.crypto_hourly(U.CRYPTO)
    cd = crypto_daily(hourly)
    run("18 bitcoin weekends only", lambda: s_crypto_weekend(cd))
    run("19 bitcoin best hours (mined)", lambda: s_crypto_hours(hourly))
    run("20 crypto laggard catch up", lambda: s_crypto_laggard(cd))
    run("21 crypto volume surge", lambda: s_crypto_volume_up(cd))

    # how much each overlaps what the bot already runs
    ref = {"SPY": spy["c"].pct_change()}
    try:
        dd = pd.read_csv(os.path.join(OUT, "daily_daily.csv"), index_col=0, parse_dates=True)
        sw = pd.read_csv(os.path.join(OUT, "daily_swing.csv"), index_col=0, parse_dates=True)
        ref["dips"] = dd["stocks_10_spy_rsi5"] if "stocks_10_spy_rsi5" in dd else dd.iloc[:, 0]
        ref["swing"] = sw.iloc[:, 0]
    except Exception:
        pass

    sr = spy["c"].pct_change().dropna()
    bench = E.metrics(sr[sr.index >= "2016-01-01"])
    md = ["# Strategy lab", "", f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC. In sample before 2023, out of sample after. "
          "Rules fixed before testing. Costs: stocks 0.05%/side, ETFs 0.005%, crypto 0.30%.", "",
          f"SPY buy and hold: CAGR {bench['cagr']*100:.1f}%, worst drop {bench['max_dd']*100:.1f}%, Sharpe {bench['sharpe']:.2f}", "",
          "| idea | CAGR | worst drop | Sharpe | CAGR in | CAGR out | Sharpe in | Sharpe out | time invested | trades/yr | corr SPY | corr dips | corr swing |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, m in res.items():
        a, i, o = m["all"], m["in"], m["out"]
        r = dailies[name]
        cors = []
        for k in ("SPY", "dips", "swing"):
            if k in ref:
                x = pd.concat([r, ref[k]], axis=1).dropna()
                x = x[(x.iloc[:, 0] != 0)]
                cors.append(f"{x.corr().iloc[0, 1]:.2f}" if len(x) > 30 else "")
            else:
                cors.append("")
        md.append(f"| {name} | {a['cagr']*100:.1f}% | {a['max_dd']*100:.1f}% | {a['sharpe']:.2f} | "
                  f"{i.get('cagr',0)*100:.1f}% | {o.get('cagr',0)*100:.1f}% | {i.get('sharpe',0):.2f} | {o.get('sharpe',0):.2f} | "
                  f"{a['exposure']*100:.0f}% | {a['trades_per_year']:.0f} | " + " | ".join(cors) + " |")
    md.append("")
    for name, extra in notes.items():
        md.append(f"- {name}: {extra if 'FAILED' in str(extra) else ''}")
        if name.startswith("19") and len(extra) == 2:
            nc = extra[0]
            mnc = E.split_metrics(nc[nc.index >= '2021-01-01'], pd.DataFrame({'ret': [], 'date': []}))
            md.append(f"  best hours UTC {sorted(extra[1])}; without fees: CAGR in {mnc['in'].get('cagr',0)*100:.1f}%, "
                      f"out {mnc['out'].get('cagr',0)*100:.1f}%")
    yr = pd.DataFrame({n: (1 + r).groupby(r.index.year).prod() - 1 for n, r in dailies.items()})
    md.append("\nPer year (%):\n\n" + "| idea | " + " | ".join(str(y) for y in yr.index) + " |\n|---" * 1
              + "|---" * len(yr.index) + "|")
    for n in yr.columns:
        md.append(f"| {n} | " + " | ".join("" if pd.isna(v) else f"{v*100:.1f}" for v in yr[n]) + " |")
    with open(os.path.join(OUT, "lab.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    pd.DataFrame(dailies).to_csv(os.path.join(OUT, "daily_lab.csv"), float_format="%.6g")
    print(f"total {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
