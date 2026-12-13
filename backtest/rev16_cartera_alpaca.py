"""Replica con datos de Alpaca (13 dic 2026) de cuatro analisis de la revision del 16 dic que usaban otra fuente:
cartera completa (stacking), walk-forward de pesos (A-VAR W1-W5), limites de perdida (A 2.5) y calm/pension.
Descriptivo: mismas reglas, no prueba ideas nuevas (N 0). Sin wheel (no hay volatilidad implicita) ni crypto.
Barras diarias SIP ajustadas, desde 2016-01-04; decisiones al cierre (el bot decide a las 15:45).
Series de day, momo, daily y swing: las de los labs rev16 (Alpaca), ya en results/rev16.
El repo es publico: SOLO se escriben cifras agregadas, nunca precios ni series diarias.
Uso: python rev16_cartera_alpaca.py [--sintetico]
"""
import hashlib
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
RES = os.path.join(os.path.dirname(HERE), "results", "rev16")
ETF = 0.0001                                    # 1 pb por lado
IS_END, OOS = "2022-12-31", "2023-01-01"
MIX_END = "2024-05-31"                          # fin del ajuste de A-VAR; despues de esa fecha no se calcula W1-W5
ALLOC = {"day": 0.10, "momo": 0.15, "daily": 0.14, "swing": 0.19, "calm": 0.03, "pension": 0.09,
         "overnight": 0.0, "ibs": 0.10}
A25 = {"day": 0.10, "momo": 0.15, "daily": 0.14, "swing": 0.19, "pension": 0.096, "calm": 0.024, "ibs": 0.10}
DS = "series_daily_swing_47713005711.csv"
SERIES = {"day": ("series_day_47714984741.csv", "vivo, peor caso, a tiempo, 3 bp"),
          "momo": ("series_momo_47712856696.csv", "long/short, corto con PSQ, 2 bp"),
          "daily": (DS, "Daily dips | 100 más negociados del S&P en cada fecha"),
          "swing": (DS, "Swing | 100 más negociados del S&P en cada fecha")}
DAY_A25 = "vivo, peor caso, 5 min tarde, 3 bp"


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


# ---------------------------------------------------------------- reglas (copiadas de revision.py)
def run(w, r, cash):
    w = w.reindex(r.index).fillna(0.0)
    held = w.shift(1).fillna(0.0)
    return held * r + (1 - held) * cash.reindex(r.index).fillna(0.0) - w.diff().abs().fillna(w.abs()) * ETF


def ibs_weights(x):
    ibs = ((x.c - x.l) / (x.h - x.l)).where(x.h > x.l)
    state, out = 0.0, []
    for v in ibs.values:
        if not np.isnan(v):
            if state == 0 and v < 0.2:
                state = 1.0
            elif state == 1 and v > 0.8:
                state = 0.0
        out.append(state)
    return pd.Series(out, index=x.index)


def calm_weights(spy):
    r = spy.c.pct_change()
    v20, v5 = r.rolling(20).std(), r.rolling(5).std()
    hv = v20 > v20.rolling(252).quantile(0.8)
    sig = (hv.astype(float).rolling(30).max() > 0) & (v5 < 0.6 * v20)
    entry = sig & ~sig.shift(1, fill_value=False)
    return (entry.astype(float).rolling(20, min_periods=1).max() > 0).astype(float)


def pension_weights(spy, tlt):
    df = pd.DataFrame({"spy": spy.c, "tlt": tlt.c}).dropna()
    w = pd.Series(0.0, index=df.index)
    months = df.index.to_period("M")
    prev = None
    for m in months.unique()[:-1]:              # el ultimo mes puede estar incompleto
        days = df.index[months == m]
        if prev is not None and len(days) > 4:
            d = days[-5]
            if (df.spy[d] / prev.spy - 1) - (df.tlt[d] / prev.tlt - 1) < -0.02:
                w[d:days[-2]] = 1.0
        prev = df.loc[days[-1]]
    return w


