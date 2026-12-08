"""
A7/P1 periodicidad intradía, FASE A (AJUSTE 2019-01-02 .. 2022-12-30). Alpaca tester 2.
Registro: research/registro/alpaca-2026-12-08-periodicidad-intradia-v2.md (sha256 8a27808f...). El OOS NO se calcula aquí.

- 13 ETFs fijos. Franjas k = 0..11 (10:00-10:30 ... 15:30-15:55). Precio en la frontera T = cierre de la barra de 5 min
  que empieza en T-5 (9:30: apertura de la primera barra). Rendimiento de franja = P(fin)/P(inicio) - 1.
- Señal al empezar la franja k del día t: media de la franja k en las 20 sesiones válidas anteriores (>= 15 con dato).
  Se elige el ETF con la media más alta; entra si media > 2 x coste de ida y vuelta (= 4c). Entrada al precio de la
  frontera (cierre de la barra que termina al empezar la franja), salida al final de la franja. Solo largo, 1 posición.
- Coste por lado c: SPY y QQQ 2 pb (max(1, media horquilla A-COST) + 1), resto 3 pb. Estrés 2c.
- Sesiones con < 78 barras de SPY: fuera (D3). Franja de un ETF con > 2 barras sin dato (de las 6 + frontera): sin dato.
- Métrica: P&L diario del sleeve (0 si no opera), media anual y t NW(5) sobre los días.
- Controles: hora equivocada (franja k-1), ETF al azar (200 sorteos), positivo (+25 pb a XLK a las 14:00), canario
  (incluye hoy: debe rechazarse), antifuturo (20 momentos).
Condiciones del Validador (LOG 22:09Z y 22:10Z): (1) 'hora equivocada' en la franja 10:00-10:30: la franja 9:30-10:00
  se usa SOLO como señal de ese control (k = -1), nunca en la regla. (2) informativo: entrada a la apertura de la primera
  barra de la franja. (3) operación media frente al coste por ETF. (4) manifiesto con la cobertura por ETF, escrito antes
  de calcular resultados. (5) el OOS irá en un commit posterior que exigirá el sha256 de periodicidad_ajuste.json.
  (6) el control positivo usa solo rendimientos del ajuste. No se descarga nada posterior a 2022-12-31.
D2: caché NUEVA y vacía (BT_CACHE propio de este run), sin ampliar ninguna caché anterior.
Datos: clave de solo datos (A 3.1). Etiqueta: BACKTEST (ajuste).
"""
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

os.environ["BT_CACHE"] = os.path.expanduser(f"~/.btcache_t2_fresh_{os.environ.get('GITHUB_RUN_ID', 'local')}")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

