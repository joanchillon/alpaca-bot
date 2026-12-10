"""EXPLORACION (no resultado). Matriz de diagnostico, celdas diarias de acciones: GRANDES (miembros S&P 500 en cada fecha) y PEQUENAS (precio raw >= 2 USD y media 60 d del volumen en
USD entre 0,5 y 10 M, no miembros, activas e inactivas). SOLO 2016-01-04..2018-10-31. Reglas R01-R12 de la matriz (ya declaradas). Solo agregados: ninguna barra sale del run."""
import json
import os
import sys
from datetime import datetime, timezone
from statistics import NormalDist

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from alpaca_api import PAPER, Alpaca, AlpacaError  # noqa: E402
from data import with_backoff  # noqa: E402
from lab4 import sp500_members  # noqa: E402
from rev16_momo import sha  # noqa: E402
from rev16_orb_datos import classify  # noqa: E402

INI, FIN = pd.Timestamp("2016-01-04"), pd.Timestamp("2018-10-31")
REGLAS = ["R%02d" % i for i in range(1, 13)]
NPERM, MX = 2000, 132 + 103
UNIV = {"grandes": 5e-4, "pequenas": 20e-4}


def rsi(c, n):
    d = c.diff(); u = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean(); l = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean(); return 100 - 100 / (1 + u / l)


def estado(entra, sale):
    pos, out = 0, np.zeros(len(entra), dtype="float32")
    for i, (e, s) in enumerate(zip(entra.fillna(False).to_numpy(), sale.fillna(False).to_numpy())):
        pos = 1 if (not pos and e) else (0 if (pos and s) else pos); out[i] = pos
    return pd.Series(out, index=entra.index)


def reglas(d):
    c = d["c"]; r2 = rsi(c, 2); s200 = c.rolling(200).mean(); m = c.rolling(20).mean(); sd = c.rolling(20).std(); ema = c.ewm(span=20, min_periods=20).mean()
    tr = pd.concat([d["h"] - d["l"], (d["h"] - c.shift()).abs(), (d["l"] - c.shift()).abs()], axis=1).max(axis=1); atr = tr.rolling(10).mean()
    ibs = (c - d["l"]) / (d["h"] - d["l"]).replace(0, np.nan)
    macd = c.ewm(span=12, adjust=False, min_periods=26).mean() - c.ewm(span=26, adjust=False, min_periods=26).mean(); hist = macd - macd.ewm(span=9, adjust=False, min_periods=9).mean()
    r11 = estado((hist > 0) & (rsi(c, 14) < 70), hist < 0); mn = macd / c; r12 = r11 * (~(mn < mn.expanding(250).quantile(0.10))).astype("float32")
    return {"R01": estado((r2 < 10) & (c > s200), r2 > 50), "R02": estado(r2 < 10, r2 > 50), "R03": estado(c < m - 2 * sd, c > m), "R04": estado(c > ema + 2 * atr, c < ema),
            "R05": estado(c < ema - 2 * atr, c > ema), "R06": (c.rolling(50).mean() > s200).astype("float32"), "R07": (c.shift(21) > c.shift(252)).astype("float32"),
            "R08": estado(c > c.rolling(20).max().shift(1), c < c.rolling(10).min().shift(1)), "R09": (ibs < 0.2).astype("float32"), "R10": (c > c.rolling(50).mean()).astype("float32"),
            "R11": r11, "R12": r12}


def pide(api, syms, ajuste, out, malos):
    """barras diarias de un grupo; si Alpaca rechaza el grupo (400/422) lo parte hasta aislar el simbolo."""
    params = {"symbols": ",".join(syms), "timeframe": "1Day", "start": "2016-01-01T00:00:00Z", "end": "2018-10-31T23:59:00Z", "limit": 10000, "feed": "sip", "adjustment": ajuste}
    try:
        got = with_backoff(lambda: api._paged_bars("https://data.alpaca.markets/v2/stocks/bars", params))
    except AlpacaError as e:
        if e.status not in (400, 404, 422):
            raise
        if len(syms) == 1:
            malos.append(syms[0])
            return
        h = len(syms) // 2
        pide(api, syms[:h], ajuste, out, malos); pide(api, syms[h:], ajuste, out, malos)
        return
    out.update(got)


def marco(rows):
    df = pd.DataFrame(rows).set_index("t")
    df.index = pd.DatetimeIndex(df.index).tz_convert("America/New_York").normalize().tz_localize(None)
    return df[~df.index.duplicated()].sort_index()[["o", "h", "l", "c", "v"]].astype("float64")


