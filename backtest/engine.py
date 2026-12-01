"""
Backtest engines. Every engine returns (daily_returns: pd.Series, trades: pd.DataFrame).
Daily returns are on the capital given to that strategy (no leverage, cash only).
"""

import math

import numpy as np
import pandas as pd

SPLIT = pd.Timestamp("2023-01-01")      # before = in sample (used to choose rules), after = out of sample (check)


# =========================================================================== indicators

def rsi(c, n):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def atr(df, n=14):
    pc = df["c"].shift()
    tr = pd.concat([df["h"] - df["l"], (df["h"] - pc).abs(), (df["l"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


# =========================================================================== metrics

def metrics(r, trades=None):
    r = r.dropna()
    if len(r) < 2:
        return {}
    eq = (1 + r).cumprod()
    years = max((r.index[-1] - r.index[0]).days / 365.25, 1e-9)
    cagr = eq.iloc[-1] ** (1 / years) - 1
    dd = (eq / eq.cummax() - 1).min()
    sd = r.std()
    out = {"cagr": cagr, "total": eq.iloc[-1] - 1, "max_dd": dd,
           "sharpe": r.mean() / sd * math.sqrt(252) if sd > 0 else 0.0,
           "calmar": cagr / abs(dd) if dd < 0 else 0.0,
           "exposure": float((r != 0).mean())}
    if trades is not None and len(trades):
        t = trades["ret"]
        wins, losses = t[t > 0].sum(), -t[t < 0].sum()
        out.update(trades=len(t), trades_per_year=len(t) / years, win_rate=float((t > 0).mean()),
                   avg_trade=float(t.mean()), profit_factor=float(wins / losses) if losses > 0 else float("inf"))
    else:
        out.update(trades=0, trades_per_year=0, win_rate=0, avg_trade=0, profit_factor=0)
    return out


def split_metrics(r, trades):
    tin = trades[trades["date"] < SPLIT] if len(trades) else trades
    tout = trades[trades["date"] >= SPLIT] if len(trades) else trades
    return {"all": metrics(r, trades), "in": metrics(r[r.index < SPLIT], tin), "out": metrics(r[r.index >= SPLIT], tout)}


# =========================================================================== daily portfolio (daily dips, swing)

def daily_portfolio(data, spy, p):
    """
    Generic end of day portfolio: equal slots, enter/exit at the close (the bot trades at about 15:45).
    p: dict with kind ('rsi2' | 'breakout' | 'momentum'), slots, slip, plus rule numbers.
    """
    kind = p["kind"]
    slots = p["slots"]
    slip = p.get("slip", 0.0005)
    dates = spy.index
    spy_c = spy["c"]
    spy_ok = (spy_c > spy_c.rolling(200).mean()).reindex(dates).fillna(False)
    feats = {}
    for s, df in data.items():
        df = df.reindex(dates)
        c = df["c"]
        f = pd.DataFrame(index=dates)
        f["c"] = c
        f["ok"] = c.notna()
        f["sma200"] = c.rolling(200).mean()
        f["sma5"] = c.rolling(5).mean()
        f["atr"] = atr(df.ffill(), 14)
        if kind == "rsi2":
            f["rsi"] = rsi(c, 2)
            cond = (c > f["sma200"]) & (f["rsi"] < p["rsi_buy"])
            if p.get("below_sma5"):
                cond &= c < f["sma5"]
            if p.get("spy_filter"):
                cond &= spy_ok
            f["entry"] = cond
            f["score"] = f["rsi"]                      # lowest RSI first
        elif kind == "breakout":
            n = p["entry_days"]
            hi = c.rolling(n).max().shift()
            f["exit_low"] = c.rolling(p["exit_days"]).min().shift()
            cond = c > hi
            if p.get("trend"):
                cond &= c.rolling(50).mean() > f["sma200"]
            if p.get("spy_filter"):
                cond &= spy_ok
            f["entry"] = cond
            f["score"] = -(c / c.shift(63) - 1)        # strongest 3 month momentum first
        elif kind == "momentum":
            f["mom"] = c.shift(21) / c.shift(252) - 1   # 12 month return skipping the last month
            f["above"] = c > c.rolling(100).mean()
        feats[s] = f

    syms = list(feats)
    C = pd.DataFrame({s: feats[s]["c"] for s in syms})
    equity = 1.0
    cash = 1.0
    pos = {}   # sym -> dict(shares, entry, date, peak, i)
    rets, trades = [], []
    prev_eq = 1.0
    month = None
    for i, d in enumerate(dates):
        px = C.iloc[i]
        # ------- exits
        if kind != "momentum":
            for s in list(pos):
                f = feats[s].iloc[i]
                if not f["ok"]:
                    continue
                ps = pos[s]
                c = f["c"]
                ps["peak"] = max(ps["peak"], c)
                held = i - ps["i"]
                why = None
                if kind == "rsi2":
                    if c > f["sma5"]:
                        why = "above sma5"
                    elif p.get("max_hold") and held >= p["max_hold"]:
                        why = "max hold"
                    elif p.get("stop") and c < ps["entry"] * (1 - p["stop"]):
                        why = "stop"
                else:
                    if c < f["exit_low"]:
                        why = "channel low"
                    elif p.get("atr_stop") and c < ps["peak"] - p["atr_stop"] * f["atr"]:
                        why = "atr trail"
                    elif p.get("spy_exit") and not spy_ok.iloc[i]:
                        why = "market filter"
                if why:
                    val = ps["shares"] * c * (1 - slip)
                    cash += val
                    trades.append({**ps["rec"], "exit_date": d, "exit": c, "why": why, "days": held,
                                   "ret": c * (1 - slip) / (ps["entry"] * (1 + slip)) - 1})
                    del pos[s]
        else:
            if d.month != month:          # monthly rebalance on the first trading day
                month = d.month
                ranked = []
                if spy_ok.iloc[i] or not p.get("spy_filter"):
                    for s in syms:
                        f = feats[s].iloc[i]
                        if f["ok"] and f["above"] and not np.isnan(f["mom"]):
                            ranked.append((f["mom"], s))
                    ranked.sort(reverse=True)
                keep = {s for _, s in ranked[:slots]}
                for s in list(pos):
                    if s not in keep and feats[s].iloc[i]["ok"]:
                        ps = pos[s]
                        c = px[s]
                        cash += ps["shares"] * c * (1 - slip)
                        trades.append({**ps["rec"], "exit_date": d, "exit": c, "why": "rebalance", "days": i - ps["i"],
                                       "ret": c * (1 - slip) / (ps["entry"] * (1 + slip)) - 1})
                        del pos[s]
                mv = cash + sum(ps["shares"] * (px[s] if not np.isnan(px[s]) else ps["last"]) for s, ps in pos.items())
                for _, s in ranked[:slots]:
                    if s in pos:
                        continue
                    c = px[s]
                    size = min(mv / slots, cash)
                    if size <= 0 or np.isnan(c):
                        continue
                    pos[s] = {"shares": size / (c * (1 + slip)), "entry": c, "i": i, "peak": c, "last": c,
                              "rec": {"date": d, "symbol": s, "entry_px": c, "score": feats[s].iloc[i]["mom"],
                                      "spy_up": bool(spy_ok.iloc[i])}}
                    cash -= size
        # ------- entries
        if kind != "momentum" and len(pos) < slots:
            cands = []
            for s in syms:
                if s in pos:
                    continue
                f = feats[s].iloc[i]
                if f["ok"] and f["entry"]:
                    cands.append((f["score"], s, f))
            cands.sort(key=lambda x: x[0])
            mv = cash + sum(ps["shares"] * (px[s] if not np.isnan(px[s]) else ps["last"]) for s, ps in pos.items())
            for score, s, f in cands[:slots - len(pos)]:
                c = f["c"]
                size = min(mv / slots, cash)
                if size <= mv / slots * 0.5:
                    break
                rec = {"date": d, "symbol": s, "entry_px": c, "score": score,
                       "dist_sma200": c / f["sma200"] - 1 if f["sma200"] else np.nan,
                       "atr_pct": f["atr"] / c, "spy_up": bool(spy_ok.iloc[i])}
                if kind == "rsi2":
                    rec["rsi"] = f["rsi"]
                pos[s] = {"shares": size / (c * (1 + slip)), "entry": c, "i": i, "peak": c, "last": c, "rec": rec}
                cash -= size
        # ------- mark to market
        for s, ps in pos.items():
            if not np.isnan(px[s]):
                ps["last"] = px[s]
        equity = cash + sum(ps["shares"] * ps["last"] for ps in pos.values())
        rets.append(equity / prev_eq - 1)
        prev_eq = equity
    r = pd.Series(rets, index=dates)
    t = pd.DataFrame(trades)
    return r, t


# =========================================================================== opening range breakout

def _day_matrix(df5):
    """5 min bars -> dict of (days x 78) arrays, NaN where a bar is missing."""
    idx = df5.index
    day = idx.normalize()
    col = ((idx.hour * 60 + idx.minute) - 570) // 5
    days = pd.DatetimeIndex(sorted(set(day)))
    row = days.get_indexer(day)
    out = {}
    for k in "ohlcv":
        m = np.full((len(days), 78), np.nan)
        m[row, col] = df5[k].to_numpy()
        out[k] = m
    return days, out


def orb_prepare(intraday, daily):
    """Per symbol-day features shared by all ORB variants."""
    prep = {}
    for s, df5 in intraday.items():
        if s not in daily or len(df5) < 1000:
            continue
        days, m = _day_matrix(df5)
        dd = daily[s]
        a = atr(dd, 14).shift().reindex(days)       # yesterday's ATR (known before the open)
        prev_c = dd["c"].shift().reindex(days)
        prep[s] = {"days": days, "m": m, "atr": a.to_numpy(), "prev_c": prev_c.to_numpy()}
    return prep


def _orb_rec(x, s, d, j, entry, ex, stop, why, dist, r, hi, lo, o, slip, spy_up):
    day = x["days"][d]
    return {"date": day, "symbol": s, "entry_time": f"{(570 + 5 * j) // 60}:{(570 + 5 * j) % 60:02d}",
            "entry": entry, "exit": ex, "why": why, "ret": ex * (1 - slip) / (entry * (1 + slip)) - 1,
            "r": (ex - entry) / dist, "stop_pct": dist / entry, "rv": r["rv"], "atr_pct": x["atr"][d] / entry,
            "gap": o[d, 0] / x["prev_c"][d] - 1, "or_range": (hi - lo) / hi, "spy_up": bool(spy_up.get(day, False))}


def orb(prep, spy, p):
    """
    Long only opening range breakout. Picks the top N 'stocks in play' each morning by
    relative volume, then enters if price breaks the opening range high.
    """
    k = p["or_min"] // 5
    last_entry = (p.get("entry_end", 870) - 570) // 5      # 14:30 by default
    eod = (p.get("exit_at", 945) - 570) // 5                # 15:45 by default
    slip = p.get("slip", 0.0003)
    rows = []
    for s, x in prep.items():
        o, h, l, c, v = (x["m"][key] for key in "ohlcv")
        or_hi = np.nanmax(h[:, :k], axis=1)
        or_lo = np.nanmin(l[:, :k], axis=1)
        or_open = o[:, 0]
        or_close = c[:, k - 1]
        or_vol = np.nansum(v[:, :k], axis=1)
        rv = or_vol / pd.Series(or_vol).rolling(14).mean().shift().to_numpy()
        a = x["atr"]
        price = or_close
        ok = (~np.isnan(or_hi)) & (~np.isnan(a)) & (price > p.get("min_price", 5)) & (a > p.get("min_atr", 0.5))
        if p.get("up_only", True):
            ok &= or_close > or_open
        for d in np.nonzero(ok)[0]:
            rows.append((x["days"][d], s, rv[d], d))
    cand = pd.DataFrame(rows, columns=["date", "symbol", "rv", "d"])
    cand = cand[cand["rv"] > p.get("min_rv", 1.0)]
    cand = cand.sort_values(["date", "rv"], ascending=[True, False]).groupby("date").head(p["top_n"])

    spy_c = spy["c"]
    spy_up = (spy_c > spy_c.rolling(200).mean()).shift()      # yesterday's close vs 200 day average
    trades = []
    for s, grp in cand.groupby("symbol"):
        x = prep[s]
        o, h, l, c, v = (x["m"][key] for key in "ohlcv")
        for _, r in grp.iterrows():
            d = r["d"]
            hi = np.nanmax(h[d, :k])
            lo = np.nanmin(l[d, :k])
            if p.get("entry") == "close_next":           # what the live bot does: a 5 min close above, buy next bar
                trig = np.nonzero(c[d, k:last_entry] > hi)[0]
                if not len(trig):
                    continue
                j = k + trig[0] + 1
                if j >= eod or np.isnan(o[d, j]):
                    continue
                entry = o[d, j]
                start = j
            else:                                         # stop order resting at the range high
                trig = np.nonzero(h[d, k:last_entry] > hi)[0]
                if not len(trig):
                    continue
                j = k + trig[0]
                entry = max(hi, o[d, j]) if not np.isnan(o[d, j]) else hi
                start = j
            if p.get("max_ext") and entry > hi * (1 + p["max_ext"]):
                continue
            if p["stop"] == "or_low":
                stop = lo
            else:
                stop = entry - p["stop"] * x["atr"][d]
            dist = entry - stop
            if dist <= 0:
                continue
            target = entry + p["target"] * dist if p.get("target") else np.inf
            if p.get("entry") != "close_next":
                # inside the entry bar we can't tell if the low came before or after the breakout:
                # count a stop there only if the bar closed below it, then check from the next bar
                if c[d, j] <= stop:
                    trades.append(_orb_rec(x, s, d, j, entry, stop, stop, "stop", dist, r, hi, lo, o, slip, spy_up))
                    continue
                start = j + 1
            lows = l[d, start:eod + 1]
            highs = h[d, start:eod + 1]
            opens = o[d, start:eod + 1]
            hit_s = np.nonzero(lows <= stop)[0]
            hit_t = np.nonzero(highs >= target)[0]
            fs = hit_s[0] if len(hit_s) else 10 ** 6
            ft = hit_t[0] if len(hit_t) else 10 ** 6
            if fs == 10 ** 6 and ft == 10 ** 6:
                ex = c[d, eod]
                if np.isnan(ex):
                    ex = c[d, :eod + 1][~np.isnan(c[d, :eod + 1])][-1]
                why = "eod"
            elif fs <= ft:
                op = opens[fs]
                ex = min(stop, op) if not np.isnan(op) and fs > 0 else stop
                why = "stop"
            else:
                op = opens[ft]
                ex = max(target, op) if not np.isnan(op) and ft > 0 else target
                why = "target"
            trades.append(_orb_rec(x, s, d, j, entry, ex, stop, why, dist, r, hi, lo, o, slip, spy_up))
    t = pd.DataFrame(trades)
    dates = spy.index[spy.index >= (t["date"].min() if len(t) else spy.index[0])]
    if not len(t):
        return pd.Series(0.0, index=dates), t
    # size: risk 1% of capital per trade (stop distance), capped at 1/N of capital each
    t["weight"] = np.minimum(p.get("risk", 0.01) / t["stop_pct"], 1.0 / p["top_n"])
    t["contrib"] = t["weight"] * t["ret"]
    r = t.groupby("date")["contrib"].sum().reindex(dates).fillna(0.0)
    return r, t


# =========================================================================== crypto

def crypto(hourly, p):
    """Each coin gets an equal share. Signals on bar close, filled at that close, fees each side."""
    fee = p.get("fee", 0.0025) + p.get("slip", 0.0005)
    series = []
    trades = []
    for s, df in hourly.items():
        c = df["c"]
        start = BAD_DATA_BEFORE.get(s)
        if start is not None:
            c = c[c.index >= start]
        if p["tf"] == "1D":
            c = c.resample("1D").last().dropna()
        if p["rule"] == "ema_trend":
            e1, e2, e3 = (c.ewm(span=n, adjust=False).mean() for n in (p["fast"], p["slow"], p["trend"]))
            want_in = (e1 > e2) & (c > e3)
            want_out = e1 < e2
        elif p["rule"] == "ema_cross":
            e1, e2 = (c.ewm(span=n, adjust=False).mean() for n in (p["fast"], p["slow"]))
            want_in, want_out = e1 > e2, e1 < e2
        elif p["rule"] == "above_sma":
            m = c.rolling(p["n"]).mean()
            want_in, want_out = c > m, c < m
        elif p["rule"] == "donchian":
            want_in = c > c.rolling(p["entry"]).max().shift()
            want_out = c < c.rolling(p["exit"]).min().shift()
        elif p["rule"] == "hold":
            want_in, want_out = pd.Series(True, index=c.index), pd.Series(False, index=c.index)
        pos = np.zeros(len(c))
        state = 0
        wi, wo = want_in.to_numpy(), want_out.to_numpy()
        for i in range(len(c)):
            if state == 0 and wi[i]:
                state = 1
            elif state == 1 and wo[i]:
                state = 0
            pos[i] = state
        pos = pd.Series(pos, index=c.index)
        ret = c.pct_change().fillna(0)
        held = pos.shift().fillna(0)
        change = pos.diff().abs().fillna(pos.iloc[0])
        r = held * ret - change * fee
        daily = (1 + r).resample("1D").prod() - 1
        series.append(daily.rename(s))
        # trades
        entries = c.index[(pos.diff() == 1).to_numpy()]
        exits = c.index[(pos.diff() == -1).to_numpy()]
        for e in entries:
            x = exits[exits > e]
            xe = x[0] if len(x) else c.index[-1]
            trades.append({"date": e.normalize(), "symbol": s, "entry": c[e], "exit": c[xe],
                           "days": (xe - e).total_seconds() / 86400,
                           "ret": c[xe] * (1 - fee) / (c[e] * (1 + fee)) - 1})
    r = pd.concat(series, axis=1).mean(axis=1)      # coins without data yet are left out that day
    return r, pd.DataFrame(trades)


# Alpaca's SOL/USD history is stale before late Aug 2024 (e.g. ~$20 at the end of 2023, then a 680% jump in an hour)
BAD_DATA_BEFORE = {"SOL/USD": pd.Timestamp("2024-09-01")}


# =========================================================================== options wheel (modelled prices)

def _ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _ninv(p):
    # Acklam's approximation is overkill here; bisection is fine for a handful of calls
    lo, hi = -8.0, 8.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if _ncdf(mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def bs(S, K, T, sig, kind):
    if T <= 0:
        return max(K - S, 0) if kind == "put" else max(S - K, 0)
    d1 = (math.log(S / K) + 0.5 * sig * sig * T) / (sig * math.sqrt(T))
    d2 = d1 - sig * math.sqrt(T)
    if kind == "put":
        return K * _ncdf(-d2) - S * _ncdf(-d1)
    return S * _ncdf(d1) - K * _ncdf(d2)


def strike_for_delta(S, T, sig, delta, kind):
    d1 = _ninv(1 - delta) if kind == "put" else _ninv(delta)
    K = S * math.exp(-(d1 * sig * math.sqrt(T) - 0.5 * sig * sig * T))
    step = 0.5 if S < 25 else (1 if S < 200 else 5)
    return (math.floor(K / step) * step) if kind == "put" else (math.ceil(K / step) * step)


def wheel(daily, p):
    """
    One wheel per stock, equal capital each. Option prices come from Black Scholes with
    implied vol = iv_mult x 20 day realised vol (min 15%), and we pay half the spread each way.
    This is an estimate: real option quotes before 2024 aren't available on Alpaca.
    """
    dte, delta, tp, manage = p["dte"], p["delta"], p["tp"], p.get("manage_dte", 0)
    spread = p.get("spread", 0.06)
    series, trades = [], []
    for s, df in daily.items():
        c = df["c"].dropna()
        rv = np.log(c).diff().rolling(20).std() * math.sqrt(252)
        cap = p.get("capital", 10000.0)     # dollars per stock: contracts come in lots of 100 shares
        cash, shares, basis = cap, 0.0, 0.0
        opt = None    # dict(kind, K, exp_i, prem, n)
        eq_prev = cap
        rets = []
        idx = c.index
        for i, d in enumerate(idx):
            S = c.iloc[i]
            sig = max(0.15, (rv.iloc[i] if not np.isnan(rv.iloc[i]) else 0.3) * p.get("iv_mult", 1.1))
            if opt:
                left = opt["exp_i"] - i
                T = max(left, 0) / 252
                val = bs(S, opt["K"], T, sig, opt["kind"])
                close_it = None
                if left <= 0:
                    if opt["kind"] == "put" and S < opt["K"]:
                        shares = opt["n"] * 100
                        cash -= opt["K"] * shares
                        basis = opt["K"] - opt["prem"]
                        close_it = ("assigned", opt["K"] - S)
                    elif opt["kind"] == "call" and S > opt["K"]:
                        cash += opt["K"] * shares
                        shares = 0
                        close_it = ("called away", S - opt["K"])
                    else:
                        close_it = ("expired", 0.0)
                    cost = 0.0
                elif val * (1 + spread / 2) <= opt["prem"] * (1 - tp) or (manage and left <= manage * 252 / 365):
                    cost = val * (1 + spread / 2) + 0.01
                    cash -= cost * opt["n"] * 100
                    close_it = ("take profit" if val * (1 + spread / 2) <= opt["prem"] * (1 - tp) else "time exit", cost)
                if close_it:
                    pnl = opt["prem"] - (close_it[1] if close_it[0] in ("take profit", "time exit") else
                                         (close_it[1] if close_it[0] in ("assigned", "called away") else 0))
                    trades.append({"date": opt["date"], "symbol": s, "kind": opt["kind"], "K": opt["K"],
                                   "prem": opt["prem"], "why": close_it[0], "days": i - opt["i"],
                                   "ret": pnl / (opt["K"])})
                    opt = None
            if opt is None and i < len(idx) - 1:
                T = dte / 365
                if shares == 0:
                    K = strike_for_delta(S, T, sig, delta, "put")
                    n = int((cash) // (K * 100))
                    if n >= 1:
                        prem = bs(S, K, T, sig, "put") * (1 - spread / 2) - 0.01
                        if prem > 0.05:
                            cash += prem * n * 100
                            opt = {"kind": "put", "K": K, "exp_i": i + int(dte * 252 / 365), "prem": prem, "n": n,
                                   "date": d, "i": i}
                else:
                    K = max(strike_for_delta(S, T, sig, p.get("call_delta", 0.30), "call"),
                            basis if p.get("call_above_basis", True) else 0)
                    prem = bs(S, K, T, sig, "call") * (1 - spread / 2) - 0.01
                    if prem > 0.05:
                        n = int(shares // 100)
                        cash += prem * n * 100
                        opt = {"kind": "call", "K": K, "exp_i": i + int(dte * 252 / 365), "prem": prem, "n": n,
                               "date": d, "i": i}
            liab = 0.0
            if opt:
                T = max(opt["exp_i"] - i, 0) / 252
                liab = bs(S, opt["K"], T, sig, opt["kind"]) * opt["n"] * 100
            eq = cash + shares * S - liab
            rets.append(eq / eq_prev - 1)
            eq_prev = eq
        series.append(pd.Series(rets, index=idx, name=s))
    r = pd.concat(series, axis=1).fillna(0).mean(axis=1)
    return r, pd.DataFrame(trades)


# =========================================================================== ORB on 1 minute bars

def orb_candidates(prep, p):
    """Same 'stocks in play' pick as orb(): top N by opening relative volume, opening bar up."""
    rows = []
    for s, x in prep.items():
        o, h, l, c, v = (x["m"][key] for key in "ohlcv")
        or_vol = v[:, 0]
        rv = or_vol / pd.Series(or_vol).rolling(14).mean().shift().to_numpy()
        a = x["atr"]
        ok = (~np.isnan(h[:, 0])) & (~np.isnan(a)) & (c[:, 0] > p.get("min_price", 5)) & (a > p.get("min_atr", 0.5))
        ok &= c[:, 0] > o[:, 0]
        for d in np.nonzero(ok)[0]:
            rows.append((x["days"][d], s, rv[d], a[d], x["prev_c"][d]))
    cand = pd.DataFrame(rows, columns=["date", "symbol", "rv", "atr", "prev_c"])
    cand = cand[cand["rv"] > p.get("min_rv", 1.0)]
    return cand.sort_values(["date", "rv"], ascending=[True, False]).groupby("date").head(p["top_n"])


def orb_1min(cand, minutes, spy, p):
    """
    5 minute opening range on 1 minute bars. The buy stop at the range high is placed at
    9:35 + delay; if price already went above the high before that, the stock is skipped.
    """
    delay = p.get("delay", 0)
    slip = p.get("slip", 0.0003)
    stop_k = p["stop"]
    eod = 945                                  # sell at 15:45
    trades = []
    for _, r in cand.iterrows():
        day = r["date"]
        df = minutes.get(day, {}).get(r["symbol"])
        if df is None or len(df) < 30:
            continue
        mins = (df.index.hour * 60 + df.index.minute).to_numpy()
        o, h, l, c = (df[k].to_numpy() for k in "ohlc")
        first = mins < 575
        if first.sum() < 3:
            continue
        hi = h[first].max()
        place = 575 + delay
        pre = (mins >= 575) & (mins < place)
        if pre.any() and h[pre].max() > hi:
            continue                            # already broke out before our order was in
        after = np.nonzero((mins >= place) & (mins < p.get("entry_end", 870)) & (h > hi))[0]
        if not len(after):
            continue
        j = after[0]
        entry = max(hi, o[j])
        stop = entry - stop_k * r["atr"]
        dist = entry - stop
        ex, why = None, None
        pessimistic = p.get("entry_bar", "low") == "low"
        if (l[j] <= stop) if pessimistic else (c[j] <= stop):
            ex, why = stop, "stop"
        else:
            later = np.nonzero((np.arange(len(mins)) > j) & (mins < eod))[0]
            for k in later:
                if l[k] <= stop:
                    ex, why = min(stop, o[k]), "stop"
                    break
            if ex is None:
                last = np.nonzero(mins < eod)[0][-1]
                ex, why = c[last], "eod"
        ret = ex * (1 - slip) / (entry * (1 + slip)) - 1
        trades.append({"date": day, "symbol": r["symbol"], "entry_min": int(mins[j]), "entry": entry, "exit": ex,
                       "why": why, "ret": ret, "stop_pct": dist / entry, "rv": r["rv"], "atr_pct": r["atr"] / entry,
                       "gap": o[0] / r["prev_c"] - 1 if r["prev_c"] else np.nan})
    t = pd.DataFrame(trades)
    dates = spy.index[spy.index >= cand["date"].min()]
    if not len(t):
        return pd.Series(0.0, index=dates), t
    t["weight"] = np.minimum(p.get("risk", 0.01) / t["stop_pct"], 1.0 / p["top_n"])
    t["contrib"] = t["weight"] * t["ret"]
    return t.groupby("date")["contrib"].sum().reindex(dates).fillna(0.0), t
