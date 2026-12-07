"""
Comprobación (a) del Validador para la idea de insiders: ¿las barras diarias de Alpaca incluyen empresas deslistadas?
Pide barras diarias (2015 en adelante) de tickers que dejaron de cotizar por quiebra o por compra, más un control,
y escribe results/rev16/delisted_<run>.md y .json con número de barras y primera y última fecha. No sobrescribe.
Si la última fecha cuadra con la de salida de bolsa, Alpaca conserva el histórico de la empresa deslistada.
Cuidado: un ticker reutilizado por otra empresa puede mezclar dos historias (se marca si hay huecos largos).
Datos: Alpaca con la clave de solo datos (A 3.1).
"""
import json
import os
import sys
from datetime import datetime, timezone

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from rev16_momo import sha  # noqa: E402

# ticker: (motivo, salida aproximada de bolsa; supuesto de memoria, se contrasta con la última barra)
CASES = {
    "BBBY": ("quiebra", "2023-05"), "SIVB": ("quiebra", "2023-03"), "FRC": ("quiebra", "2023-05"),
    "SBNY": ("quiebra", "2023-03"), "WE": ("quiebra", "2023-11"), "RAD": ("quiebra", "2023-10"),
    "JCP": ("quiebra", "2020-05"), "LK": ("deslistada (fraude)", "2020-06"),
    "TWTR": ("compra", "2022-10"), "ATVI": ("compra", "2023-10"), "XLNX": ("compra", "2022-02"),
    "CTXS": ("compra", "2022-09"), "CERN": ("compra", "2022-06"), "SPLK": ("compra", "2024-03"),
    "SGEN": ("compra", "2023-12"), "PXD": ("compra", "2024-05"), "HZNP": ("compra", "2023-10"),
    "AAPL": ("control (cotiza)", "-"),
}


def main():
    from data import Data
    D = Data()
    got = D.daily(sorted(CASES), start=datetime(2015, 1, 1, tzinfo=timezone.utc))
    rows, res = [], {}
    for s, (why, out) in CASES.items():
        df = got.get(s)
        if df is None or not len(df):
            res[s] = {"motivo": why, "salida_aprox": out, "barras": 0}
            rows.append(f"| {s} | {why} | {out} | 0 | | | |")
            continue
        idx = df.index
        gap = int(pd.Series(idx).diff().dt.days.max() or 0)
        res[s] = {"motivo": why, "salida_aprox": out, "barras": len(df), "primera": str(idx[0].date()),
                  "ultima": str(idx[-1].date()), "mayor_hueco_dias": gap}
        rows.append(f"| {s} | {why} | {out} | {len(df)} | {idx[0].date()} | {idx[-1].date()} | {gap} |")

    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    md, js = os.path.join(outdir, f"delisted_{run}.md"), os.path.join(outdir, f"delisted_{run}.json")
    if os.path.exists(md) or os.path.exists(js):
        sys.exit("ya existe: no se sobrescribe")
    lines = ["# ¿Alpaca conserva el histórico de empresas deslistadas? (comprobación (a), idea de insiders)", "",
             f"Código {sha()}, ejecución {run}. Barras diarias de Alpaca desde 2015, clave de solo datos.", "",
             "| ticker | motivo | salida aprox. | barras | primera | última | mayor hueco (días) |",
             "|---|---|---|---|---|---|---|", *rows, ""]
    open(md, "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"codigo_sha": sha(), "ejecucion": run, "script": "backtest/rev16_delisted_check.py", "resultados": res},
              open(js, "w"), indent=2)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