def evalua(nombre, coste, S, R_, E_, idx):
    reglas_ = REGLAS if nombre == "grandes" else REGLAS[:10]
    usa = np.flatnonzero(E_.sum(0)); E = E_[:, usa]; R = R_[:, usa]; n = E.sum(1); Nn = np.where(n > 0, n, 1)[:, None].astype("float32"); B = (E * R).sum(1) / Nn[:, 0]
    T = len(idx)

    def stat(P, c=coste):
        w = E * P / Nn; neto = (w * R).sum(1) - np.abs(np.diff(w, axis=0, prepend=w[:1])).sum(1) * c
        ex = (neto - w.sum(1).mean() * B).astype("float64"); sd = ex.std(ddof=1)
        sr = ex.mean() / sd if sd else 0.0
        return float(sr), float(sr * T ** .5), ex, neto.astype("float64"), w

    res = []
    P = {r: S[(r, 2)][:, usa] for r in reglas_}
    for r in reglas_:
        sr, t, ex, neto, w = stat(P[r]); se = pd.Series(ex, index=idx)
        g = stat(P[r], 0.0); rot = np.abs(np.diff(w, axis=0, prepend=w[:1])).sum(1).mean()
        res.append({"regla": r, "t": t, "coste_equilibrio_pb": float(g[2].mean() / rot * 1e4) if rot else 0.0, "t_estres": stat(P[r], 2 * coste)[1], "t_sin_coste": stat(P[r], 0.0)[1], "sr_d": sr, "exceso_anual_pct": float(ex.mean() * 25200),
                    "sharpe_neto": float(neto.mean() / neto.std() * 252 ** .5), "sharpe_BH": float(B.mean() / B.std() * 252 ** .5), "expo": float(w.sum(1).mean()),
                    "rot_anual": float(np.abs(np.diff(w, axis=0)).sum(1).mean() * 252), "skew": float(se.skew()), "kurt": float(se.kurtosis() + 3), "T": T,
                    "t_2016_17": float(se[:"2017-12-31"].mean() / se[:"2017-12-31"].std() * len(se[:"2017-12-31"]) ** .5), "t_2018": float(se["2018-01-01":].mean() / se["2018-01-01":].std() * len(se["2018-01-01":]) ** .5)})
    v = np.var([x["sr_d"] for x in res], ddof=1); g0 = 0.5772156649; Z = NormalDist().inv_cdf
    sr0 = v ** .5 * ((1 - g0) * Z(1 - 1 / MX) + g0 * Z(1 - 1 / (MX * np.e)))
    for x in res:
        x["DSR_M235"] = float(NormalDist().cdf((x["sr_d"] - sr0) * (x["T"] - 1) ** .5 / max(1e-9, 1 - x["skew"] * x["sr_d"] + (x["kurt"] - 1) / 4 * x["sr_d"] ** 2) ** .5))
    rng = np.random.default_rng(20261209); cuenta = {r: 0 for r in reglas_}
    bloques = [np.arange(i, min(i + 63, T)) for i in range(0, T, 63)]
    for k in range(NPERM):
        orden = np.concatenate([bloques[j] for j in rng.permutation(len(bloques))])     # mismo reorden de fechas para todos los valores
        for x in res:
            cuenta[x["regla"]] += stat(P[x["regla"]][orden])[1] >= x["t"]
        if k % 200 == 0:
            print(f"  {nombre}: permutacion {k}", flush=True)
    for x in res:
        x["p_perm"] = float((1 + cuenta[x["regla"]]) / (1 + NPERM))
    canario = max(stat(S[(r, -1)][:, usa])[1] for r in reglas_)
    for x in res:
        x["sin_senal_por_estres"] = bool(x["t"] > 0 and x["t_estres"] <= 0)
    return {"coste_lado_pb": coste * 1e4, "valores_alguna_vez": int(len(usa)), "elegibles_mediana": float(np.median(n)), "canario_mejor_t": canario, "res": res}


