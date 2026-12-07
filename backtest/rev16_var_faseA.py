"""
A-VAR fase A (AJUSTE) de day, momo y swing. Registro: research/registro/alpaca-2026-12-07-variantes-VAR.md
(sha256 99e71c36...), aceptado por el Validador el 7 dic 2026.

- Los datos se cortan en el fin del ajuste ANTES de calcular: day y momo hasta 2024-05-31, swing hasta 2023-04-30.
  El OOS no se calcula aquí (fase B, run aparte y solo para las elegidas).
- Coste base: day 3 bp (fill peor caso), momo QQQ 2 bp y PSQ 5 bp, swing 5 bp.
- Métrica: alfa frente a SPY con la misma volatilidad (k = vol_r / vol_SPY; referencia k·SPY + (1-k)·BIL),
  t Newey-West (20 lags; 60 en swing, posiciones solapadas). Efectivo del sleeve sin interés (conservador).
- Paso a OOS: alfa > 0, t >= 1,5 y >= 50 operaciones en el ajuste; máximo 2 por estrategia, las de mayor t.
- Órdenes límite (D8, D9, M6, S5): solo se llenan si el precio ATRAVIESA el límite (compra: mínimo < límite).
Datos: Alpaca con la clave de solo datos (A 3.1). Escribe results/rev16/var_faseA_<run>.md/.json. No sobrescribe.
"""
import json
import math
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import engine as E  # noqa: E402
import universes as U  # noqa: E402
from lab4 import SWING, sp500_members, top_by_dollar_volume  # noqa: E402
from rev16_momo import BASE as MOMO, psq_short_returns, sha  # noqa: E402

END_INTRA, END_SWING = "2024-05-31", "2023-04-30"
REGISTRO = "research/registro/alpaca-2026-12-07-variantes-VAR.md (sha256 99e71c368e060b99...)"


# ------------------------------------------------------------------ métricas
def nw_t(x, lags):
    x = np.asarray(x, float)
    x = x[~np.isnan(x)]
    n = len(x)
    if n < 30:
        return float("nan")
    e = x - x.mean()
    s = e @ e / n
    for L in range(1, lags + 1):
        s += 2 * (1 - L / (lags + 1)) * (e[L:] @ e[:-L]) / n
    return float(x.mean() / math.sqrt(s / n)) if s > 0 else float("nan")


def alpha(r, spy_r, rf, lags):
    r = r.dropna()
    s, f = spy_r.reindex(r.index).fillna(0), rf.reindex(r.index).fillna(0)
    k = r.std() / s.std() if s.std() > 0 else float("nan")
    d = r - (k * s + (1 - k) * f)
    eq = (1 + r).cumprod()
    return {"alfa_anual": float(d.mean() * 252), "t_nw": nw_t(d.values, lags), "k": float(k),
            "cagr": float(eq.iloc[-1] ** (252 / len(r)) - 1), "vol": float(r.std() * math.sqrt(252)),
            "max_dd": float((eq / eq.cummax() - 1).min()), "desde": str(r.index[0].date()),
            "hasta": str(r.index[-1].date()), "dias": len(r)}


def choose(res):
    ok = [(k, v) for k, v in res.items() if not k.startswith("base") and v.get("alfa_anual", -1) > 0
          and v.get("t_nw", 0) >= 1.5 and v.get("operaciones", 0) >= 50]
    ok.sort(key=lambda kv: -kv[1]["t_nw"])
    return [k for k, _ in ok[:2]]


# ------------------------------------------------------------------ day
DAY_VARIANTS = {"base": {}, "D1": {"top_n": 5}, "D2": {"min_gap": 0.02}, "D3": {"min_px": 10, "min_adv": 20e6},
                "D4": {"stop": 0.25}, "D5": {"target_r": 2.0}, "D6": {"eod": 690}, "D7": {"entry_end": 600},
                "D8": {"stop_limit": 0.0005}, "D9": {"fade": True}}


def day_candidates(prep, top_n, up=True):
    rows = []
    for s, x in prep.items():
        o, h, l, c, v = (x["m"][key] for key in "ohlcv")
        or_vol = v[:, 0]
        rv = or_vol / pd.Series(or_vol).rolling(14).mean().shift().to_numpy()
        a = x["atr"]
        ok = (~np.isnan(h[:, 0])) & (~np.isnan(a)) & (c[:, 0] > 5) & (a > 0.5)
        ok &= (c[:, 0] > o[:, 0]) if up else (c[:, 0] < o[:, 0])
        for d in np.nonzero(ok)[0]:
            rows.append((x["days"][d], s, rv[d], a[d], x["prev_c"][d]))
    cand = pd.DataFrame(rows, columns=["date", "symbol", "rv", "atr", "prev_c"])
    cand = cand[cand["rv"] > 1.0]
    cand = cand.sort_values(["date", "rv"], ascending=[True, False])
    cand["rank"] = cand.groupby("date").cumcount() + 1
    return cand[cand["rank"] <= top_n]


