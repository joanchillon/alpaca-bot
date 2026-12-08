"""
A-FZ fase A (AJUSTE 2016-2022): SPY intradía con ETFs de factores (prueba propia; idea de Aleti, Bollerslev y Siggaard,
Management Science 2025, solo el resumen leído). Registro: research/registro/alpaca-2026-12-07-intradia-factores.md
(sha256 58c3e48e...), aceptado por el Validador. N = 1 (periodo propio "2023+ intradía, ETFs"). El OOS NO se calcula aquí.

- Medias horas h = 0..12 (9:30-16:00). Precio en la frontera T: cierre de la barra de 5 min que empieza en T-5
  (a las 9:30, la apertura de la primera barra); si falta, el último cierre del día antes de T (causal).
- Decisión al final de la media hora h (h = 0..11) para la media hora h+1. Variables: rendimiento de cada ETF menos SPY
  en h, rendimiento de SPY en h y el hueco de apertura de SPY (solo en h = 0). Objetivo: SPY en la media hora h+1.
- Ridge con constante; variables estandarizadas con la ventana; ventana = las 250 sesiones anteriores (solo datos de
  días ya cerrados). F1/F2/F3: lambda = 0,01 n, 0,1 n y 1 n (n = filas de la ventana).
- Solo largo: compra si predicción > 2 x coste de ida y vuelta (= 4c). Fill al cierre de la primera barra de 5 min de
  h+1 (5 min de latencia); salida al final de h+1 o a las 15:55. Coste c por lado = max(1 pb, media horquilla de SPY de
  la tabla de A-COST, congelada: COSTE_RUN y COSTE_SHA). Puerta también con 2c; 5 pb solo informativo.
- Puertas de la fase A: >= 200 medias horas sobre el umbral (si no, se cierra por inutilidad sin mirar el alfa);
  alfa frente a SPY + T-bills con la misma vol > 0, t NW 5 >= 1,5, >= 200 operaciones, alfa > 0 en >= 4 de 6 bloques.
  Como máximo 1 al OOS (la de mayor t).
- Control: las mismas operaciones (hora y duración) en días al azar, 200 sorteos. Antifuturo en 20 momentos.
  Réplica por eventos (barra a barra) en 30 días. Informativo: largo y corto, objetivo de 25 min, coeficientes medios,
  parte de la ganancia en días de volatilidad realizada alta, PBO (CSCV, 6 bloques), bootstrap de 1 día.
Datos: clave de solo datos (A 3.1). Etiqueta: BACKTEST (ajuste).
"""
import hashlib
import json
import math
import os
import sys
from datetime import datetime, timezone
from itertools import combinations

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import data as DM  # noqa: E402
from rev16_momo import sha  # noqa: E402
from rev16_var_faseA import nw_t  # noqa: E402
from boot_risk import boot_sharpe_dd  # noqa: E402

ETFS = ["MTUM", "QUAL", "USMV", "VLUE", "IWM", "QQQ", "XLK", "XLF", "XLE", "XLU", "XLV", "XLP", "XLY", "TLT", "HYG"]
SYMS = ["SPY"] + ETFS
FIT0, FIT1 = "2016-01-04", "2022-12-30"
WIN = 250
FRACS = {"F1": 0.01, "F2": 0.1, "F3": 1.0}
B = [570 + 30 * h for h in range(14)]                      # fronteras 9:30 ... 16:00 (minutos)
EXIT_LAST = 955                                            # 15:55
COSTE_RUN = "47916433603"                                  # run conjunto con A-COST (congelado antes de esta fase)
COSTE_SHA = "50d1744f4a0866be230c3f4eaf5da3eb766877406da64929b6279c0988da50bd"  # sha256 de cost_momo_47916433603.json (git show)
N_CTRL, SEED = 200, 20261207
REGISTRO = "research/registro/alpaca-2026-12-07-intradia-factores.md (sha256 58c3e48e1d...)"


