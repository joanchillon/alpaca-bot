"""
A-TA fase B (OOS 2016-01-04 a 2026-11-30, una sola mirada): R2 (RSI(2) < 10 con cierre > SMA200, sale con RSI(2) > 70).
Registro: research/registro/alpaca-2026-12-07-indicadores.md (sha256 463cd0ca...), aceptado por el Validador.
Fase A: solo R2 pasa (t NW 1,81). N = 1.

- Señal a las 15:45: los indicadores usan los cierres diarios hasta ayer y, como cierre de hoy, el cierre de la última
  barra de 5 min que termina a las 15:45 o antes. Fill al cierre del día. Contraste (no decide): señal al cierre.
- Cartera: los 14 fondos del lab 13, 1/14 cada uno; fuera = BIL. Coste 5 pb por cambio; aprobar también con 7,5 pb.
- Control IBS (en vivo: entra IBS < 0,2, sale > 0,8) a las 15:45 con máximo y mínimo del día hasta las 15:45.
- Puertas (umbrales-VAR §3): alfa frente a SPY + T-bills con la misma vol, t NW 20 lags >= 1,645 (N=1);
  mismo signo en >= 2 de 3 tramos y ninguno con t < -1,5; ninguna operación > 25% del P&L; alfa > 0 con 7,5 pb;
  prueba de adición: alfa de la regresión sobre SPY e IBS (excesos sobre T-bills) con t NW >= 1,645.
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
import data as DM  # noqa: E402
from rev16_momo import sha  # noqa: E402
from rev16_var_faseA import nw_t  # noqa: E402
from boot_risk import boot_sharpe_dd  # noqa: E402

FONDOS = ["SPY", "QQQ", "IWM", "DIA", "EFA", "EWJ", "EWG", "EWU", "XLK", "XLF", "XLE", "XLV", "TLT", "GLD"]
START, END = "2016-01-04", "2026-11-30"
T_MIN = 1.645
REGISTRO = "research/registro/alpaca-2026-12-07-indicadores.md (sha256 463cd0cae1e98dcd...)"


def state(entry, exit_):
    e, x = np.asarray(entry, bool), np.asarray(exit_, bool)
    pos, out = 0, np.zeros(len(e))
    for i in range(len(e)):
        if pos == 0 and e[i]:
            pos = 1
        elif pos == 1 and x[i]:
            pos = 0
        out[i] = pos
    return out


def rsi2_with(c, p):
    """RSI(2) de Wilder con los cierres hasta ayer y p como precio de hoy (vectorizado por la recursión)."""
    a = 0.5
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=a, adjust=False).mean().shift()
    dn = (-d.clip(upper=0)).ewm(alpha=a, adjust=False).mean().shift()
    g = p - c.shift()
    up_t = (1 - a) * up + a * g.clip(lower=0)
    dn_t = (1 - a) * dn + a * (-g).clip(lower=0)
    return 100 - 100 / (1 + up_t / dn_t.replace(0, np.nan))


def at1545(x5):
    """Por día: cierre, máximo y mínimo hasta la barra que termina a las 15:45 (empieza a las 15:40)."""
    m = x5.index.hour * 60 + x5.index.minute
    y = x5[m <= 940]
    g = y.groupby(y.index.normalize())
    return pd.DataFrame({"p": g["c"].last(), "h": g["h"].max(), "l": g["l"].min(), "ultima": g.apply(lambda z: z.index[-1].hour * 60 + z.index[-1].minute)})


def sleeve(pos, ret, rf, cost):
    held = pos.shift().fillna(0.0)
    return held * ret + (1 - held) * rf - pos.diff().abs().fillna(0.0) * cost


def alpha_vs(r, spy, rf, lags=20):
    ex, sx = r - rf, spy - rf
    k = ex.std() / sx.std()
    d = ex - k * sx
    return {"alfa_anual": float(d.mean() * 252), "t_nw": nw_t(d.values, lags), "k": float(k),
            "cagr": float((1 + r).prod() ** (252 / len(r)) - 1), "vol": float(r.std() * math.sqrt(252)),
            "max_dd": float(((1 + r).cumprod() / (1 + r).cumprod().cummax() - 1).min())}, d


def addition(r, spy, ibs, rf, lags=20):
    y = (r - rf).values
    X = np.column_stack([np.ones(len(y)), (spy - rf).values, (ibs - rf).values])
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    res = y - X[:, 1:] @ b[1:]
    return {"alfa_anual": float(b[0] * 252), "t_nw": nw_t(res, lags), "beta_spy": float(b[1]), "beta_ibs": float(b[2])}


def main():
    D = DM.Data()
    D.end = datetime(2026, 12, 1, tzinfo=timezone.utc)
    daily = D.daily(FONDOS + ["BIL"])
    five = D.intraday(FONDOS, start=datetime(2016, 1, 1, tzinfo=timezone.utc))
    days = daily["SPY"].index[(daily["SPY"].index >= START) & (daily["SPY"].index <= END)]
    rf = daily["BIL"]["c"].pct_change().reindex(days).fillna(0.0)
    spy = daily["SPY"]["c"].pct_change().reindex(days).fillna(0.0)
    cobertura, P = {}, {}
    for s in FONDOS:
        d = daily[s][daily[s].index <= END]
        a = at1545(five[s]) if s in five else pd.DataFrame(columns=["p", "h", "l", "ultima"])
        a = a.reindex(d.index)
        falt = int(a["p"].reindex(days).isna().sum())
        tarde = int((a["ultima"].reindex(days) < 935).sum())       # última barra antes de las 15:35
        cobertura[s] = {"diarias": [str(d.index[0].date()), str(d.index[-1].date())], "dias_OOS_sin_1545": falt,
                        "dias_ultima_barra_antes_1535": tarde}
        c = d["c"]
        p = a["p"].fillna(c)                                          # sin barras: se usa el cierre (contado arriba)
        sma200_1545 = (c.rolling(199).sum().shift() + p) / 200
        r2_1545 = rsi2_with(c, p)
        r2_close = rsi2_with(c, c)
        sma200 = c.rolling(200).mean()
        ibs_1545 = (p - a["l"].fillna(d["l"])) / (a["h"].fillna(d["h"]) - a["l"].fillna(d["l"])).replace(0, np.nan)
        ibs_close = (c - d["l"]) / (d["h"] - d["l"]).replace(0, np.nan)
        P[s] = {
            "R2": state((r2_1545 < 10) & (p > sma200_1545), r2_1545 > 70),
            "R2_cierre": state((r2_close < 10) & (c > sma200), r2_close > 70),
            "IBS": state(ibs_1545 < 0.2, ibs_1545 > 0.8),
            "IBS_cierre": state(ibs_close < 0.2, ibs_close > 0.8),
            "ret": c.pct_change(), "idx": d.index,
        }
    port, trades = {}, {}
    for rule in ("R2", "R2_cierre", "IBS", "IBS_cierre"):
        for cost, tag in ((0.0005, ""), (0.00075, "_x1.5")):
            tot = pd.Series(0.0, index=days)
            for s in FONDOS:
                pos = pd.Series(P[s][rule], index=P[s]["idx"]).reindex(days).fillna(0.0)
                ret = P[s]["ret"].reindex(days).fillna(0.0)
                tot += sleeve(pos, ret, rf, cost) / len(FONDOS)
            port[rule + tag] = tot
        # P&L por operación (R2, 5 pb): suma de (ret - rf)/14 mientras dura
        ops = []
        for s in FONDOS:
            pos = pd.Series(P[s][rule], index=P[s]["idx"]).reindex(days).fillna(0.0)
            held = pos.shift().fillna(0.0)
            ex = (P[s]["ret"].reindex(days).fillna(0.0) - rf) / len(FONDOS)
            tid = (pos.diff() > 0).cumsum()
            g = ex[held > 0].groupby(tid[held > 0].values).sum()
            ops += list(g.values)
        trades[rule] = np.array(ops)
    # sensibilidad (no decide): R2 con el efectivo al 0%
    tot0 = pd.Series(0.0, index=days)
    for s in FONDOS:
        pos = pd.Series(P[s]["R2"], index=P[s]["idx"]).reindex(days).fillna(0.0)
        tot0 += sleeve(pos, P[s]["ret"].reindex(days).fillna(0.0), rf * 0, 0.0005) / len(FONDOS)
    # días-fondo en que R2 e IBS (15:45) están dentro a la vez
    ambos = sum(int(((pd.Series(P[s]["R2"], index=P[s]["idx"]).reindex(days) > 0)
                     & (pd.Series(P[s]["IBS"], index=P[s]["idx"]).reindex(days) > 0)).sum()) for s in FONDOS)
    solo_r2 = sum(int((pd.Series(P[s]["R2"], index=P[s]["idx"]).reindex(days) > 0).sum()) for s in FONDOS)
    res = {}
    for k, r in port.items():
        res[k], _ = alpha_vs(r, spy, rf)
    a, d = alpha_vs(port["R2"], spy, rf)
    sens0 = alpha_vs(tot0, spy, rf * 0)[0]
    thirds = [nw_t(np.asarray(x), 20) for x in np.array_split(d, 3)]
    signs = [float(x.mean()) for x in np.array_split(d, 3)]
    tp = trades["R2"]
    conc = float(np.max(np.abs(tp)) / abs(tp.sum())) if len(tp) and tp.sum() != 0 else float("nan")
    add = addition(port["R2"], spy, port["IBS"], rf)
    gates = {
        "t_bonferroni": a["t_nw"] >= T_MIN,
        "operaciones_o_2_anos": len(tp) >= 100 or len(days) >= 504,
        "tramos": sum(1 for x in signs if np.sign(x) == np.sign(a["alfa_anual"])) >= 2 and min(thirds) >= -1.5,
        "concentracion_25": conc <= 0.25,
        "coste_x1.5": res["R2_x1.5"]["alfa_anual"] > 0,
        "adicion_spy_ibs": add["alfa_anual"] > 0 and add["t_nw"] >= T_MIN,
    }
    aprueba = all(gates.values()) and a["alfa_anual"] > 0
    boot = {k: boot_sharpe_dd(port[k].values, 20) for k in ("R2", "IBS")}
    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    md, js = os.path.join(outdir, f"ta_oos_{run}.md"), os.path.join(outdir, f"ta_oos_{run}.json")
    if os.path.exists(md) or os.path.exists(js):
        sys.exit("ya existe: no se sobrescribe")
    lines = ["# A-TA fase B (OOS 2016-01-04 a 2026-11-30): R2", "", f"Código {sha()}, ejecución {run}. Registro {REGISTRO}.",
             "Alfa frente a SPY + T-bills (BIL) con la misma vol. Decide la fila R2 (15:45, 5 pb).", "",
             "| versión | alfa/año | t NW | CAGR | vol | caída máx. |", "|---|---|---|---|---|---|"]
    for k, v in res.items():
        lines.append(f"| {k} | {v['alfa_anual'] * 100:.2f}% | {v['t_nw']:.2f} | {v['cagr'] * 100:.1f}% | {v['vol'] * 100:.1f}% | {v['max_dd'] * 100:.1f}% |")
    lines += ["", f"Tramos (t NW): {[round(x, 2) for x in thirds]}", f"Operaciones R2: {len(tp)}; mayor operación / P&L: {conc:.3f}",
              f"Adición (regresión sobre SPY e IBS 15:45): {json.dumps(add)}", f"Correlación diaria R2 / IBS: {port['R2'].corr(port['IBS']):.2f}",
              f"Días-fondo con R2 dentro: {solo_r2}; con R2 e IBS dentro a la vez: {ambos}",
              f"Sensibilidad efectivo 0% (no decide): alfa {sens0['alfa_anual'] * 100:.2f}%/año, t {sens0['t_nw']:.2f}",
              "Puerta que decide (Validador): adición sobre SPY + IBS; si R2 pasa frente a SPY pero no sobre IBS: 'lo mismo que IBS, no aporta'.",
              f"Bootstrap por bloques de 20 días (IC 90%, protocolo v1.4): {json.dumps(boot)}",
              f"Puertas: {json.dumps(gates)}", f"APRUEBA: {aprueba}"]
    open(md, "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"tipo": "A-TA fase B (OOS)", "codigo_sha": sha(), "ejecucion": run, "registro": REGISTRO,
               "periodo": [START, END], "cobertura": cobertura, "resultados": res, "tramos_t": thirds,
               "operaciones": len(tp), "concentracion": conc, "corr_R2_IBS": float(port["R2"].corr(port["IBS"])),
               "dias_fondo_R2": solo_r2, "dias_fondo_R2_e_IBS": ambos, "sensibilidad_efectivo_0": sens0, "adicion": add, "puertas": gates, "aprueba": aprueba, "bootstrap": boot},
              open(js, "w"), indent=2, default=str)
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