def day_trades(cand, minutes, p, adv):
    """orb_1min del vivo (peor caso, a tiempo) con las opciones de las variantes."""
    slip, stop_k, eod = 0.0003, p.get("stop", 0.1), p.get("eod", 945)
    top_n = p.get("top_n", 10)
    out = []
    for _, r in cand.iterrows():
        if r["rank"] > top_n:
            continue
        day = r["date"]
        if p.get("min_px") and not (r["prev_c"] >= p["min_px"] and adv.get((r["symbol"], day), 0) >= p["min_adv"]):
            continue
        df = minutes.get(day, {}).get(r["symbol"])
        if df is None or len(df) < 30:
            continue
        mins = (df.index.hour * 60 + df.index.minute).to_numpy()
        o, h, l, c = (df[k].to_numpy() for k in "ohlc")
        first = mins < 575
        if first.sum() < 3:
            continue
        if p.get("min_gap") is not None and not (r["prev_c"] and o[0] / r["prev_c"] - 1 >= p["min_gap"]):
            continue
        hi, lo = h[first].max(), l[first].min()
        end_e = p.get("entry_end", 870)
        if p.get("fade"):
            lim = lo - 0.5 * r["atr"]
            after = np.nonzero((mins >= 575) & (mins < end_e) & (l < lim))[0]      # atraviesa el límite
            if not len(after):
                continue
            j = after[0]
            entry = min(lim, o[j])
            last = np.nonzero(mins < eod)[0][-1]
            ex, why = c[last], "eod"
            w = 1.0 / top_n
        else:
            after = np.nonzero((mins >= 575) & (mins < end_e) & (h > hi))[0]
            if not len(after):
                continue
            j = after[0]
            if p.get("stop_limit") is not None and o[j] > hi * (1 + p["stop_limit"]):
                continue                                   # salta por encima del límite: sin fill
            entry = max(hi, o[j])
            stop = entry - stop_k * r["atr"]
            dist = entry - stop
            tgt = entry + p["target_r"] * dist if p.get("target_r") else None
            ex = why = None
            if l[j] <= stop:
                ex, why = stop, "stop"
            else:
                for k in np.nonzero((np.arange(len(mins)) > j) & (mins < eod))[0]:
                    if l[k] <= stop:
                        ex, why = min(stop, o[k]), "stop"
                        break
                    if tgt is not None and h[k] > tgt:
                        ex, why = max(tgt, o[k]), "objetivo"
                        break
                if ex is None:
                    last = np.nonzero(mins < eod)[0][-1]
                    ex, why = c[last], "eod"
            w = min(0.01 / (dist / entry), 1.0 / top_n)
        lim_fill = p.get("fade")                          # entrada límite sin deslizamiento de entrada
        ret = ex * (1 - slip) / (entry * (1 if lim_fill else 1 + slip)) - 1
        out.append({"date": day, "symbol": r["symbol"], "ret": ret, "w": w, "why": why})
    return pd.DataFrame(out)


def run_day(D, spy_r, rf):
    daily = D.daily(sorted(set(U.ORB) | {"SPY"}))
    daily = {s: d[d.index <= END_INTRA] for s, d in daily.items()}
    adv = {}
    for s, d in daily.items():
        a = (d["c"] * d["v"]).rolling(20).mean().shift()
        adv.update({(s, t): v for t, v in a.dropna().items()})
    intraday = D.intraday(U.ORB)
    intraday = {s: d[d.index < pd.Timestamp(END_INTRA) + pd.Timedelta(days=1)] for s, d in intraday.items()}
    prep = E.orb_prepare(intraday, daily)
    del intraday
    up, down = day_candidates(prep, 10, True), day_candidates(prep, 10, False)
    want = {}
    for c in (up, down):
        for _, row in c.iterrows():
            want.setdefault(row["date"], set()).add(row["symbol"])
    minutes = D.minute_days({d: sorted(s) for d, s in want.items()})
    days = spy_r.index[(spy_r.index >= up["date"].min()) & (spy_r.index <= END_INTRA)]
    res = {}
    for k, p in DAY_VARIANTS.items():
        t = day_trades(down if p.get("fade") else up, minutes, p, adv)
        r = (t.assign(x=t["w"] * t["ret"]).groupby("date")["x"].sum().reindex(days).fillna(0.0)) if len(t) else \
            pd.Series(0.0, index=days)
        res[k] = {**alpha(r, spy_r, rf, 20), "operaciones": int(len(t))}
    return res