SYMS = ["SPY", "QQQ", "IWM", "DIA", "XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]
COST = {s: (2e-4 if s in ("SPY", "QQQ") else 3e-4) for s in SYMS}
COSTE_ARCHIVO = "results/coste605_2026-12/r605.json (local) sha256 8f360d23c1addb6980a09275854122715247f9fd18dce4f7fe661c68510df71c"
FIT0, FIT1 = "2019-01-02", "2022-12-30"
DL_START = datetime(2018, 11, 1, tzinfo=timezone.utc)
KS = list(range(-1, 12))                      # -1 = 9:30-10:00 (solo para la hora equivocada de k = 0)
START = {k: 600 + 30 * k for k in KS}          # minutos desde medianoche
END = {k: (START[k] + 30 if k < 11 else 955) for k in KS}
WIN, MINOBS = 20, 15
N_CTRL, SEED = 200, 20261208
REGISTRO = "research/registro/alpaca-2026-12-08-periodicidad-intradia-v2.md (sha256 8a27808fa2ef81f0...)"


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def nw_t(x, lags=5):
    x = np.asarray(x, float)
    n = len(x)
    e = x - x.mean()
    s = e @ e / n
    for L in range(1, lags + 1):
        s += 2 * (1 - L / (lags + 1)) * (e[L:] @ e[:-L]) / n
    return float(x.mean() / np.sqrt(s / n)) if s > 0 else float("nan")


def grid(df):
    day = df.index.normalize()
    mins = df.index.hour * 60 + df.index.minute
    C = pd.Series(df["c"].values, index=pd.MultiIndex.from_arrays([day, mins])).unstack().reindex(columns=range(570, 960, 5))
    O = pd.Series(df["o"].values, index=pd.MultiIndex.from_arrays([day, mins])).unstack().reindex(columns=[570])[570]
    return C, O


def slot_returns(C, O):
    """R[k]: rendimiento de franja; NaN si > 2 barras sin dato entre la frontera y el final."""
    miss = C.isna()
    Cf = C.ffill(axis=1)
    R = {}
    for k in KS:
        s, e = START[k], END[k]
        p0 = O if s == 570 else Cf[s - 5]
        p1 = Cf[e - 5]
        cols = [m for m in range(s - 5 if s > 570 else 570, e, 5)]
        nmiss = miss[cols].sum(axis=1)
        r = p1 / p0 - 1
        r[nmiss > 2] = np.nan
        R[k] = r
    return pd.DataFrame(R)


def hist_mean(Rk, lag=1, win=WIN):
    """Media de las `win` sesiones anteriores. lag = 1 es lo registrado; lag = 0 (incluye hoy) es el canario."""
    idx = Rk.index
    last = idx[:-lag] if lag else idx
    if lag == 0 or not all(a < b for a, b in zip(last, idx[lag:])):
        raise ValueError("FUGA: la ventana de la señal incluye el propio día")
    return Rk.shift(lag).rolling(win, min_periods=int(np.ceil(MINOBS * win / WIN))).mean()


def decide(R, days_eval, sig_k_offset=0, win=WIN, thr_mult=4.0, top=1):
    """Devuelve lista de operaciones (día, k, símbolos, rendimiento bruto)."""
    means = {s: {k: hist_mean(R[s][k], 1, win) for k in KS} for s in SYMS}
    trades = []
    for k in range(12):
        ks = k - sig_k_offset
        M = pd.DataFrame({s: means[s][ks] for s in SYMS}).loc[days_eval]
        T = pd.DataFrame({s: R[s][k] for s in SYMS}).loc[days_eval]
        thr = pd.Series({s: thr_mult * COST[s] for s in SYMS})
        ok = M.gt(thr, axis=1) & T.notna()
        Mo = M.where(ok)
        for d in Mo.index:
            row = Mo.loc[d].dropna()
            if not len(row):
                continue
            pick = list(row.sort_values(ascending=False).index[:top])
            trades.append((d, k, pick, float(np.mean([T.at[d, s] for s in pick])),
                           float(np.mean([2 * COST[s] for s in pick]))))
    return trades


def daily(trades, days, stress=1.0):
    pnl = pd.Series(0.0, index=days)
    for d, k, pick, r, c in trades:
        pnl[d] += r - stress * c
    return pnl


def summary(trades, days, stress=1.0):
    p = daily(trades, days, stress)
    net = np.array([r - stress * c for _, _, _, r, c in trades]) if trades else np.array([])
    tot = net.sum() if len(net) else 0.0
    years = p.groupby(p.index.year).sum()
    return {"operaciones": len(trades), "dias": len(days), "media_anual": float(p.mean() * 252), "t_nw5": nw_t(p.values),
            "media_por_op_pb": float(net.mean() * 1e4) if len(net) else None,
            "anios_positivos": int((years > 0).sum()), "por_anio": {int(y): float(v) for y, v in years.items()},
            "max_op_sobre_ganancia": float(net.max() / tot) if tot > 0 else None}


def main():
    import data as DM
    outdir = os.path.join(os.path.dirname(HERE), "results", "tester2")
    os.makedirs(outdir, exist_ok=True)
    res = {"etiqueta": "BACKTEST (ajuste, fase A)", "registro": REGISTRO, "script_sha256": sha(os.path.abspath(__file__)),
           "commit": os.environ.get("GITHUB_SHA"), "run_id": os.environ.get("GITHUB_RUN_ID"),
           "cache": os.environ["BT_CACHE"], "coste": {s: COST[s] * 1e4 for s in SYMS}, "coste_fuente": COSTE_ARCHIVO,
           "generado_utc": datetime.now(timezone.utc).isoformat()}
    D = DM.Data()
    D.end = datetime(2022, 12, 31, 23, 0, tzinfo=timezone.utc)   # el OOS ni se descarga
    five = D.intraday(SYMS, start=DL_START)
    cov = {}
    G = {}
    for s in SYMS:
        df = five.get(s)
        if df is None or not len(df):
            sys.exit(f"sin datos de {s}")
        df = df[(df.index >= "2018-11-01") & (df.index < pd.Timestamp(FIT1) + pd.Timedelta(days=1))]
        G[s] = grid(df)
        cov[s] = {"primera_barra": str(df.index[0]), "ultima_barra": str(df.index[-1]), "barras": int(len(df)),
                  "sesiones": int(G[s][0].shape[0])}
    nbar = G["SPY"][0].notna().sum(axis=1)
    valid = nbar.index[nbar >= 78]
    res["d3_sesiones_excluidas"] = [str(d.date()) for d in nbar.index[nbar < 78]]
    R = {}
    for s in SYMS:
        C, O = G[s]
        C, O = C.reindex(valid), O.reindex(valid)
        R[s] = slot_returns(C, O)
        cov[s]["franjas_sin_dato_ajuste"] = int(R[s].loc[FIT0:FIT1, list(range(12))].isna().sum().sum())
    res["cobertura"] = cov
    days = valid[(valid >= FIT0) & (valid <= FIT1)]
    res["sesiones_ajuste"] = len(days)
    # (4) manifiesto con la cobertura, antes de cualquier resultado
    man = {k: res[k] for k in ("registro", "script_sha256", "commit", "run_id", "cache", "generado_utc",
                               "cobertura", "d3_sesiones_excluidas", "sesiones_ajuste")}
    with open(os.path.join(outdir, "periodicidad_manifiesto.json"), "w", encoding="utf-8") as f:
        json.dump(man, f, indent=1, ensure_ascii=False, default=str)
    print(json.dumps({"cobertura": cov, "sesiones_ajuste": len(days)}, default=str), flush=True)

    # canario
    try:
        hist_mean(R["SPY"][0], lag=0)
        sys.exit("Canario aceptado: la campaña se para")
    except ValueError:
        res["canario"] = "rechazado"

    tr = decide(R, days)
    main_s = summary(tr, days)
    res["principal"] = main_s
    res["estres_2x"] = summary(tr, days, 2.0)
    pd.DataFrame([(str(d.date()), k, p[0], r, c) for d, k, p, r, c in tr],
                 columns=["dia", "franja", "etf", "r_bruto", "coste_ida_vuelta"]).to_csv(
        os.path.join(outdir, "periodicidad_ajuste_operaciones.csv"), index=False)
    res["reparto_franja"] = pd.Series([k for _, k, _, _, _ in tr]).value_counts().sort_index().to_dict()
    res["reparto_etf"] = pd.Series([p[0] for _, _, p, _, _ in tr]).value_counts().to_dict()

    # (3) operación media frente al coste, por ETF
    por = {}
    for s_ in SYMS:
        x = np.array([r for _, _, p, r, _ in tr if p[0] == s_])
        if len(x):
            por[s_] = {"operaciones": int(len(x)), "bruto_medio_pb": float(x.mean() * 1e4),
                       "coste_ida_vuelta_pb": float(2 * COST[s_] * 1e4), "neto_medio_pb": float((x.mean() - 2 * COST[s_]) * 1e4)}
    res["por_etf_vs_coste"] = por
    # (2) informativo: entrada a la apertura de la primera barra de la franja
    OP = {}
    for s_ in SYMS:
        df = five[s_]
        df = df[df.index < pd.Timestamp(FIT1) + pd.Timedelta(days=1)]
        mins = df.index.hour * 60 + df.index.minute
        OP[s_] = pd.Series(df["o"].values, index=pd.MultiIndex.from_arrays([df.index.normalize(), mins]))
    alt, sin = [], 0
    for d, k, p, r, c in tr:
        row = G[p[0]][0].loc[d].ffill()
        op = OP[p[0]].get((d, START[k]), np.nan)
        if np.isnan(op):
            sin += 1
            continue
        alt.append((d, k, p, float(row[END[k] - 5] / op - 1), c))
    res["informativo_entrada_apertura"] = dict(summary(alt, days), sin_barra_de_apertura=sin)

    # hora equivocada
    wrong = decide(R, days, sig_k_offset=1)
    res["hora_equivocada"] = summary(wrong, days)

    # control negativo: mismos (día, franja), ETF al azar
    rng = np.random.default_rng(SEED)
    T = {k: pd.DataFrame({s: R[s][k] for s in SYMS}).loc[days] for k in range(12)}
    ts = []
    for _ in range(N_CTRL):
        rnd = []
        for d, k, _, _, _ in tr:
            row = T[k].loc[d].dropna()
            s = row.index[rng.integers(len(row))]
            rnd.append((d, k, [s], float(row[s]), 2 * COST[s]))
        ts.append(summary(rnd, days)["t_nw5"])
    res["control_negativo"] = {"sorteos": N_CTRL, "semilla": SEED, "mediana_t": float(np.median(ts)),
                               "p95_t": float(np.percentile(ts, 95)), "para": bool(np.median(ts) >= 2)}  # registro: t >= 2 (sesgo a favor)

    # control positivo: +25 pb a XLK en la franja 14:00 (k = 8)
    R2 = {s: R[s].copy() for s in SYMS}
    R2["XLK"][8] = R2["XLK"][8] + 0.0025
    tp = decide(R2, days)
    k8 = [p[0] for d, k, p, _, _ in tp if k == 8]
    frac = sum(1 for x in k8 if x == "XLK") / len(days)
    # t sobre las operaciones de la franja plantada (k = 8): el resto de franjas no tiene efecto plantado
    sp = summary([x for x in tp if x[1] == 8], days)
    res["control_positivo"] = {"frac_dias_XLK_k8": frac, "t_nw5_franja_k8": sp["t_nw5"],
                               "t_nw5_total_informativo": summary(tp, days)["t_nw5"],
                               "pasa": bool(frac > 0.8 and sp["t_nw5"] >= 2)}

    # antifuturo: 20 momentos; alterar todo lo posterior al inicio de la franja no cambia las decisiones hasta ahí
    picks = rng.choice(len(days) - 30, 20, replace=False) + 25
    base = {(d, k): p for d, k, p, _, _ in tr}
    ok = True
    for i in picks:
        d0 = days[i]
        k0 = int(rng.integers(12))
        R3 = {}
        for s in SYMS:
            x = R[s].copy()
            x.loc[x.index > d0] *= -3.0
            x.loc[d0, [k for k in range(k0, 12)]] *= -3.0
            R3[s] = x
        sub = days[days <= d0]
        t3 = decide(R3, sub)
        b3 = {(d, k): p for d, k, p, _, _ in t3 if d < d0 or (d == d0 and k <= k0)}
        b0 = {key: p for key, p in base.items() if key[0] < d0 or (key[0] == d0 and key[1] <= k0)}
        # la franja k0 de d0 decide con datos anteriores, pero su rendimiento (alterado) decide si hay dato: comparar elección
        if {kk: v for kk, v in b3.items() if kk != (d0, k0)} != {kk: v for kk, v in b0.items() if kk != (d0, k0)}:
            ok = False
    res["antifuturo"] = {"momentos": 20, "sin_cambios": ok}

    # informativas (sin N, no deciden)
    res["informativo"] = {
        "umbral_1x_coste": summary(decide(R, days, thr_mult=2.0), days),
        "ventana_10": summary(decide(R, days, win=10), days),
        "ventana_40": summary(decide(R, days, win=40), days),
        "top3": summary(decide(R, days, top=3), days),
    }
    # MAE/MFE por operación (cierres de 5 min dentro de la franja)
    mae, mfe = [], []
    for d, k, p, r, c in tr:
        C, O = G[p[0]]
        row = C.loc[d].ffill()
        s, e = START[k], END[k]
        p0 = O.loc[d] if s == 570 else row[s - 5]
        path = row[[m for m in range(s, e, 5)]] / p0 - 1
        mae.append(float(path.min()))
        mfe.append(float(path.max()))
    if tr:
        res["informativo"]["mae_mediana_pb"] = float(np.median(mae) * 1e4)
        res["informativo"]["mfe_mediana_pb"] = float(np.median(mfe) * 1e4)

    m = main_s
    res["fase_A"] = {
        "t_ge_2": bool(m["t_nw5"] >= 2), "ops_ge_200": bool(m["operaciones"] >= 200),
        "anios_pos_ge_3": bool(m["anios_positivos"] >= 3),
        "concentracion_ok": bool(m["max_op_sobre_ganancia"] is not None and m["max_op_sobre_ganancia"] <= 0.25),
        "mejor_que_hora_equivocada": bool(m["media_por_op_pb"] is not None and (res["hora_equivocada"]["media_por_op_pb"] is None or m["media_por_op_pb"] > res["hora_equivocada"]["media_por_op_pb"])),
        "controles_ok": bool(res["canario"] == "rechazado" and not res["control_negativo"]["para"]
                             and res["control_positivo"]["pasa"] and res["antifuturo"]["sin_cambios"]),
    }
    res["fase_A"]["pasa"] = bool(all(res["fase_A"].values()))
    out = os.path.join(outdir, "periodicidad_ajuste.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, ensure_ascii=False, default=str)
    print(json.dumps({k: res[k] for k in ("principal", "hora_equivocada", "control_negativo", "control_positivo",
                                          "antifuturo", "fase_A")}, indent=1, default=str))


if __name__ == "__main__":
    main()