def coste_spy(outdir):
    p = os.path.join(outdir, f"cost_momo_{COSTE_RUN}.json")
    h = hashlib.sha256(open(p, "rb").read()).hexdigest()
    if COSTE_SHA and h != COSTE_SHA:
        sys.exit(f"el archivo de coste no coincide: {h}")
    tab = [r for r in json.load(open(p))["tabla_informativa"] if r["simbolo"] == "SPY"]
    mh = float(np.mean([r["media"] for r in tab]))
    return max(1.0, mh) / 1e4, {"archivo": os.path.basename(p), "sha256": h, "media_horquilla_SPY_pb": mh,
                                "c_pb": max(1.0, mh)}


def grid(df):
    """Días x minutos de frontera: precio en cada frontera (causal) y precio de entrada (frontera + 5 min)."""
    x = df.copy()
    day = x.index.normalize()
    mins = x.index.hour * 60 + x.index.minute
    close = pd.Series(x["c"].values, index=pd.MultiIndex.from_arrays([day, mins])).unstack()
    close = close.reindex(columns=range(570, 960, 5)).ffill(axis=1)      # último cierre conocido dentro del día
    op = pd.Series(x["o"].values, index=pd.MultiIndex.from_arrays([day, mins])).unstack().reindex(columns=[570])[570]
    P = pd.DataFrame(index=close.index)
    P[570] = op
    for t in B[1:] + [EXIT_LAST]:
        P[t] = close[t - 5] if t - 5 in close.columns else np.nan
    E = pd.DataFrame({t: close[t] for t in B[1:-1]}, index=close.index)  # entrada: cierre de la barra que empieza en t
    return P, E


def build(five):
    G = {s: grid(five[s]) for s in SYMS}
    days = G["SPY"][0].index
    G = {s: (G[s][0].reindex(days), G[s][1].reindex(days)) for s in SYMS}
    R = {s: pd.DataFrame({h: G[s][0][B[h + 1]] / G[s][0][B[h]] - 1 for h in range(13)}) for s in SYMS}
    gap = G["SPY"][0][570] / G["SPY"][0][960].shift() - 1
    rows = []
    for h in range(12):
        f = {f"{e}-SPY": R[e][h] - R["SPY"][h] for e in ETFS}
        f["SPY"] = R["SPY"][h]
        f["gap"] = gap if h == 0 else 0.0 * gap
        df = pd.DataFrame(f)
        df["y"] = R["SPY"][h + 1]
        ent = G["SPY"][1][B[h + 1]]
        ext = G["SPY"][0][B[h + 2]] if h + 1 < 12 else G["SPY"][0][EXIT_LAST]
        df["y25"] = ext / ent - 1
        df["h"] = h
        df["dia"] = days
        rows.append(df)
    X = pd.concat(rows).sort_values(["dia", "h"]).reset_index(drop=True)
    return X, days


FEATS = [f"{e}-SPY" for e in ETFS] + ["SPY", "gap"]


def fit_predict(X, days, frac, target="y", d_from=None, d_to=None):
    """Ventana móvil de 250 sesiones (solo días anteriores), reestimada cada día."""
    pred = pd.Series(np.nan, index=X.index)
    coef = []
    di = {d: i for i, d in enumerate(days)}
    X = X.assign(_i=X["dia"].map(di))
    ok = X[FEATS + [target]].notna().all(axis=1)
    for i, d in enumerate(days):
        if i < WIN or (d_from is not None and d < d_from) or (d_to is not None and d > d_to):
            continue
        tr = X[ok & (X._i >= i - WIN) & (X._i < i)]
        te = X[(X._i == i) & X[FEATS].notna().all(axis=1)]
        if len(tr) < WIN * 6 or not len(te):
            continue
        mu, sd = tr[FEATS].mean(), tr[FEATS].std().replace(0, 1.0)
        Z = ((tr[FEATS] - mu) / sd).to_numpy(copy=True)
        Z[:, FEATS.index("gap")] = np.where(tr["h"].values == 0, Z[:, FEATS.index("gap")], 0.0)
        yb = tr[target].mean()
        n = len(tr)
        beta = np.linalg.solve(Z.T @ Z + frac * n * np.eye(len(FEATS)), Z.T @ (tr[target].values - yb))
        Zt = ((te[FEATS] - mu) / sd).to_numpy(copy=True)
        Zt[:, FEATS.index("gap")] = np.where(te["h"].values == 0, Zt[:, FEATS.index("gap")], 0.0)
        pred.loc[te.index] = yb + Zt @ beta
        coef.append(beta)
    return pred, (np.mean(coef, axis=0) if coef else None)