# ------------------------------------------------------------------ momo
MOMO_VARIANTS = {"base": {}, "M1": {"short": False}, "M2": {"band": 1.5}, "M3": {"every": 60},
                 "M4": {"entry_from": 12}, "M5": {"entry_from": 54}, "M6": {"limit": True}}


def momo_trades(df5, daily, p):
    """E.noise_momentum con revisión configurable y primera entrada configurable; devuelve operaciones."""
    days, m = E._day_matrix(df5)
    o, h, l, c, v = (m[k] for k in "ohlcv")
    open_ = o[:, 0]
    move = np.abs(c / open_[:, None] - 1)
    sigma = pd.DataFrame(move).rolling(14).mean().shift().to_numpy()
    prev_c = daily["c"].shift().reindex(days).to_numpy()
    band = p.get("band", 1.0)
    upper = np.maximum(open_, prev_c)[:, None] * (1 + band * sigma)
    lower = np.minimum(open_, prev_c)[:, None] * (1 - band * sigma)
    tp = (h + l + c) / 3
    vwap = np.nancumsum(tp * v, axis=1) / np.nancumsum(v, axis=1)
    step = 12 if p.get("every") == 60 else 6
    checks = set(range(6, 78, step))
    first_entry = p.get("entry_from", 6)
    last = 77
    trades = []
    for d in range(len(days)):
        if np.isnan(sigma[d]).all() or np.isnan(prev_c[d]):
            continue
        pos, eb = 0, 0
        for j in range(6, last + 1):
            px = c[d, j]
            if np.isnan(px):
                continue
            if pos == 1 and px < max(upper[d, j], vwap[d, j]) and j in checks:
                trades.append((days[d], "long", eb, j))
                pos = 0
            elif pos == -1 and px > min(lower[d, j], vwap[d, j]) and j in checks:
                trades.append((days[d], "short", eb, j))
                pos = 0
            if pos == 0 and j in checks and j < last - 1 and j >= first_entry:
                if px > upper[d, j]:
                    pos, eb = 1, j
                elif p.get("short", True) and px < lower[d, j]:
                    pos, eb = -1, j
        if pos != 0:
            trades.append((days[d], "long" if pos == 1 else "short", eb, last))
    return pd.DataFrame(trades, columns=["date", "side", "entry_bar", "exit_bar"])


def momo_returns(t, q5, p5, limit):
    """Largo en QQQ (2 bp), corto comprando PSQ (5 bp). Límite: entrada/salida al precio de decisión si la barra
    siguiente lo atraviesa; si la entrada no se llena, no hay operación; si la salida no, sale a mercado una barra después."""
    out = []
    mats = {"long": E._day_matrix(q5), "short": E._day_matrix(p5)}
    pos = {k: {d: i for i, d in enumerate(v[0])} for k, v in mats.items()}
    for r in t.itertuples():
        days, m = mats[r.side]
        i = pos[r.side].get(pd.Timestamp(r.date))
        slip = 0.0002 if r.side == "long" else 0.0005
        if i is None:
            out.append(np.nan)
            continue
        c, l, h = m["c"][i], m["l"][i], m["h"][i]
        a, b = c[r.entry_bar], c[r.exit_bar]
        if not (a > 0 and b > 0):
            out.append(np.nan)
            continue
        if not limit:
            out.append(b * (1 - slip) / (a * (1 + slip)) - 1)
            continue
        jb = r.entry_bar + 1
        if jb > 77 or not (l[jb] < a):
            out.append(0.0)                                # sin fill: sin operación
            continue
        je = r.exit_bar + 1
        if je <= 77 and h[je] > b:
            out.append(b / a - 1)
        else:
            px = c[min(je, 77)] if je <= 77 and c[min(je, 77)] > 0 else b
            out.append(px * (1 - slip) / a - 1)
    return np.array(out)


