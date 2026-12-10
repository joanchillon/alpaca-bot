"""EXPLORACION (no resultado). Matriz de diagnostico y familia MTF, acciones intradia. SOLO 2016-01-04..2018-10-31. Solo agregados.
Universos: ETF (15), GRANDES (todos los miembros S&P 500 en cada fecha), PEQUENAS (muestra aleatoria semilla 20261210 de 300 de las que alguna vez cumplen el filtro; filtro por fecha con datos hasta t-2).
Matriz (M_DSR 235): R01-R10 x {ETF, grandes, pequenas} x {1h, 5m} = 60 + R13, R14 (R11/R12 diaria confirmada con histograma MACD de 4 h) x {ETF, grandes} = 4.
MTF (M_DSR 349): R01-R12 x {ETF, grandes} x {1h+4h, 15m+1h} = 48 + exposicion {tendencia, volatilidad, minimo} x {ETF, grandes} en 1h = 6.
Sesion regular; se mantiene durante la noche; 4h = 09:30-13:30 y 13:30-16:00. Senal al cierre t, operada al cierre t+1. Coste por lado: ETF y grandes 5 pb (estres 10), pequenas 20 (estres 40).
Permutacion por bloques de 63 d (mismo reorden de fechas para todos los valores, 2000) SOLO en celdas con t neto > 0 (en MTF: doble con media neta > 0); el resto p = 1 (no puede pasar BH)."""
import json
import os
import sys
import time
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
from t2_matriz_acciones import marco, pide, reglas  # noqa: E402

INI, FIN = pd.Timestamp("2016-01-04"), pd.Timestamp("2018-10-31")
ETFS = "SPY QQQ IWM DIA XLB XLE XLF XLI XLK XLP XLU XLV XLY TLT IEF".split()
BASE = ["R%02d" % i for i in range(1, 11)]
TODAS = ["R%02d" % i for i in range(1, 13)]
COSTE = {"etf": 5e-4, "grandes": 5e-4, "pequenas": 20e-4}
NPERM, M_MAT, M_MTF = 2000, 235, 349
T0, TOPE = time.time(), 280 * 60
OUT = {"tipo": "EXPLORACION diagnostico acciones intradia", "celdas": {}}
DEST = os.path.join(os.path.dirname(HERE), "results", "t2_matriz")


def guarda():
    os.makedirs(DEST, exist_ok=True)
    json.dump(OUT, open(os.path.join(DEST, "acciones_intra.json"), "w"), indent=1)


def barras5(api, syms, malos):
    """symbol -> (indice ET de la sesion regular, o h l c) en float32, en lotes de 5."""
    out = {}

    def pide5(g):
        params = {"symbols": ",".join(g), "timeframe": "5Min", "start": "2016-01-04T00:00:00Z", "end": "2018-10-31T23:59:00Z", "limit": 10000, "feed": "sip", "adjustment": "all"}
        try:
            return with_backoff(lambda: api._paged_bars("https://data.alpaca.markets/v2/stocks/bars", params))
        except AlpacaError as e:
            if e.status not in (400, 404, 422):
                raise
            if len(g) == 1:
                malos.append(g[0])
                return {}
            h = len(g) // 2
            return {**pide5(g[:h]), **pide5(g[h:])}

    for i in range(0, len(syms), 5):
        for s, raw in pide5(syms[i:i + 5]).items():
            df = pd.DataFrame(raw).set_index("t")[["o", "h", "l", "c"]].astype("float32")
            df.index = pd.DatetimeIndex(df.index).tz_convert("America/New_York").tz_localize(None)
            m = df.index.hour * 60 + df.index.minute
            df = df[(m >= 570) & (m < 960)]
            df = df[~df.index.duplicated()].sort_index()
            if len(df) > 400:
                assert df.index.max() < FIN + pd.Timedelta(days=1)
                out[s] = df
        if i % 100 == 0:
            print(f"  5m {i}/{len(syms)} min {int((time.time() - T0) / 60)}", flush=True)
    return out