def trades(X, pred, c, long_short=False):
    on = pred > 4 * c
    sh = (pred < -4 * c) if long_short else pd.Series(False, index=pred.index)
    r = X["y25"].where(on, 0.0) - X["y25"].where(sh, 0.0) - 2 * c * (on | sh)
    return r.fillna(0.0), (on | sh)


def daily(X, r, days):
    return r.groupby(X["dia"]).sum().reindex(days).fillna(0.0)


def alpha(r, spy, rf):
    ex, sx = r - rf, spy - rf
    k = ex.std() / sx.std() if sx.std() > 0 else 0.0
    d = ex - k * sx
    return d, {"alfa_anual": float(d.mean() * 252), "t_nw5": nw_t(d.values, 5), "k": float(k),
               "sharpe": float(ex.mean() / ex.std() * math.sqrt(252)) if ex.std() > 0 else 0.0,
               "rend_anual": float(r.mean() * 252),
               "caida_max": float(((1 + r).cumprod() / (1 + r).cumprod().cummax() - 1).min())}


def control(X, on, c, fdays, spy, rf, rng):
    """Mismas operaciones (misma media hora del día), cada una en un día del ajuste al azar."""
    idx = X.index[on]
    hs = X.loc[idx, "h"].values
    by_h = {h: X.index[(X["h"] == h) & X["dia"].isin(fdays) & X["y25"].notna()].values for h in range(12)}
    ts, al = [], []
    for _ in range(N_CTRL):
        pick = np.array([rng.choice(by_h[h]) for h in hs])
        arr = np.zeros(len(X))
        np.add.at(arr, X.index.get_indexer(pick), X.loc[pick, "y25"].values - 2 * c)
        d, m = alpha(daily(X, pd.Series(arr, index=X.index), fdays), spy, rf)
        ts.append(m["t_nw5"])
        al.append(m["alfa_anual"])
    ts, al = np.array(ts), np.array(al)
    return {"sorteos": N_CTRL, "t_mediana": float(np.nanmedian(ts)), "t_p95": float(np.nanquantile(ts, 0.95)),
            "alfa_p95": float(np.nanquantile(al, 0.95)), "para": bool(np.nanmedian(ts) >= 2)}


def bloques(d, k=6):
    return [float(x.mean() * 252) for x in np.array_split(d, k)]