# ---------------------------------------------------------------- metricas
def nw_t(x, lags):
    x = np.asarray(x, float)
    x = x[~np.isnan(x)]
    e = x - x.mean()
    s = e @ e / len(x)
    for L in range(1, lags + 1):
        s += 2 * (1 - L / (lags + 1)) * (e[L:] @ e[:-L]) / len(x)
    return float(x.mean() / math.sqrt(s / len(x))) if s > 0 else float("nan")


def stats(r, rf, spy):
    r = r.dropna()
    f, s = rf.reindex(r.index).fillna(0), spy.reindex(r.index).fillna(0)
    ex = (r - f).values
    X = np.column_stack([np.ones(len(r)), (s - f).values])
    b = np.linalg.lstsq(X, ex, rcond=None)[0]
    e = ex - X @ b
    XtXi = np.linalg.inv(X.T @ X)
    S = (X * e[:, None]).T @ (X * e[:, None])
    for L in range(1, 6):
        G = (X[L:] * e[L:, None]).T @ (X[:-L] * e[:-L, None])
        S += (1 - L / 6) * (G + G.T)
    eq = (1 + r).cumprod()
    sd = ex.std(ddof=1)
    vol = r.std() * math.sqrt(252)
    k = vol / (s.std() * math.sqrt(252))
    sc = k * s + (1 - k) * f
    eqs = (1 + sc).cumprod()
    return {"desde": str(r.index[0].date()), "hasta": str(r.index[-1].date()),
            "cagr": float(eq.iloc[-1] ** (252 / len(r)) - 1), "vol": float(vol),
            "sharpe": float(ex.mean() / sd * math.sqrt(252)) if sd > 0 else float("nan"),
            "t": float(ex.mean() / sd * math.sqrt(len(ex))) if sd > 0 else float("nan"),
            "max_dd": float((eq / eq.cummax() - 1).min()), "beta": float(b[1]), "alfa": float(b[0] * 252),
            "t_alfa": float(b[0] / math.sqrt((XtXi @ S @ XtXi)[0, 0])),
            "spy_igual_riesgo_cagr": float(eqs.iloc[-1] ** (252 / len(r)) - 1),
            "spy_igual_riesgo_dd": float((eqs / eqs.cummax() - 1).min())}


def alpha_same_vol(r, spy, rf, lags):
    r = r.dropna()
    s, f = spy.reindex(r.index).fillna(0), rf.reindex(r.index).fillna(0)
    d = r - (r.std() / s.std() * s + (1 - r.std() / s.std()) * f)
    return {"alfa": float(d.mean() * 252), "t": nw_t(d.values, lags), "dias": len(r),
            "desde": str(r.index[0].date()), "hasta": str(r.index[-1].date())}


def simplex_opt(cov, mu=None, iters=4000, lr=0.5):
    w = np.ones(len(cov)) / len(cov)
    for _ in range(iters):
        v = w @ cov @ w
        if mu is None:
            g = -2 * cov @ w / max(v, 1e-18)
        else:
            g = mu / math.sqrt(v) - (w @ mu) * (cov @ w) / v ** 1.5
            g = g / (np.abs(g).max() + 1e-18)
        w = w * np.exp(lr * g / (np.abs(g).max() + 1e-18))
        w = w / w.sum()
    return w


def weights(scheme, R):
    n = R.shape[1]
    if scheme == "alloc":
        w = np.array([ALLOC[c] for c in R])
        return w / w.sum()
    if scheme == "iguales":
        return np.ones(n) / n
    if scheme == "inv_vol":
        w = 1 / R.std().values
        return w / w.sum()
    return simplex_opt(R.cov().values, None if scheme == "min_var" else R.mean().values)


