"""
Revisión 16 dic (A 5.4): momentum QQQ/PSQ del bot con costes realistas y el lado corto en PSQ de verdad.

- Reglas: engine.noise_momentum (las del server/momentum.py): banda 1.0, revisión cada 30 min, objetivo 2% de
  volatilidad diaria, máximo 1x.
- Costes: 0,5 (el del summary publicado), 1, 2 y 3 bp por lado.
- Lado corto: el backtest publicado lo modela como corto de QQQ. Aquí también se reprecia cada operación corta
  comprando PSQ en las mismas barras de 5 min (lo que hace el bot).
- BACKTEST = 2019-2022, OOS = 2023 en adelante. Escribe results/rev16/momo_<run>.md y .json (manifiesto);
  nunca sobrescribe.
Datos: barras de Alpaca con la clave de solo datos (A 3.1), nunca las de trading.
"""
import json
import math
import os
import subprocess
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import engine as E  # noqa: E402

IS_END, OOS_START = "2022-12-31", "2023-01-01"
COSTS_BP = [0.5, 1.0, 2.0, 3.0]
BASE = {"kind": "noise", "symbol": "QQQ", "band": 1.0, "every": 30, "vol": 0.02, "max_size": 1.0, "lookback": 14}


def sha():
    s = os.environ.get("GITHUB_SHA")
    if s:
        return s
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=HERE, text=True).strip()
    except Exception:
        return "desconocido"


def stats(r, trades):
    r = r.dropna()
    if len(r) < 20:
        return None
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    sd = r.std()
    return {"desde": str(r.index[0].date()), "hasta": str(r.index[-1].date()),
            "CAGR": float(eq.iloc[-1] ** (1 / yrs) - 1), "Sharpe": float(r.mean() / sd * math.sqrt(252)) if sd else None,
            "t": float(r.mean() / sd * math.sqrt(len(r))) if sd else None,
            "max_DD": float((eq / eq.cummax() - 1).min()), "operaciones": int(len(trades)),
            "cambios_de_posicion": int(2 * len(trades))}


def psq_short_returns(trades, psq5, slip):
    """Rendimiento de cada operación corta si se compra PSQ en la barra de entrada y se vende en la de salida."""
    days, m = E._day_matrix(psq5)
    c = m["c"]
    pos = {d: i for i, d in enumerate(days)}
    out = []
    for _, t in trades.iterrows():
        i = pos.get(pd.Timestamp(t["date"]))
        if t["side"] != "short" or i is None:
            out.append(np.nan)
            continue
        a, b = c[i, int(t["entry_bar"])], c[i, int(t["exit_bar"])]
        out.append(b * (1 - slip) / (a * (1 + slip)) - 1 if a > 0 and b > 0 else np.nan)
    return np.array(out)


def daily_from_trades(trades, ret_col, size_by_day, days):
    pnl = trades.assign(p=trades[ret_col] * trades["date"].map(size_by_day)).groupby("date")["p"].sum()
    return pnl.reindex(days).fillna(0.0)


def main():
    from data import Data
    D = Data()
    i5 = D.intraday(["QQQ", "PSQ"])
    daily = D.daily(["QQQ", "PSQ"])
    q5, qd = i5["QQQ"], daily["QQQ"]
    days = pd.DatetimeIndex(sorted(set(q5.index.normalize())))
    dvol = qd["c"].pct_change().rolling(14).std().shift().reindex(days)
    size = np.minimum(BASE["vol"] / dvol, BASE["max_size"])

    rows, out, series = [], {}, {}
    psq_gaps = None
    for short in (False, True):
        for bp in COSTS_BP:
            p = dict(BASE, short=short, slip=bp / 1e4)
            r, t = E.noise_momentum(q5, qd, p)
            name = f"{'long/short' if short else 'solo largo'}, corto como QQQ, {bp:g} bp"
            variants = [(name, r, t)]
            if short and len(t):
                t = t.copy()
                t["ret_psq"] = np.where(t["side"] == "short", psq_short_returns(t, i5["PSQ"], bp / 1e4), t["ret"])
                psq_gaps = int(np.isnan(t["ret_psq"]).sum())
                t["ret_psq"] = t["ret_psq"].fillna(t["ret"])
                r2 = daily_from_trades(t, "ret_psq", size, r.index)
                variants.append((f"long/short, corto con PSQ, {bp:g} bp", r2, t))
            for nm, rr, tt in variants:
                series[nm] = rr
                for lab, sl in (("BACKTEST 2019-2022", slice(None, IS_END)), ("OOS 2023+", slice(OOS_START, None))):
                    tsel = tt[(pd.to_datetime(tt["date"]) >= (sl.start or "1900")) &
                              (pd.to_datetime(tt["date"]) <= (sl.stop or "2100"))] if len(tt) else tt
                    s = stats(rr.loc[sl], tsel)
                    out.setdefault(nm, {})[lab] = s
                    if s:
                        rows.append(f"| {nm} | {lab} | {s['CAGR'] * 100:.1f}% | {s['Sharpe']:.2f} | {s['t']:.2f} | "
                                    f"{s['max_DD'] * 100:.1f}% | {s['operaciones']} |")

    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    md, js = os.path.join(outdir, f"momo_{run}.md"), os.path.join(outdir, f"momo_{run}.json")
    csv = os.path.join(outdir, f"series_momo_{run}.csv")
    if os.path.exists(md) or os.path.exists(js) or os.path.exists(csv):
        sys.exit("ya existe: no se sobrescribe")
    lines = ["# Revisión 16 dic: momentum QQQ/PSQ con costes realistas (BACKTEST y OOS)", "",
             f"Código {sha()}, ejecución {run}. Barras de 5 min de Alpaca (clave de solo datos).",
             "El summary publicado usaba 0,5 bp por lado. Sharpe y t sin restar la renta del efectivo (intradía, "
             "sin posición por la noche).", "",
             "| variante | periodo | CAGR | Sharpe | t | peor caída | operaciones |", "|---|---|---|---|---|---|---|",
             *rows, "",
             f"Operaciones cortas sin barra de PSQ (se dejan con el precio de QQQ): {psq_gaps}.", ""]
    open(md, "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"tipo": "BACKTEST/OOS", "codigo_sha": sha(), "ejecucion": run, "script": "backtest/rev16_momo.py",
               "datos": {s: {"desde": str(i5[s].index[0]), "hasta": str(i5[s].index[-1]), "barras": len(i5[s])}
                         for s in i5},
               "parametros": BASE, "costes_bp_por_lado": COSTS_BP, "periodos": {"BACKTEST": ["2019-01-01", IS_END],
               "OOS": [OOS_START, "último dato"]}, "variantes_en_esta_ejecucion": len(out),
               "resultados": out}, open(js, "w"), indent=2, default=str)
    pd.DataFrame(series).to_csv(csv, float_format="%.6g")     # rendimientos diarios (no precios), para A 2.5
    print("\n".join(lines))


if __name__ == "__main__":
    main()