def pbo(D, S=6):
    M = np.array([D.values[b].mean(0) for b in np.array_split(np.arange(len(D)), S)])
    lam = []
    for cmb in combinations(range(S), S // 2):
        i = np.zeros(S, bool)
        i[list(cmb)] = True
        a, b = M[i].mean(0), M[~i].mean(0)
        best = int(np.argmax(a))
        w = ((b < b[best]).sum() + 0.5) / len(b)
        lam.append(math.log(w / (1 - w)))
    return float((np.array(lam) <= 0).mean())


def recorte(five, days, d):
    """Solo las sesiones que necesita la ventana del día d (para que las comprobaciones sean rápidas)."""
    i = days.get_loc(d)
    d0 = days[max(0, i - WIN - 2)]
    return {s: df[df.index >= d0] for s, df in five.items()}


def antifuturo(five, days, frac, rng, n=20):
    """Altera todas las barras posteriores a la decisión y comprueba que la predicción en ese momento no cambia."""
    fallos, hechos = 0, 0
    cand = [d for d in days[WIN + 5:] if d <= pd.Timestamp(FIT1)]
    for d in rng.choice(cand, n, replace=False):
        d = pd.Timestamp(d)
        h = int(rng.integers(0, 12))
        tcut = d + pd.Timedelta(minutes=B[h + 1])
        base = recorte(five, days, d)
        X, dd = build(base)
        pert = {}
        for s, df in base.items():
            m = df.index >= tcut                        # barras que empiezan en la frontera o después
            g = pd.Series(rng.uniform(0.8, 1.2, m.sum()), index=df.index[m])
            x = df.copy()
            for col in "ohlc":
                x.loc[m, col] = x.loc[m, col] * g
            pert[s] = x
        Xp, dp = build(pert)
        p0, _ = fit_predict(X, dd, frac, d_from=d, d_to=d)
        p1, _ = fit_predict(Xp, dp, frac, d_from=d, d_to=d)
        i0 = X.index[(X["dia"] == d) & (X["h"] == h)]
        i1 = Xp.index[(Xp["dia"] == d) & (Xp["h"] == h)]
        if len(i0) and len(i1) and not np.isnan(p0.loc[i0[0]]):
            hechos += 1
            fallos += int(not np.isclose(p0.loc[i0[0]], p1.loc[i1[0]], rtol=0, atol=1e-12))
    return {"momentos": hechos, "fallos": fallos, "ok": fallos == 0}


def replica_eventos(five, days, frac, c, X, on_vec, rng, n=30):
    """Barra a barra: en cada frontera solo se ven las barras ya terminadas; se comparan las decisiones."""
    cand = [d for d in days[WIN + 5:] if d <= pd.Timestamp(FIT1)]
    dif, tot = 0, 0
    for d in rng.choice(cand, n, replace=False):
        d = pd.Timestamp(d)
        for h in range(12):
            tcut = d + pd.Timedelta(minutes=B[h + 1])
            seen = {s: df[df.index < tcut] for s, df in recorte(five, days, d).items()}
            Xs, ds = build(seen)
            p, _ = fit_predict(Xs, ds, frac, d_from=d, d_to=d)
            i = Xs.index[(Xs["dia"] == d) & (Xs["h"] == h)]
            if not len(i) or np.isnan(p.loc[i[0]]):
                continue
            j = X.index[(X["dia"] == d) & (X["h"] == h)]
            tot += 1
            dif += int(bool(p.loc[i[0]] > 4 * c) != bool(on_vec.loc[j[0]]))
    return {"decisiones": tot, "distintas": dif, "ok": dif == 0}


def main():
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    md, js = os.path.join(outdir, f"fz_faseA_{run}.md"), os.path.join(outdir, f"fz_faseA_{run}.json")
    if os.path.exists(md) or os.path.exists(js):
        sys.exit("ya existe: no se sobrescribe")
    c, cinfo = coste_spy(outdir)
    print(f"COSTE CONGELADO: {json.dumps(cinfo)}", flush=True)
    D = DM.Data()
    five = D.intraday(SYMS, start=datetime(2016, 1, 1, tzinfo=timezone.utc))
    five = {s: df[(df.index >= FIT0) & (df.index < pd.Timestamp(FIT1) + pd.Timedelta(days=1))] for s, df in five.items()}
    five = {s: df[~df.index.normalize().isin(DM.HALF_DAYS)] for s, df in five.items()}   # BUG-A3: sin medias sesiones
    dly = D.daily(["SPY", "BIL"])
    X, days = build(five)
    fdays = days[WIN:]
    spy = dly["SPY"]["c"].pct_change().reindex(fdays).fillna(0.0)
    rf = dly["BIL"]["c"].pct_change().reindex(fdays).fillna(0.0)
    cob = {"dias": len(days), "dias_con_prediccion_posible": len(fdays), "primer_dia_prediccion": str(fdays[0].date()),
           "medias_horas": int(len(X)), "filas_completas": int(X[FEATS + ["y", "y25"]].notna().all(axis=1).sum()),
           "dias_sin_barra_por_simbolo": {s: int(len(days) - five[s].index.normalize().nunique()) for s in SYMS}}
    rv = X[X.h >= 0].groupby("dia")["SPY"].apply(lambda x: float(np.sqrt((x ** 2).sum()))).shift().reindex(fdays)
    alta = rv > rv.median()
    rng = np.random.default_rng(SEED)
    res, dser, preds = {}, {}, {}
    for v, fr in FRACS.items():
        pred, beta = fit_predict(X, days, fr)
        preds[v] = pred
        r, on = trades(X, pred, c)
        n_sobre = int(on.sum())
        rd = daily(X, r, fdays)
        d, m = alpha(rd, spy, rf)
        m2 = alpha(daily(X, X["y25"].where(pred > 4 * c, 0.0).fillna(0.0) - 4 * c * (pred > 4 * c), fdays), spy, rf)[1]
        r5 = X["y25"].where(pred > 4 * c, 0.0).fillna(0.0) - 2 * 0.0005 * (pred > 4 * c)
        rls, _ = trades(X, pred, c, long_short=True)
        p25, _ = fit_predict(X, days, fr, target="y25")
        r25, on25 = trades(X, p25, c)
        res[v] = {"lambda_frac_n": fr, "medias_horas_sobre_umbral": n_sobre, "inutil": n_sobre < 200,
                  "operaciones": n_sobre, **m, "alfa_2c": m2["alfa_anual"],
                  "alfa_5pb_informativo": alpha(daily(X, r5, fdays), spy, rf)[1]["alfa_anual"],
                  "bloques_alfa": bloques(d), "bloques_positivos": int(sum(x > 0 for x in bloques(d))),
                  "largo_corto_informativo": alpha(daily(X, rls, fdays), spy, rf)[1],
                  "objetivo_25min_informativo": {**alpha(daily(X, r25, fdays), spy, rf)[1], "operaciones": int(on25.sum())},
                  "ganancia_dias_vol_alta_frac": float(rd[alta].sum() / rd.sum()) if rd.sum() != 0 else None,
                  "coef_medios": dict(zip(FEATS, map(float, beta))) if beta is not None else None,
                  "operaciones_por_media_hora": {int(k): int(x) for k, x in X.loc[on, "h"].value_counts().sort_index().items()},
                  "boot_1d": boot_sharpe_dd(rd.values, 1)}
        res[v]["control_azar"] = control(X, on, c, fdays, spy, rf, rng) if n_sobre >= 20 else None
        dser[v] = d
        res[v]["pasa"] = bool(not res[v]["inutil"] and m["alfa_anual"] > 0 and m["t_nw5"] >= 1.5 and n_sobre >= 200
                              and res[v]["bloques_positivos"] >= 4 and m2["alfa_anual"] > 0
                              and not (res[v]["control_azar"] or {}).get("para", False))
    ok = sorted([v for v in FRACS if res[v]["pasa"]], key=lambda v: -res[v]["t_nw5"])
    eleg = ok[:1]
    vchk = eleg[0] if eleg else max(FRACS, key=lambda v: res[v]["operaciones"])
    on_chk = preds[vchk] > 4 * c
    af = antifuturo(five, days, FRACS[vchk], np.random.default_rng(SEED + 1))
    rep = replica_eventos(five, days, FRACS[vchk], c, X, on_chk, np.random.default_rng(SEED + 2))
    out = {"tipo": "A-FZ fase A (AJUSTE, BACKTEST)", "codigo_sha": sha(), "ejecucion": run, "registro": REGISTRO,
           "coste": cinfo, "cobertura": cob, "pbo_cscv6_informativa": pbo(pd.DataFrame(dser)),
           "antifuturo": {"variante": vchk, **af}, "replica_eventos": {"variante": vchk, **rep},
           "resultados": res, "elegida": eleg}
    os.makedirs(outdir, exist_ok=True)
    json.dump(out, open(js, "w"), indent=1, default=str)
    lines = [f"# A-FZ fase A (AJUSTE {FIT0}..{FIT1}, BACKTEST)", "", f"Código {sha()}, ejecución {run}. {REGISTRO}.",
             f"Coste c = {cinfo['c_pb']:.2f} pb por lado (A-COST {cinfo['archivo']}, sha256 {cinfo['sha256']}).", "",
             "| variante | medias horas > umbral | alfa/año | t NW5 | bloques + | alfa 2c | control t p95 | pasa |",
             "|---|---|---|---|---|---|---|---|"]
    for v in FRACS:
        x = res[v]
        ct = x["control_azar"]["t_p95"] if x["control_azar"] else float("nan")
        lines.append(f"| {v} | {x['medias_horas_sobre_umbral']} | {x['alfa_anual']:.2%} | {x['t_nw5']:.2f} | "
                     f"{x['bloques_positivos']}/6 | {x['alfa_2c']:.2%} | {ct:.2f} | {x['pasa']} |")
    lines += ["", f"Antifuturo: {json.dumps(out['antifuturo'])}", f"Réplica por eventos: {json.dumps(out['replica_eventos'])}",
              f"PBO (informativa): {out['pbo_cscv6_informativa']:.2f}", f"Cobertura: {json.dumps(cob)}", "",
              f"ELEGIDA PARA OOS: {eleg}"]
    open(md, "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