def walk_mix(R, b, s):
    """A-VAR W1-W5, pesos mensuales con lo anterior; datos cortados en MIX_END."""
    R = R[R.index <= MIX_END]
    cols = list(R)
    alloc = np.array([ALLOC[c] for c in cols])
    alloc = alloc / alloc.sum()
    b, s = b.reindex(R.index).fillna(0), s.reindex(R.index).fillna(0)
    months = R.index.to_period("M")
    first = R.index[0] + pd.Timedelta(days=365)
    out = {k: pd.Series(np.nan, index=R.index) for k in ("ALLOC", "W1", "W2", "W3", "W4", "W5")}
    for m in months.unique():
        days = R.index[months == m]
        if days[0] < first:
            continue
        hist = R[R.index < days[0]]
        X = hist[hist.index >= days[0] - pd.Timedelta(days=3 * 365)].values
        X = X - X.mean(0)
        n = len(X)
        S = X.T @ X / n
        F = np.diag(np.diag(S))
        pi = sum(((np.outer(x, x) - S) ** 2).sum() for x in X) / n
        gam = ((S - F) ** 2).sum()
        delta = max(0.0, min(1.0, pi / gam / n)) if gam > 0 else 1.0
        C = delta * F + (1 - delta) * S
        w1 = np.ones(len(cols)) / len(cols)
        for _ in range(500):
            rc = w1 * (C @ w1)
            w1 = w1 * (rc.mean() / np.maximum(rc, 1e-18)) ** 0.5
            w1 = w1 / w1.sum()
        keep = np.ones(len(cols), bool)
        if hist.index[0] <= days[0] - pd.Timedelta(days=730):
            h2 = hist[hist.index >= days[0] - pd.Timedelta(days=730)]
            keep = np.array([not (alpha_same_vol(h2[c], s, b, 20)["t"] < 0) for c in cols])
        w2 = np.where(keep, w1, 0.0)
        w2 = w2 / w2.sum() if w2.sum() > 0 else w2
        h1 = hist[hist.index >= days[0] - pd.Timedelta(days=365)]
        w3 = alloc * np.minimum(0.10 / (h1.std().values * math.sqrt(252)), 2.0)
        w3 = w3 / w3.sum() if w3.sum() > 1 else w3
        eq = (1 + hist).cumprod()
        e6 = eq[eq.index >= days[0] - pd.Timedelta(days=182)]
        off = ((e6.iloc[-1] / e6.max() - 1).values < -0.15) & \
              (eq.iloc[-1].values < eq[eq.index >= days[0] - pd.Timedelta(days=91)].mean().values)
        w4 = np.where(off, 0.0, alloc)
        Rm, bm = R.loc[days].values, b.loc[days].values
        out["ALLOC"].loc[days] = Rm @ alloc
        for k, w in (("W1", w1), ("W2", w2), ("W3", w3), ("W4", w4)):
            out[k].loc[days] = Rm @ w + (1 - w.sum()) * bm
        out["W5"].loc[days] = 0.5 * (Rm @ alloc) + 0.5 * s.loc[days].values
    return {k: alpha_same_vol(r, s, b, 60) for k, r in out.items()}


# ---------------------------------------------------------------- datos
def bars(synth):
    syms = ["SPY", "BIL", "TLT", "IVV", "QQQ"]
    if not synth:
        from data import Data
        return Data().daily(syms, start=datetime(2016, 1, 1, tzinfo=timezone.utc))
    idx = pd.bdate_range("2016-01-04", "2026-12-11")
    g = np.random.default_rng(1)
    out = {}
    for s in syms:
        c = 100 * np.cumprod(1 + g.normal(0.0001 if s == "BIL" else 0.0004, 0.0001 if s == "BIL" else 0.01, len(idx)))
        out[s] = pd.DataFrame({"o": c * (1 + g.normal(0, 0.002, len(idx))), "h": c * 1.01, "l": c * 0.99, "c": c}, index=idx)
    return out


