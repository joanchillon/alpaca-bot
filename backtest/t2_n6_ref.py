"""A-N6 (carril): referencia y sd del caso en SU horizonte (apertura de la barra 09:35 -> apertura de la barra 15:45 ET), 2016-01-04..2026-11-30,
media de los 10 ETF, SIN la senal (todos los dias). Condicion (e) del Validador, 9 dic. Solo agregados: ninguna barra sale del run."""
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import data as DM  # noqa: E402

INI, FIN = pd.Timestamp("2016-01-04"), pd.Timestamp("2026-11-30")
ETFS = ["SPY", "XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]


def main():
    D = DM.Data()
    D.end = datetime(2026, 11, 30, 23, 59, tzinfo=timezone.utc)
    bars = D.intraday(ETFS, start=datetime(2016, 1, 4, tzinfo=timezone.utc))
    cols = {}
    for s in ETFS:
        o = bars[s]["o"]
        o = o[(o.index >= INI) & (o.index < FIN + pd.Timedelta(days=1))]
        m = o.index.hour * 60 + o.index.minute
        a, b = o[m == 575], o[m == 945]
        a.index, b.index = a.index.normalize(), b.index.normalize()
        cols[s] = (b / a - 1).dropna() * 1e4
    df = pd.DataFrame(cols)
    full = df.dropna()
    media = full.mean(axis=1)
    out = {"tipo": "A-N6 referencia y sd (sin senal)", "rango": [str(full.index.min().date()), str(full.index.max().date())],
           "dias_con_los_10": int(len(full)), "dias_con_alguno": int(len(df)), "dias_por_etf": {s: int(df[s].count()) for s in ETFS},
           "ref_pb_por_etf": {s: float(full[s].mean()) for s in ETFS}, "ref_pb_media10": float(media.mean()),
           "sd_pb_media10": float(media.std()), "sd_pb_por_etf": {s: float(full[s].std()) for s in ETFS},
           "script_sha256": hashlib.sha256(open(__file__, "rb").read()).hexdigest(), "head": os.environ.get("GITHUB_SHA")}
    outdir = os.path.join(os.path.dirname(HERE), "results", "t2_n6")
    os.makedirs(outdir, exist_ok=True)
    json.dump(out, open(os.path.join(outdir, "n6_ref.json"), "w"), indent=1)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
