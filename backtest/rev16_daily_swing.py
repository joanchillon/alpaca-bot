"""
Revisión 16 dic (A 5.4): daily dips y swing con el S&P 500 tal como era cada día (point-in-time).

- Reglas vivas: lab4.DIPS y lab4.SWING (engine.daily_portfolio), coste 5 bp por lado, entrada y salida al cierre.
- Universos: los 100 miembros más negociados en cada fecha (el que se parece al bot) y todos los miembros.
- BACKTEST = 2016-2022, OOS = 2023 en adelante. Para cada uno: operaciones, t, t por régimen (SPY sobre o bajo
  su media de 200 días), vecinos ±20% de cada parámetro, SPY y SPY escalado a la misma volatilidad.
- Guarda las series diarias (resultados, no precios) en results/rev16/series_daily_swing_<run>.csv para la
  recalibración de A 2.5. Manifiesto en .json. Nunca sobrescribe.
Datos: Alpaca diario con la clave de solo datos (A 3.1).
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
from lab4 import DIPS, SWING, sp500_members, top_by_dollar_volume  # noqa: E402
from rev16_momo import sha  # noqa: E402

IS_START, IS_END, OOS_START = "2016-01-01", "2022-12-31", "2023-01-01"
NEIGHBOURS = {"Daily dips": {"rsi_buy": [4, 6], "slots": [8, 12]},
              "Swing": {"entry_days": [44, 66], "exit_days": [16, 24], "slots": [8, 12]}}


def tstat(r):
    r = r.dropna()
    return float(r.mean() / r.std() * math.sqrt(len(r))) if len(r) > 2 and r.std() > 0 else float("nan")


def st(r):
    r = r.dropna()
    eq = (1 + r).cumprod()
    return {"CAGR": float(eq.iloc[-1] ** (252 / len(r)) - 1), "vol": float(r.std() * math.sqrt(252)),
            "Sharpe": float(r.mean() / r.std() * math.sqrt(252)), "t": tstat(r),
            "max_DD": float((eq / eq.cummax() - 1).min())}


def n_trades(t, a, b):
    if t is None or not len(t) or "exit_date" not in t:
        return 0
    d = pd.to_datetime(t["exit_date"])
    return int(((d >= a) & (d <= b)).sum())


def main():
    from data import Data
    D = Data()
    base = D.daily(sorted(set(U.LARGE) | {"SPY"}))
    spy = base["SPY"][base["SPY"].index >= "2015-01-01"]
    days = spy.index
    member = sp500_members(days)
    daily = D.daily(sorted(set(member.columns) | set(U.LARGE)))
    have = [s for s in member.columns if s in daily and len(daily[s]) > 20]
    cov = float(member[have].sum().sum() / max(member.sum().sum(), 1))
    top100 = top_by_dollar_volume(daily, member[have], 100)
    uni = {s: daily[s] for s in have}
    spy_r = spy["c"].pct_change()
    bull = (spy["c"] > spy["c"].rolling(200).mean()).shift(1)

    rows, res, series = [], {}, {}
    hdr = ("| estrategia | universo | periodo | operaciones | CAGR | Sharpe | t | peor caída | t SPY>200d | t SPY<200d | "
           "SPY escalado: CAGR / Sharpe | vecinos ±20%: t mín – máx |")
    for name, p in (("Daily dips", DIPS), ("Swing", SWING)):
        for ulabel, mem in (("100 más negociados del S&P en cada fecha", top100), ("todo el S&P en cada fecha", member[have])):
            r, t = E.daily_portfolio(uni, spy, {**p, "member": mem})
            series[f"{name} | {ulabel}"] = r
            neigh = {}
            for k, vals in NEIGHBOURS[name].items():
                for v in vals:
                    rn, _ = E.daily_portfolio(uni, spy, {**p, k: v, "member": mem})
                    neigh[f"{k}={v}"] = rn
            for plabel, a, b in (("BACKTEST", IS_START, IS_END), ("OOS", OOS_START, "2100-01-01")):
                rr = r.loc[a:b]
                s = st(rr)
                ss = st(spy_r.loc[a:b])
                k = s["vol"] / ss["vol"]
                sc = st(k * spy_r.loc[a:b])
                treg = {g: tstat(rr[(bull.reindex(rr.index) == v)]) for g, v in (("SPY>200d", True), ("SPY<200d", False))}
                tn = [tstat(x.loc[a:b]) for x in neigh.values()]
                nt = n_trades(t, a, b)
                rows.append(f"| {name} | {ulabel} | {plabel} | {nt} | {s['CAGR'] * 100:.1f}% | {s['Sharpe']:.2f} | "
                            f"{s['t']:.2f} | {s['max_DD'] * 100:.1f}% | {treg['SPY>200d']:.2f} | {treg['SPY<200d']:.2f} | "
                            f"{sc['CAGR'] * 100:.1f}% / {sc['Sharpe']:.2f} | {min(tn):.2f} – {max(tn):.2f} |")
                res.setdefault(f"{name} | {ulabel}", {})[plabel] = {**s, "operaciones": nt, "t_regimen": treg,
                                                                    "t_vecinos": dict(zip(neigh, tn)), "spy_escalado": sc}

    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    paths = [os.path.join(outdir, f"{x}_{run}.{e}") for x, e in
             (("daily_swing", "md"), ("daily_swing", "json"), ("series_daily_swing", "csv"))]
    if any(os.path.exists(p) for p in paths):
        sys.exit("ya existe: no se sobrescribe")
    lines = ["# Revisión 16 dic: daily dips y swing, S&P 500 point-in-time (BACKTEST y OOS)", "",
             f"Código {sha()}, ejecución {run}. Diario de Alpaca (clave de solo datos). Cobertura de días-miembro con "
             f"precios: {cov:.1%} (faltan sobre todo tickers antiguos: el resultado aún sale algo favorecido).",
             "Entrada y salida al cierre con 5 bp por lado. El bot decide a las 15:25; el lab 11 midió que eso cuesta "
             "~0,7–0,9 pp al año. t sin restar la renta del efectivo.",
             f"Vecinos: {json.dumps(NEIGHBOURS, ensure_ascii=False)}. Variantes de swing ya probadas: 8 en el lab 7 "
             "y la rejilla del walk-forward del lab 4.", "", hdr, "|---" * 12 + "|", *rows, ""]
    open(paths[0], "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"tipo": "BACKTEST/OOS", "codigo_sha": sha(), "ejecucion": run, "script": "backtest/rev16_daily_swing.py",
               "datos": {"fuente": "Alpaca diario", "miembros_sp500": "backtest/ref/sp500_history.csv",
                         "tickers_miembro": int(member.shape[1]), "con_precios": len(have), "cobertura": cov,
                         "desde": str(days[0].date()), "hasta": str(days[-1].date())},
               "parametros": {"Daily dips": DIPS, "Swing": SWING}, "vecinos": NEIGHBOURS, "resultados": res},
              open(paths[1], "w"), indent=2, default=str)
    pd.DataFrame(series).loc[IS_START:].to_csv(paths[2], float_format="%.6g")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