def main():
    synth = "--sintetico" in sys.argv
    B = bars(synth)
    spy, tlt, qqq = B["SPY"], B["TLT"], B["QQQ"]
    spy_r, bil_r = spy.c.pct_change(), B["BIL"].c.pct_change().fillna(0.0)
    on = (qqq.o / qqq.c.shift(1) - 1) - 2 * ETF
    own = {"calm": (calm_weights(spy), spy_r), "pension": (pension_weights(spy, tlt), spy_r),
           "ibs": (ibs_weights(spy), B["IVV"].c.pct_change())}
    ser = {k: run(w, r, bil_r) for k, (w, r) in own.items()}
    ser["overnight"] = on
    files, day25 = {}, None
    for k, (f, col) in SERIES.items():
        p = os.path.join(RES, f)
        files[f] = sha(p)
        df = pd.read_csv(p, index_col=0, parse_dates=True)
        ser[k] = df[col].astype(float)
        if k == "day":
            day25 = df[DAY_A25].astype(float)

    R = pd.DataFrame(ser)[list(ALLOC)]
    R = R[R.index.isin(spy_r.index)]
    for k in R:                                 # efectivo ocioso cobra BIL (como stacking)
        r = R[k]
        start = r.fillna(0).ne(0).idxmax()
        if k == "calm":
            start = max(start, spy.index[272])  # necesita 272 sesiones de historia
        R[k] = r.where(~((r == 0) & (r.index >= start)), bil_r.reindex(r.index).fillna(0))
        R.loc[R.index < start, k] = np.nan
    res = {"sleeves": {}, "cartera": {}, "walk_forward": {}, "limites": {}}

    for k in ("calm", "pension", "ibs", "overnight"):
        for lab, a, z in (("BACKTEST", None, IS_END), ("OOS", OOS, None)):
            x = R[k].loc[a:z].dropna()
            st = stats(x, bil_r, spy_r)
            if k in own:
                w = own[k][0].loc[a:z]
                st["entradas"] = int(((w > 0) & (w.shift(1).fillna(0) <= 0)).sum())
            res["sleeves"][f"{k}|{lab}"] = st

    sets = {"los_8": list(ALLOC), "sin_day": [k for k in ALLOC if k != "day"],
            "sin_day_momo": [k for k in ALLOC if k not in ("day", "momo")]}
    sr, rows = [], {}
    for sn, cols in sets.items():
        sub = R[cols].dropna()
        tr, te = sub.loc[:IS_END], sub.loc[OOS:]
        for sc in ("alloc", "iguales", "inv_vol", "min_var", "max_sharpe"):
            fixed = te @ weights(sc, tr)
            parts = [sub[sub.index.year == y] @ weights(sc, sub[sub.index < f"{y}-01-01"])
                     for y in sorted(set(te.index.year))]
            for mode, r in (("fijo", fixed), ("walk_forward", pd.concat(parts))):
                st = stats(r, bil_r, spy_r)
                st["entreno_desde"] = str(tr.index[0].date())
                st["skew"] = float((r - bil_r.reindex(r.index)).skew())
                st["kurt"] = float((r - bil_r.reindex(r.index)).kurt()) + 3
                st["n"] = len(r)
                rows[f"{sn}|{sc}|{mode}"] = st
                sr.append(st["sharpe"] / math.sqrt(252))
    from statistics import NormalDist
    nd, g, N = NormalDist(), 0.5772156649, len(sr)
    sr0 = math.sqrt(np.var(sr, ddof=1)) * ((1 - g) * nd.inv_cdf(1 - 1 / N) + g * nd.inv_cdf(1 - 1 / (N * math.e)))
    for st in rows.values():
        d = st["sharpe"] / math.sqrt(252)
        st["dsr"] = nd.cdf((d - sr0) * math.sqrt(st["n"] - 1) /
                           math.sqrt(1 - st["skew"] * d + (st["kurt"] - 1) / 4 * d ** 2))
    res["cartera"] = rows
    res["spy_oos"] = stats(spy_r.loc[OOS:R.index[-1]], bil_r, spy_r)
    res["walk_forward"] = walk_mix(R.dropna(), bil_r, spy_r)

    L = R.copy()
    L["day"] = day25.reindex(L.index).where(day25.reindex(L.index) != 0, bil_r.reindex(L.index))
    L = L[list(A25)].loc["2019-01-02":].dropna()
    cash_w = 1 - sum(A25.values())              # crypto, wheel y resto: en BIL
    port = sum(L[k] * w for k, w in A25.items()) + cash_w * bil_r.reindex(L.index).fillna(0)
    for lab, a, z in (("todo", None, None), ("BACKTEST", None, IS_END), ("OOS", OOS, None)):
        p = port.loc[a:z]
        e = (1 + p).cumprod()
        yrs = len(p) / 252
        res["limites"][lab] = {"cagr": float(e.iloc[-1] ** (1 / yrs) - 1), "vol": float(p.std() * math.sqrt(252)),
                               "peor_caida": float((e / e.cummax() - 1).min()), "peor_dia": float(p.min()),
                               "dias_m1_ano": float((p <= -0.01).sum() / yrs),
                               "dias_m2_ano": float((p <= -0.02).sum() / yrs), "dias_m3": int((p <= -0.03).sum()),
                               "desde": str(p.index[0].date()), "hasta": str(p.index[-1].date())}

    run_id = "sintetico" if synth else os.environ.get("GITHUB_RUN_ID", "local")
    man = {"tipo": "DATOS INVENTADOS" if synth else "BACKTEST (<=2022) y OOS 2023+ no ciego; datos Alpaca SIP diarios",
           "run": run_id, "sha_codigo": os.environ.get("GITHUB_SHA", "local"), "script_sha256": sha(os.path.abspath(__file__)),
           "series_entrada": files, "coste_etf_pb": ETF * 1e4, "peso_en_bil_limites": cash_w,
           "barras": {s: [len(d), str(d.index[0].date()), str(d.index[-1].date())] for s, d in B.items()},
           "excluye": "wheel y crypto", "generado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    md = ["# Replica con datos de Alpaca", "", "```", json.dumps(man, indent=1), "```"]
    pc = lambda v: f"{v * 100:.1f}%"  # noqa: E731
    for tit, d in (("Sleeves", res["sleeves"]), ("Cartera (OOS 2023+)", {**res["cartera"], "SPY": res["spy_oos"]})):
        md += ["", f"## {tit}", "", "| serie | CAGR | Sharpe | t | peor caida | alfa | t alfa | SPY igual riesgo | dsr/entradas |",
               "|---|---|---|---|---|---|---|---|---|"]
        for k, x in d.items():
            ult = f"{x['dsr']:.2f}" if "dsr" in x else str(x.get("entradas", ""))
            md.append(f"| {k} | {pc(x['cagr'])} | {x['sharpe']:.2f} | {x['t']:.2f} | {pc(x['max_dd'])} | {pc(x['alfa'])} "
                      f"| {x['t_alfa']:.2f} | {pc(x['spy_igual_riesgo_cagr'])} | {ult} |")
    md += ["", "## Walk-forward de pesos (ajuste hasta 2024-05)", "", "| esquema | alfa | t | desde | hasta |", "|---|---|---|---|---|"]
    md += [f"| {k} | {pc(x['alfa'])} | {x['t']:.2f} | {x['desde']} | {x['hasta']} |" for k, x in res["walk_forward"].items()]
    md += ["", "## Limites A 2.5 (sin wheel ni crypto, ese peso en BIL: la caida sale menor que con ellos)", "",
           "| periodo | CAGR | vol | peor caida | peor dia | dias<=-1%/ano | dias<=-2%/ano | dias<=-3% |", "|---|---|---|---|---|---|---|---|"]
    md += [f"| {k} | {pc(x['cagr'])} | {pc(x['vol'])} | {pc(x['peor_caida'])} | {pc(x['peor_dia'])} | {x['dias_m1_ano']:.1f} "
           f"| {x['dias_m2_ano']:.1f} | {x['dias_m3']} |" for k, x in res["limites"].items()]
    out = os.path.join(os.environ.get("REV16_OUT", RES))
    os.makedirs(out, exist_ok=True)
    base = os.path.join(out, f"cartera_alpaca_{run_id}")
    if os.path.exists(base + ".json"):
        sys.exit(f"{base}.json ya existe: no se sobrescribe")
    json.dump({"manifiesto": man, "resultados": res}, open(base + ".json", "w", encoding="utf-8"), indent=1)
    open(base + ".md", "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
