"""
Revisión 16 dic (A 5.4): day trader "stocks in play" (server/daytrader.py) en barras de 1 minuto.

- Reglas vivas: top 10 por volumen relativo de los primeros 5 min con la primera barra al alza, stop de compra en el
  máximo, stop de pérdida a 0,1 ATR, todo vendido a las 15:45 (engine.orb_candidates + engine.orb_1min).
- Variantes declaradas (las del round 3 que se parecen al vivo): fill peor caso (mínimo de la barra) y mejor caso
  (cierre), orden a tiempo o 5 min tarde, deslizamiento 3 y 10 bp.
- BACKTEST = 2019-2022, OOS = 2023 en adelante. Universo U.ORB (empresas populares de hoy: sesgo de supervivencia).
- Escribe results/rev16/day_<run>.md, .json y series_day_<run>.csv (rendimientos, no precios). No sobrescribe.
Datos: Alpaca con la clave de solo datos (A 3.1).
"""
import json
import math
import os
import sys
from datetime import datetime, timezone

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import engine as E  # noqa: E402
import universes as U  # noqa: E402
from rev16_momo import sha  # noqa: E402

IS_END, OOS_START = "2022-12-31", "2023-01-01"
VARIANTS = {
    "vivo, peor caso, a tiempo, 3 bp": {"top_n": 10, "stop": 0.1, "delay": 0, "entry_bar": "low"},
    "vivo, peor caso, 5 min tarde, 3 bp": {"top_n": 10, "stop": 0.1, "delay": 5, "entry_bar": "low"},
    "vivo, peor caso, 5 min tarde, 10 bp": {"top_n": 10, "stop": 0.1, "delay": 5, "entry_bar": "low", "slip": 0.001},
    "vivo, mejor caso, a tiempo, 3 bp": {"top_n": 10, "stop": 0.1, "delay": 0, "entry_bar": "close"},
}


def st(r, trades, a, b):
    r = r.loc[a:b].dropna()
    if len(r) < 20 or r.std() == 0:
        return None
    eq = (1 + r).cumprod()
    n = 0
    if trades is not None and len(trades) and "date" in trades:
        d = pd.to_datetime(trades["date"])
        n = int(((d >= pd.Timestamp(a or "1900")) & (d <= pd.Timestamp(b or "2100"))).sum())
    return {"CAGR": float(eq.iloc[-1] ** (252 / len(r)) - 1), "Sharpe": float(r.mean() / r.std() * math.sqrt(252)),
            "t": float(r.mean() / r.std() * math.sqrt(len(r))), "max_DD": float((eq / eq.cummax() - 1).min()),
            "operaciones": n}


def main():
    from data import Data
    D = Data()
    daily = D.daily(sorted(set(U.ORB) | {"SPY"}))
    spy = daily["SPY"][daily["SPY"].index >= "2016-01-01"]
    intraday = D.intraday(U.ORB)
    prep = E.orb_prepare(intraday, daily)
    del intraday
    cand = E.orb_candidates(prep, {"top_n": 10})
    want = {}
    for _, row in cand.iterrows():
        want.setdefault(row["date"], []).append(row["symbol"])
    minutes = D.minute_days(want)

    rows, res, series = [], {}, {}
    for name, p in VARIANTS.items():
        r, t = E.orb_1min(cand, minutes, spy, p)
        series[name] = r
        for lab, a, b in (("BACKTEST 2019-2022", None, IS_END), ("OOS 2023+", OOS_START, None)):
            s = st(r, t, a, b)
            res.setdefault(name, {})[lab] = s
            if s:
                rows.append(f"| {name} | {lab} | {s['operaciones']} | {s['CAGR'] * 100:.1f}% | {s['Sharpe']:.2f} | "
                            f"{s['t']:.2f} | {s['max_DD'] * 100:.1f}% |")

    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    paths = [os.path.join(outdir, f"{x}_{run}.{e}") for x, e in (("day", "md"), ("day", "json"), ("series_day", "csv"))]
    if any(os.path.exists(p) for p in paths):
        sys.exit("ya existe: no se sobrescribe")
    lines = ["# Revisión 16 dic: day trader stocks in play, 1 minuto (BACKTEST y OOS)", "",
             f"Código {sha()}, ejecución {run}. Barras de Alpaca (clave de solo datos). Universo U.ORB: empresas "
             "populares de hoy, así que el pasado sale favorecido. Rendimiento sobre el dinero del sleeve.", "",
             "| variante | periodo | operaciones | CAGR | Sharpe | t | peor caída |", "|---|---|---|---|---|---|---|",
             *rows, ""]
    open(paths[0], "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"tipo": "BACKTEST/OOS", "codigo_sha": sha(), "ejecucion": run, "script": "backtest/rev16_day.py",
               "datos": {"universo": len(U.ORB), "dias_con_candidatos": len(want),
                         "desde": str(min(want)) if want else None, "hasta": str(max(want)) if want else None},
               "variantes": VARIANTS, "resultados": res}, open(paths[1], "w"), indent=2, default=str)
    pd.DataFrame(series).to_csv(paths[2], float_format="%.6g")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