def run_momo(D, spy_r, rf):
    i5 = D.intraday(["QQQ", "PSQ"])
    daily = D.daily(["QQQ", "PSQ"])
    cut = pd.Timestamp(END_INTRA) + pd.Timedelta(days=1)
    q5, p5 = i5["QQQ"][i5["QQQ"].index < cut], i5["PSQ"][i5["PSQ"].index < cut]
    qd = daily["QQQ"][daily["QQQ"].index <= END_INTRA]
    days = pd.DatetimeIndex(sorted(set(q5.index.normalize())))
    dvol = qd["c"].pct_change().rolling(14).std().shift().reindex(days)
    size = np.minimum(MOMO["vol"] / dvol, MOMO["max_size"])
    res = {}
    for k, p in MOMO_VARIANTS.items():
        t = momo_trades(q5, qd, p)
        t["ret"] = momo_returns(t, q5, p5, p.get("limit", False))
        t = t.dropna(subset=["ret"])
        filled = t[t["ret"] != 0.0] if p.get("limit") else t
        pnl = t.assign(x=t["ret"] * t["date"].map(size)).groupby("date")["x"].sum()
        r = pnl.reindex(days).fillna(0.0)
        r = r[(r.index >= "2019-01-01")]
        res[k] = {**alpha(r, spy_r, rf, 20), "operaciones": int(len(filled))}
    return res


# ------------------------------------------------------------------ swing
SWING_VARIANTS = {"base": {}, "S1": {"vol_mult": 1.5}, "S2": {"max_day_up": 0.05}, "S3": {"atr_stop": 2.0},
                  "S4": {"exit_days": 10}, "S5": {"next_open_limit": True}, "S6": {"low_atr": True},
                  "S7": {"score_126": True}}


def swing_portfolio(data, spy, member, p):
    """Ruptura de 55 días / salida de 20 (lab4.SWING, filtro SPY del vivo), 10 huecos, 5 bp, con las opciones."""
    slots, slip = 10, 0.0005
    dates = spy.index
    spy_ok = (spy["c"] > spy["c"].rolling(200).mean()).fillna(False).to_numpy()
    syms = list(data)
    def mat(k):
        return np.column_stack([data[s][k].reindex(dates).to_numpy(float) for s in syms])
    C, O, L, V = mat("c"), mat("o"), mat("l"), mat("v")
    Cdf = pd.DataFrame(C, index=dates)
    hi = Cdf.rolling(SWING["entry_days"]).max().shift().to_numpy()
    lo = Cdf.rolling(p.get("exit_days", SWING["exit_days"])).min().shift().to_numpy()
    tr = np.maximum(np.column_stack([data[s]["h"].reindex(dates).to_numpy(float) for s in syms]) - L,
                    np.abs(np.vstack([np.full(len(syms), np.nan), C[:-1]]) - L))
    ATR = pd.DataFrame(tr, index=dates).rolling(20).mean().to_numpy()
    vol20 = pd.DataFrame(V, index=dates).rolling(20).mean().shift().to_numpy()
    mom = (Cdf / Cdf.shift(126 if p.get("score_126") else 63) - 1).to_numpy()
    mem = member.reindex(index=dates, columns=syms).fillna(False).to_numpy(bool)
    entry_ok = (C > hi) & spy_ok[:, None] & mem
    if p.get("vol_mult"):
        entry_ok &= V >= p["vol_mult"] * vol20
    if p.get("max_day_up"):
        prev = np.vstack([np.full(len(syms), np.nan), C[:-1]])
        entry_ok &= ~(C / prev - 1 >= p["max_day_up"])
    if p.get("low_atr"):
        ap = ATR / C
        med = np.nanmedian(np.where(mem, ap, np.nan), axis=1)
        entry_ok &= ap < med[:, None]
    cash, pos, rets, trades, prev_eq, pending = 1.0, {}, [], 0, 1.0, []
    last = np.full(len(syms), np.nan)
    for i in range(len(dates)):
        ci = C[i]
        # órdenes límite pendientes de ayer (S5): compra si el mínimo de hoy atraviesa el límite
        for j, lim, size in pending:
            if j in pos or np.isnan(L[i, j]) or not (L[i, j] < lim) or cash <= 0:
                continue
            px = min(O[i, j], lim) if not np.isnan(O[i, j]) else lim
            size = min(size, cash)
            pos[j] = {"sh": size / px, "entry": px, "peak": px}
            cash -= size
            trades += 1
        pending = []
        for j in list(pos):
            c = ci[j]
            if np.isnan(c):
                continue
            ps = pos[j]
            ps["peak"] = max(ps["peak"], c)
            stop = p.get("atr_stop") and c < ps["entry"] - p["atr_stop"] * ATR[i, j]
            if c < lo[i, j] or stop:
                cash += ps["sh"] * c * (1 - slip)
                del pos[j]
        live = ~np.isnan(ci)
        last[live] = ci[live]
        mv = cash + sum(ps["sh"] * last[j] for j, ps in pos.items())
        if len(pos) < slots:
            cand = [j for j in np.nonzero(entry_ok[i])[0] if j not in pos]
            cand.sort(key=lambda j: -(mom[i, j] if not np.isnan(mom[i, j]) else -9))
            for j in cand[:slots - len(pos)]:
                size = min(mv / slots, cash)
                if size <= mv / slots * 0.5:
                    break
                if p.get("next_open_limit"):
                    pending.append((j, ci[j], mv / slots))
                    continue
                pos[j] = {"sh": size / (ci[j] * (1 + slip)), "entry": ci[j], "peak": ci[j]}
                cash -= size
                trades += 1
        eq = cash + sum(ps["sh"] * last[j] for j, ps in pos.items())
        rets.append(eq / prev_eq - 1)
        prev_eq = eq
    return pd.Series(rets, index=dates), trades