def agrupa(df, minutos):
    """velas de `minutos` contadas desde las 09:30; indice = hora de CIERRE de la vela."""
    m = df.index.hour * 60 + df.index.minute - 570
    k = df.index.normalize() + pd.to_timedelta(570 + np.minimum((m // minutos + 1) * minutos, 390), unit="m")
    return df.groupby(k).agg({"o": "first", "h": "max", "l": "min", "c": "last"})


def diaria(df):
    return df.groupby(df.index.normalize()).agg({"o": "first", "h": "max", "l": "min", "c": "last"})


def hist(c):
    macd = c.ewm(span=12, adjust=False, min_periods=26).mean() - c.ewm(span=26, adjust=False, min_periods=26).mean()
    return macd - macd.ewm(span=9, adjust=False, min_periods=9).mean()


def calendario(marcos):
    return pd.DatetimeIndex(sorted(set().union(*[set(v.index) for v in marcos.values()])))


def base_matriz(marcos, cal, elig):
    cols = sorted(marcos)
    T, N = len(cal), len(cols)
    R = np.zeros((T, N), "float32")
    E = np.zeros((T, N), "float32")
    for j, s in enumerate(cols):
        c = marcos[s]["c"].reindex(cal).ffill()
        R[:, j] = (c / c.shift(1) - 1).fillna(0).to_numpy()
        E[:, j] = elig(s, cal) * c.shift(1).notna().to_numpy()
    return cols, R, E


def alinea(x, cal, desfase):
    return x.reindex(cal, method="ffill").shift(desfase).fillna(0).to_numpy(dtype="float32")


def contexto(R, E, coste, cal):
    usa = np.flatnonzero(E.sum(0))
    E, R = E[:, usa], R[:, usa]
    n = E.sum(1)
    Nn = np.where(n > 0, n, 1)[:, None].astype("float32")
    W = E / Nn
    B = (W * R).sum(1)
    dias = len(cal.normalize().unique())
    por_dia = len(cal) / dias
    bloque = int(round(63 * por_dia))
    return usa, E, R, W, B, 252 * por_dia, bloque


def serie(W, R, P, coste):
    w = W * P
    return (w * R).sum(1) - np.abs(np.diff(w, axis=0, prepend=w[:1])).sum(1) * coste, w


def t_(x):
    sd = x.std(ddof=1)
    return float(x.mean() / sd * len(x) ** .5) if sd else 0.0


def ordenes(rng, T, bloque):
    bl = [np.arange(i, min(i + bloque, T)) for i in range(0, T, bloque)]
    return np.concatenate([bl[j] for j in rng.permutation(len(bl))])


def dsr(res, M):
    v = np.var([x["sr_barra"] for x in res], ddof=1)
    g0 = 0.5772156649
    Z = NormalDist().inv_cdf
    sr0 = v ** .5 * ((1 - g0) * Z(1 - 1 / M) + g0 * Z(1 - 1 / (M * np.e)))
    for x in res:
        x["DSR"] = float(NormalDist().cdf((x["sr_barra"] - sr0) * (x["T"] - 1) ** .5 / max(1e-9, 1 - x["skew"] * x["sr_barra"] + (x["kurt"] - 1) / 4 * x["sr_barra"] ** 2) ** .5))


def celdas(nombre, pos, fut, R, E, coste, cal, M):
    """pos/fut: regla -> matriz T x N (ya desfasada)."""
    usa, E, R, W, B, anual, bloque = contexto(R, E, coste, cal)
    reglas_ = list(pos)
    P = {r: pos[r][:, usa] for r in reglas_}

    def stat(Pm, c=coste):
        neto, w = serie(W, R, Pm, c)
        ex = (neto - w.sum(1).mean() * B).astype("float64")
        return ex, neto.astype("float64"), w

    res = []
    for r in reglas_:
        ex, neto, w = stat(P[r])
        g = stat(P[r], 0.0)[0]
        rot = np.abs(np.diff(w, axis=0, prepend=w[:1])).sum(1)
        se = pd.Series(ex, index=cal)
        res.append({"regla": r, "t": t_(ex), "t_sin_coste": t_(g), "t_estres": t_(stat(P[r], 2 * coste)[0]), "sr_barra": float(ex.mean() / ex.std(ddof=1)) if ex.std() else 0.0,
                    "exceso_anual_pct": float(ex.mean() * anual * 100), "exceso_bruto_anual_pct": float(g.mean() * anual * 100), "sharpe_neto": float(neto.mean() / neto.std() * anual ** .5) if neto.std() else 0.0,
                    "sharpe_BH": float(B.mean() / B.std() * anual ** .5), "expo": float(w.sum(1).mean()), "rot_anual": float(rot.mean() * anual), "coste_equilibrio_pb": float(g.mean() / rot.mean() * 1e4) if rot.mean() else 0.0,
                    "skew": float(se.skew()), "kurt": float(se.kurtosis() + 3), "T": len(ex), "t_2016_17": t_(se[:"2017-12-31"].to_numpy()), "t_2018": t_(se["2018-01-01":].to_numpy()), "p_perm": 1.0})
    dsr(res, M)
    mirar = [x for x in res if x["t"] > 0]
    rng = np.random.default_rng(20261210)
    cuenta = {x["regla"]: 0 for x in mirar}
    hechas = 0
    while mirar and hechas < NPERM and time.time() - T0 < TOPE:
        o = ordenes(rng, len(cal), bloque)
        for x in mirar:
            cuenta[x["regla"]] += t_(stat(P[x["regla"]][o])[0]) >= x["t"]
        hechas += 1
    for x in mirar:
        x["p_perm"] = float((1 + cuenta[x["regla"]]) / (1 + hechas))
        x["permutaciones"] = hechas
    canario = max(t_(stat(fut[r][:, usa])[0]) for r in reglas_)
    OUT["celdas"][nombre] = {"activos": int(len(usa)), "coste_lado_pb": coste * 1e4, "elegibles_mediana": float(np.median(E.sum(1))), "canario_mejor_t": canario, "res": res}
    guarda()
    print(nombre, "canario %.1f" % canario, flush=True)
    for x in res:
        print("  %s p %.4f t %.2f sin %.2f exc %.0f%% rot %.0f eq %.1f DSR %.2f" % (x["regla"], x["p_perm"], x["t"], x["t_sin_coste"], x["exceso_anual_pct"], x["rot_anual"], x["coste_equilibrio_pb"], x["DSR"]), flush=True)


def pareadas(nombre, simple, conf, fut, R, E, coste, cal):
    usa, E, R, W, B, anual, bloque = contexto(R, E, coste, cal)
    res = []
    S = {r: simple[r][:, usa] for r in simple}
    C = {r: conf[r][:, usa] for r in simple}
    base = {}
    for r in S:
        ns, ws = serie(W, R, S[r], coste)
        nd, wd = serie(W, R, S[r] * C[r], coste)
        base[r] = ns.astype("float64")
        d = nd.astype("float64") - base[r]
        se = pd.Series(d)
        res.append({"regla": r, "t": t_(d), "sr_barra": float(d.mean() / d.std(ddof=1)) if d.std() else 0.0, "dif_anual_pct": float(d.mean() * anual * 100),
                    "sharpe_simple": float(ns.mean() / ns.std() * anual ** .5) if ns.std() else 0.0, "sharpe_doble": float(nd.mean() / nd.std() * anual ** .5) if nd.std() else 0.0, "sharpe_BH": float(B.mean() / B.std() * anual ** .5),
                    "expo_simple": float(ws.sum(1).mean()), "expo_doble": float(wd.sum(1).mean()), "doble_neta_anual_pct": float(nd.mean() * anual * 100),
                    "t_futuro": t_(serie(W, R, S[r] * fut[r][:, usa], coste)[0].astype("float64") - base[r]), "skew": float(se.skew()), "kurt": float(se.kurtosis() + 3), "T": len(d), "p_perm": 1.0})
    dsr(res, M_MTF)
    mirar = [x for x in res if x["doble_neta_anual_pct"] > 0]
    rng = np.random.default_rng(20261211)
    cuenta = {x["regla"]: 0 for x in mirar}
    hechas = 0
    while mirar and hechas < NPERM and time.time() - T0 < TOPE:
        o = ordenes(rng, len(cal), bloque)
        for x in mirar:
            r = x["regla"]
            cuenta[r] += t_(serie(W, R, S[r] * C[r][o], coste)[0].astype("float64") - base[r]) >= x["t"]
        hechas += 1
    for x in mirar:
        x["p_perm"] = float((1 + cuenta[x["regla"]]) / (1 + hechas))
        x["permutaciones"] = hechas
    OUT["celdas"][nombre] = {"activos": int(len(usa)), "res": res}
    guarda()
    print(nombre, flush=True)
    for x in res:
        print("  %s p %.4f t %.2f dif %.1f%% SR %.2f->%.2f BH %.2f" % (x["regla"], x["p_perm"], x["t"], x["dif_anual_pct"], x["sharpe_simple"], x["sharpe_doble"], x["sharpe_BH"]), flush=True)


def universos(api):
    rows = []
    for st in ("active", "inactive"):
        rows += api._req("GET", f"{PAPER}/v2/assets", params={"status": st, "asset_class": "us_equity"})
    cl = classify(rows)
    syms = sorted({a["symbol"] for a in rows if a.get("exchange") in ("NYSE", "NASDAQ", "AMEX") and not cl.get(a["symbol"])})
    sp = sp500_members(pd.bdate_range(INI, FIN))
    nunca = [s for s in syms if s not in sp.columns]
    dv, px, malos = {}, {}, []
    for i in range(0, len(nunca), 100):
        crudo = {}
        pide(api, nunca[i:i + 100], "raw", crudo, malos)
        for s, raw in crudo.items():
            r = marco(raw)
            if len(r) >= 60:
                dv[s], px[s] = (r["c"] * r["v"]).rolling(60).mean(), r["c"]
    pasa = {s: ((dv[s] >= 5e5) & (dv[s] <= 1e7) & (px[s] >= 2)) for s in dv}
    alguna = sorted(s for s in pasa if pasa[s].any())
    rng = np.random.default_rng(20261210)
    muestra = sorted(rng.choice(alguna, size=min(300, len(alguna)), replace=False).tolist())
    return sp, {s: pasa[s] for s in muestra}


def main():
    api = Alpaca(feed="sip")
    sp, peq = universos(api)
    OUT.update({"codigo_sha": sha(), "M_matriz": M_MAT, "M_MTF": M_MTF, "permutaciones_max": NPERM, "etf": len(ETFS), "grandes_pedidas": int(sp.shape[1]), "pequenas_muestra": len(peq)})

    def eg_etf(s, cal):
        return np.ones(len(cal), "float32")

    def eg_gr(s, cal):
        return sp[s].astype("float32").reindex(cal.normalize()).shift(0).fillna(0).to_numpy() if s in sp.columns else np.zeros(len(cal), "float32")

    def eg_pq(s, cal):
        x = peq[s].astype("float32").shift(2).fillna(0)          # decidido con datos hasta t-2
        return x.reindex(cal.normalize(), method="ffill").fillna(0).to_numpy()

    for nombre, syms, elig in (("etf", ETFS, eg_etf), ("grandes", sorted(sp.columns), eg_gr), ("pequenas", sorted(peq), eg_pq)):
        malos = []
        F = barras5(api, syms, malos)
        OUT[nombre + "_con_datos"] = len(F)
        coste = COSTE[nombre]
        H1 = {s: agrupa(F[s], 60) for s in F}
        for tf, marcos in (("1h", H1), ("5m", {s: v.set_axis(v.index + pd.Timedelta(minutes=5)) for s, v in F.items()})):
            cal = calendario(marcos)
            cols, R, E = base_matriz(marcos, cal, elig)
            S = {r: np.zeros_like(R) for r in BASE}
            Fu = {r: np.zeros_like(R) for r in BASE}
            for j, s in enumerate(cols):
                sig = reglas(marcos[s].astype("float64"))
                for r in BASE:
                    S[r][:, j] = alinea(sig[r], cal, 2)
                    Fu[r][:, j] = alinea(sig[r], cal, -1)
            celdas(f"{nombre}_{tf}", S, Fu, R, E, coste, cal, M_MAT)
        if nombre == "pequenas":
            break
        H4 = {s: agrupa(F[s], 240) for s in F}
        D = {s: diaria(F[s]).astype("float64") for s in F}
        # R13/R14: senal diaria R11/R12 confirmada con 4 h
        cal = calendario(D)
        cols, R, E = base_matriz(D, cal, elig)
        S = {r: np.zeros_like(R) for r in ("R13", "R14")}
        Fu = {r: np.zeros_like(R) for r in ("R13", "R14")}
        for j, s in enumerate(cols):
            sig = reglas(D[s])
            ok = (hist(H4[s]["c"].astype("float64")) > 0).astype("float32")
            c4 = ok.reindex(D[s].index + pd.Timedelta(hours=16), method="ffill").fillna(0).to_numpy()
            for r, b in (("R13", "R11"), ("R14", "R12")):
                x = sig[b] * c4
                S[r][:, j] = alinea(x, cal, 2)
                Fu[r][:, j] = alinea(x, cal, -1)
        celdas(f"{nombre}_d_conf4h", S, Fu, R, E, coste, cal, M_MAT)
        # MTF pareadas
        M15 = {s: agrupa(F[s], 15) for s in F}
        for etiqueta, corto, largo in (("1h_con_4h", H1, H4), ("15m_con_1h", M15, H1)):
            cal = calendario(corto)
            cols, R, E = base_matriz(corto, cal, elig)
            S = {r: np.zeros_like(R) for r in TODAS}
            C = {r: np.zeros_like(R) for r in TODAS}
            Fu = {r: np.zeros_like(R) for r in TODAS}
            for j, s in enumerate(cols):
                sb, sa = reglas(corto[s].astype("float64")), reglas(largo[s].astype("float64"))
                for r in TODAS:
                    S[r][:, j] = alinea(sb[r], cal, 2)
                    C[r][:, j] = alinea(sa[r], cal, 2)       # indices = cierre: solo velas mayores ya cerradas
                    Fu[r][:, j] = alinea(sa[r], cal, -1)
            pareadas(f"mtf_{nombre}_{etiqueta}", S, C, Fu, R, E, coste, cal)
        # exposicion 100/50/0 en 1h
        cal = calendario(H1)
        cols, R, E = base_matriz(H1, cal, elig)
        S = {r: np.zeros_like(R) for r in ("tendencia", "volatilidad", "minimo")}
        Fu = {r: np.zeros_like(R) for r in S}
        for j, s in enumerate(cols):
            c = H1[s]["c"].astype("float64")
            s50, s200 = c.rolling(50).mean(), c.rolling(200).mean()
            vol = c.pct_change().rolling(20).std()
            tend = ((c > s200).astype(float) + (s50 > s200).astype(float)) / 2
            v = pd.Series(np.where(vol <= vol.expanding(250).median(), 1.0, np.where(vol <= vol.expanding(250).quantile(0.80), 0.5, 0.0)), index=c.index)
            for r, x in (("tendencia", tend), ("volatilidad", v), ("minimo", np.minimum(tend, v))):
                S[r][:, j] = alinea(x, cal, 2)
                Fu[r][:, j] = alinea(x, cal, -1)
        celdas(f"mtf_{nombre}_exposicion_1h", S, Fu, R, E, coste, cal, M_MTF)
        if "SPY" in H1:
            c = H1["SPY"]["c"].astype("float64").reindex(cal).ffill()
            r_ = c.pct_change().fillna(0)
            OUT["celdas"][f"mtf_{nombre}_exposicion_1h"]["sharpe_SPY"] = float(r_.mean() / r_.std() * (252 * len(cal) / len(cal.normalize().unique())) ** .5)
            guarda()


if __name__ == "__main__":
    main()
