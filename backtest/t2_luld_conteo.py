"""A-LULD fase 1 (SOLO RECUENTO, ninguna rentabilidad). Encargo del Jefe de pruebas, 9 dic 2026. EXPLORACION (no suma a N).
Regla fijada antes de correr:
- Pausa deducida = en una sesion regular, dos barras consecutivas de 5 min de un valor separadas por >= 10 min (falta >= 1 barra), con el hueco
  empezando entre las 09:45 y las 15:30 (hora de Nueva York), PRECEDIDO por una caida de la ultima barra antes del hueco c/o - 1 <= -5 %
  (banda del nivel 1; todo el S&P 500 es nivel 1). Se cuentan aparte los huecos SIN caida previa (artefactos de iliquidez) como control.
- Universo: miembros del S&P 500 en cada fecha (ref/sp500_history.csv), 2016-01-04..2018-10-31. Datos cortados en 2018-10-31.
- Salida: n por ano, por mes, dias con mas pausas, 30 simbolos con mas pausas, cobertura. Nada de retornos posteriores a la pausa."""
import json
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import data as DM  # noqa: E402
from lab4 import sp500_members  # noqa: E402
from rev16_momo import sha  # noqa: E402

INI, FIN = pd.Timestamp("2016-01-04"), pd.Timestamp("2018-10-31")
BAND, GAP_MIN = 0.05, pd.Timedelta(minutes=10)


def pausas(df):
    """df: barras de 5 min de un valor (indice hora NY, o,h,l,c,v). Devuelve (con_caida, sin_caida) como listas de (inicio_hueco, caida)."""
    if len(df) < 2:
        return [], []
    ix = df.index
    gap = (ix[1:] - ix[:-1]) >= GAP_MIN
    same_day = ix[1:].normalize() == ix[:-1].normalize()
    t0 = ix[:-1].hour * 60 + ix[:-1].minute
    ok = gap & same_day & (t0 >= 585) & (t0 <= 930)     # el hueco empieza entre las 09:45 y las 15:30 (barra que abre a esa hora)
    con, sin = [], []
    for i in np.flatnonzero(ok):
        o, c = df["o"].iloc[i], df["c"].iloc[i]
        caida = c / o - 1 if o > 0 else 0.0
        (con if caida <= -BAND else sin).append((ix[i] + pd.Timedelta(minutes=5), caida))
    return con, sin


def main():
    days = pd.bdate_range(INI, FIN)
    member = sp500_members(days)
    syms = sorted(member.columns[member.any()])
    D = DM.Data()
    D.end = datetime(2018, 10, 31, 23, 59, tzinfo=timezone.utc)      # tramo de exploracion: nada posterior
    print(f"universo {len(syms)} simbolos", flush=True)
    bars = D.intraday(syms, start=datetime(2016, 1, 4, tzinfo=timezone.utc))
    con_all, sin_all, cov = [], [], {}
    for s in syms:
        df = bars.get(s)
        if df is None or not len(df):
            cov[s] = 0
            continue
        df = df[(df.index >= INI) & (df.index <= FIN + pd.Timedelta(days=1))]
        assert df.index.max() <= FIN + pd.Timedelta(days=1)
        cov[s] = int(len(df))
        # solo fechas en que el valor era miembro
        con, sin = pausas(df)
        for lst, dst in ((con, con_all), (sin, sin_all)):
            for t, c in lst:
                d = t.normalize()
                if d in member.index and s in member.columns and bool(member.at[d, s]):
                    dst.append((s, t, c))
    ccon = pd.DataFrame(con_all, columns=["sym", "t", "caida"])
    csin = pd.DataFrame(sin_all, columns=["sym", "t", "caida"])
    out = {"tipo": "EXPLORACION A-LULD fase 1 (solo recuento)", "codigo_sha": sha(), "rango_datos": [str(INI.date()), str(FIN.date())],
           "regla": "hueco>=10min entre 09:45 y 15:30 precedido de c/o-1<=-5% en la ultima barra", "simbolos_pedidos": len(syms),
           "simbolos_con_datos": int(sum(1 for v in cov.values() if v > 0)), "simbolos_sin_datos": sorted(s for s, v in cov.items() if v == 0)[:200],
           "barras_total": int(sum(cov.values()))}
    for nom, c in (("con_caida", ccon), ("sin_caida", csin)):
        out[nom] = {"n": int(len(c)), "por_anio": {int(k): int(v) for k, v in c.groupby(c.t.dt.year).size().items()} if len(c) else {},
                    "dias_con_mas_pausas": {str(k.date()): int(v) for k, v in c.groupby(c.t.dt.normalize()).size().sort_values(ascending=False).head(15).items()} if len(c) else {},
                    "simbolos_mas_pausas": {k: int(v) for k, v in c.groupby("sym").size().sort_values(ascending=False).head(30).items()} if len(c) else {}}
    out["con_caida"]["dias_distintos"] = int(ccon.t.dt.normalize().nunique()) if len(ccon) else 0
    out["con_caida"]["simbolos_distintos"] = int(ccon.sym.nunique()) if len(ccon) else 0
    outdir = os.path.join(os.path.dirname(HERE), "results", "t2_luld")
    os.makedirs(outdir, exist_ok=True)
    ccon.to_csv(os.path.join(outdir, "pausas_con_caida.csv"), index=False)
    json.dump(out, open(os.path.join(outdir, "conteo.json"), "w"), indent=1)
    print(json.dumps({k: v for k, v in out.items() if k not in ("simbolos_sin_datos",)}, indent=1))


if __name__ == "__main__":
    main()