def run_swing(D, spy_r, rf):
    base = D.daily(sorted(set(U.LARGE) | {"SPY"}))
    spy = base["SPY"][(base["SPY"].index >= "2015-01-01") & (base["SPY"].index <= END_SWING)]
    member = sp500_members(spy.index)
    daily = D.daily(sorted(set(member.columns) | set(U.LARGE)))
    daily = {s: d[d.index <= END_SWING] for s, d in daily.items()}
    have = [s for s in member.columns if s in daily and len(daily[s]) > 20]
    top100 = top_by_dollar_volume(daily, member[have], 100)
    uni = {s: daily[s] for s in have}
    res = {}
    for k, p in SWING_VARIANTS.items():
        r, n = swing_portfolio(uni, spy, top100, p)
        r = r[r.index >= "2016-01-01"]
        res[k] = {**alpha(r, spy_r, rf, 60), "operaciones": int(n)}
    # control: la base con el motor del vivo (E.daily_portfolio), para comprobar la reimplementación
    r, t = E.daily_portfolio(uni, spy, {**SWING, "member": top100})
    r = r[r.index >= "2016-01-01"]
    res["base_motor_vivo"] = {**alpha(r, spy_r, rf, 60), "operaciones": int(len(t))}
    return res


def main():
    from data import Data
    D = Data()
    D.end = datetime(2024, 6, 1, tzinfo=timezone.utc)
    ref = D.daily(["SPY", "BIL"])
    spy_r = ref["SPY"]["c"].pct_change().dropna()
    rf = ref["BIL"]["c"].pct_change().reindex(spy_r.index).fillna(0)
    spy_r = spy_r[spy_r.index <= END_INTRA]
    out = {}
    for name, fn in (("momo", run_momo), ("swing", run_swing), ("day", run_day)):
        try:
            out[name] = fn(D, spy_r, rf)
        except Exception as e:
            import traceback
            traceback.print_exc()
            out[name] = {"error": repr(e)}
    elegidas = {k: choose(v) if "error" not in v else None for k, v in out.items()}

    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    md, js = os.path.join(outdir, f"var_faseA_{run}.md"), os.path.join(outdir, f"var_faseA_{run}.json")
    if os.path.exists(md) or os.path.exists(js):
        sys.exit("ya existe: no se sobrescribe")
    lines = ["# A-VAR fase A (AJUSTE): day, momo y swing", "", f"Código {sha()}, ejecución {run}. Registro {REGISTRO}.",
             f"Corte: day y momo hasta {END_INTRA}; swing hasta {END_SWING}. OOS no calculado.", "",
             "| estrategia | variante | alfa/año (misma vol.) | t NW | operaciones | CAGR | vol | caída máx. | periodo |",
             "|---|---|---|---|---|---|---|---|---|"]
    for name, res in out.items():
        if "error" in res:
            lines.append(f"| {name} | ERROR {res['error']} | | | | | | | |")
            continue
        for k, v in res.items():
            lines.append(f"| {name} | {k} | {v['alfa_anual'] * 100:.2f}% | {v['t_nw']:.2f} | {v['operaciones']} | "
                         f"{v['cagr'] * 100:.1f}% | {v['vol'] * 100:.1f}% | {v['max_dd'] * 100:.1f}% | "
                         f"{v['desde']}..{v['hasta']} |")
    lines += ["", f"Pasan a OOS (alfa > 0, t ≥ 1,5, ≥ 50 operaciones; máx. 2, mayor t): {json.dumps(elegidas)}"]
    open(md, "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"tipo": "A-VAR fase A (AJUSTE)", "codigo_sha": sha(), "ejecucion": run, "registro": REGISTRO,
               "corte": {"day_momo": END_INTRA, "swing": END_SWING},
               "variantes": {"day": DAY_VARIANTS, "momo": MOMO_VARIANTS, "swing": SWING_VARIANTS},
               "resultados": out, "elegidas": elegidas}, open(js, "w"), indent=2, default=str)
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