def main():
    api = Alpaca(feed="sip")
    rows = []
    for st in ("active", "inactive"):
        rows += api._req("GET", f"{PAPER}/v2/assets", params={"status": st, "asset_class": "us_equity"})
    cl = classify(rows)
    syms = sorted({a["symbol"] for a in rows if a.get("exchange") in ("NYSE", "NASDAQ", "AMEX") and not cl.get(a["symbol"])})
    dias = pd.bdate_range(INI, FIN)
    sp = sp500_members(dias)
    syms = sorted(set(syms) | set(sp.columns))
    print(f"simbolos pedidos {len(syms)}", flush=True)
    base, malos = {}, []
    for i in range(0, len(syms), 100):
        crudo, ajust = {}, {}                       # por lotes: no se guardan las barras en memoria
        pide(api, syms[i:i + 100], "raw", crudo, malos)
        if crudo:
            pide(api, [s for s in syms[i:i + 100] if s in crudo], "all", ajust, malos)
        for s in ajust:
            if s not in crudo:
                continue
            a, r = marco(ajust[s]), marco(crudo[s])
            if len(a) >= 60:
                base[s] = (a, (r["c"] * r["v"]).rolling(60).mean(), r["c"])
        if i % 2000 == 0:
            print(f"  barras {i}/{len(syms)} con datos {len(base)}", flush=True)
    cal = pd.DatetimeIndex(sorted(set().union(*[set(v[0].index) for v in base.values()])))
    assert cal.max() <= FIN and cal.min() >= INI
    cols = sorted(base)
    T, N = len(cal), len(cols)
    print(f"matriz {T} x {N}", flush=True)
    R = np.zeros((T, N), "float32"); hay = np.zeros((T, N), bool); Eg = np.zeros((T, N), "float32"); Ep = np.zeros((T, N), "float32")
    S = {(r, d): np.zeros((T, N), "float32") for r in REGLAS for d in (2, -1)}
    spf = sp.reindex(cal, method="ffill").fillna(False)
    for j, s in enumerate(cols):
        a, dv, px = base[s]
        c = a["c"].reindex(cal)
        ret = c / c.shift(1) - 1
        hay[:, j] = ret.notna().to_numpy()
        R[:, j] = ret.fillna(0).to_numpy()
        miembro = spf[s].to_numpy(dtype=bool) if s in spf.columns else np.zeros(T, bool)
        peq = ((dv >= 5e5) & (dv <= 1e7) & (px >= 2)).reindex(cal).fillna(False).to_numpy(dtype=bool) & ~miembro
        for E, base_e in ((Eg, miembro), (Ep, peq)):
            E[:, j] = pd.Series(base_e.astype("float32"), index=cal).shift(2).fillna(0).to_numpy() * hay[:, j]      # elegible con datos hasta t-2
        sig = reglas(a)
        for r in REGLAS:
            x = sig[r].reindex(cal)
            for d in (2, -1):
                S[(r, d)][:, j] = x.shift(d).fillna(0).to_numpy()
    base.clear()
    miembro_dias = int(spf.to_numpy().sum())
    con_precio = int(sum(spf[s].to_numpy(dtype=bool)[hay[:, j]].sum() for j, s in enumerate(cols) if s in spf.columns))
    pct_sin = 100 * (1 - con_precio / miembro_dias)
    print(f"miembro-dias sin precio {pct_sin:.2f}%", flush=True)
    out = {"tipo": "EXPLORACION diagnostico acciones diario", "codigo_sha": sha(), "rango": [str(cal.min().date()), str(cal.max().date())], "M_DSR": MX, "permutaciones": NPERM,
           "simbolos_pedidos": len(syms), "con_datos": N, "rechazados": len(malos), "grandes_pct_miembro_dias_sin_precio": pct_sin, "grandes_marcada": pct_sin > 2, "universos": {}}
    for nombre, E in (("grandes", Eg), ("pequenas", Ep)):
        out["universos"][nombre] = evalua(nombre, UNIV[nombre], S, R, E, cal)
        outdir = os.path.join(os.path.dirname(HERE), "results", "t2_matriz")
        os.makedirs(outdir, exist_ok=True)
        json.dump(out, open(os.path.join(outdir, "acciones_d.json"), "w"), indent=1)
    for nombre, u in out["universos"].items():
        print(nombre, "valores", u["valores_alguna_vez"], "mediana", u["elegibles_mediana"], "canario", round(u["canario_mejor_t"], 2))
        for x in u["res"]:
            print(" ", x["regla"], "p %.4f t %.2f sin %.2f estres %.2f exc %.1f%% DSR %.2f equil %.1fpb" % (x["p_perm"], x["t"], x["t_sin_coste"], x["t_estres"], x["exceso_anual_pct"], x["DSR_M235"], x["coste_equilibrio_pb"]))


if __name__ == "__main__":
    main()
