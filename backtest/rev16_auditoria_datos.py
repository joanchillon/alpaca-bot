"""Entregable A (planes/research_integral.md): auditoría de los datos de research de Alpaca. Solo lectura, sin claves.

python -I rev16_auditoria_datos.py <D:/Research/alpaca> <salida.json>
1. Inventario de data/raw y data/derived: tamaño, nº de archivos, fechas, si hay manifiesto/sha256 y qué scripts los leen.
2. Calidad de Yahoo diario (SPY, QQQ, IWM, DIA, ^VIX, ^IRX, BIL): huecos frente al calendario de SPY, duplicados,
   barras con H == L, barras "planas" (H = max(O,C) y L = min(O,C), típico de máximos/mínimos reconstruidos), por año.
3. IBS en SPY: cuántas señales de entrada/salida caen en días de cierre a las 13:00 (el servidor vivo no decide esos días).
"""
import hashlib
import json
import os
import re
import sys
from datetime import date, timedelta

import numpy as np
import pandas as pd


def load(p):
    j = json.load(open(p))["chart"]["result"][0]
    q = j["indicators"]["quote"][0]
    idx = pd.to_datetime(j["timestamp"], unit="s")
    df = pd.DataFrame({"o": q["open"], "h": q["high"], "l": q["low"], "c": q["close"]}, index=idx)
    return df


def early_closes(y0, y1):
    """Cierres a las 13:00 de NYSE (reglas habituales; aproximado, sin excepciones puntuales)."""
    out = set()
    for y in range(y0, y1 + 1):
        nov = [date(y, 11, d) for d in range(1, 31) if date(y, 11, d).weekday() == 3]
        out.add(nov[3] + timedelta(days=1))                       # viernes tras Acción de Gracias
        d = date(y, 12, 24)
        if d.weekday() < 5:
            out.add(d)                                            # 24 dic laborable
        d = date(y, 7, 3)
        if d.weekday() < 4:                                       # 3 jul lun-jue (si el 4 cae en viernes-sábado, otra regla)
            out.add(d)
    return out


def inventory(root):
    rows = []
    for top in ("raw", "derived"):
        base = os.path.join(root, "data", top)
        for name in sorted(os.listdir(base)):
            p = os.path.join(base, name)
            n, size, mx, mn, man = 0, 0, 0, 1e20, 0
            for dp, _, fs in os.walk(p) if os.path.isdir(p) else [(base, [], [name])]:
                for f in fs:
                    fp = os.path.join(dp, f)
                    st = os.stat(fp)
                    n += 1
                    size += st.st_size
                    mx, mn = max(mx, st.st_mtime), min(mn, st.st_mtime)
                    man += bool(re.search(r"manifest|sha256|DESCARGAS", f, re.I))
            rows.append({"dir": f"{top}/{name}", "archivos": n, "MB": round(size / 1e6, 1),
                         "mod_min": str(pd.Timestamp(mn, unit="s").date()) if n else None,
                         "mod_max": str(pd.Timestamp(mx, unit="s").date()) if n else None, "manifiestos": man})
    # qué scripts leen cada carpeta (por nombre en el código)
    code = {}
    for dp, _, fs in os.walk(os.path.join(root, "repo")):
        if ".git" in dp or "__pycache__" in dp:
            continue
        for f in fs:
            if f.endswith((".py", ".yml")):
                try:
                    code[os.path.relpath(os.path.join(dp, f), root)] = open(os.path.join(dp, f), encoding="utf-8", errors="ignore").read()
                except OSError:
                    pass
    for dp, _, fs in os.walk(os.path.join(root, "results")):
        for f in fs:
            if f.endswith(".py"):
                code[os.path.relpath(os.path.join(dp, f), root)] = open(os.path.join(dp, f), encoding="utf-8", errors="ignore").read()
    for r in rows:
        key = r["dir"].split("/", 1)[1].split(".")[0]
        r["leido_por"] = sorted(k for k, v in code.items() if key in v)[:8]
    return rows


def quality(ydir, syms):
    spy = load(os.path.join(ydir, "SPY.json"))
    cal = spy.index.normalize()
    out = {}
    for s in syms:
        p = os.path.join(ydir, s + ".json")
        if not os.path.exists(p):
            continue
        df = load(p)
        d = df.index.normalize()
        dfn = df.dropna()
        span = cal[(cal >= dfn.index.normalize().min()) & (cal <= dfn.index.normalize().max())]
        hhmm = pd.Series(df.index.strftime("%H:%M")).value_counts().head(3).to_dict()
        flat = (np.isclose(dfn.h, dfn[["o", "c"]].max(1)) & np.isclose(dfn.l, dfn[["o", "c"]].min(1)))
        hl = np.isclose(dfn.h, dfn.l)
        yr = pd.DataFrame({"flat": np.asarray(flat), "hl": np.asarray(hl)}, index=dfn.index.year).groupby(level=0).mean()
        out[s] = {"inicio": str(dfn.index.min().date()), "fin": str(dfn.index.max().date()), "filas": len(df),
                  "filas_con_NaN": int(df.isna().any(axis=1).sum()), "duplicados_fecha": int(d.duplicated().sum()),
                  "sesiones_SPY_sin_dato": int(len(span.difference(dfn.index.normalize()))),
                  "fechas_fuera_del_calendario_SPY": int(len(dfn.index.normalize().difference(cal))),
                  "hora_UTC_del_timestamp": hhmm,
                  "frac_H_igual_L": float(hl.mean()), "frac_barras_planas": float(flat.mean()),
                  "barras_planas_por_año_>20%": {int(k): round(float(v), 2) for k, v in yr["flat"].items() if v > 0.2}}
    return out


def ibs_early(ydir):
    df = load(os.path.join(ydir, "SPY.json")).dropna()
    df.index = df.index.normalize()
    ibs = ((df.c - df.l) / (df.h - df.l).replace(0, np.nan)).fillna(0.5)
    pos, st = 0, []
    for v in ibs:
        if pos == 0 and v < 0.2:
            pos = 1
            st.append("E")
        elif pos == 1 and v > 0.8:
            pos = 0
            st.append("X")
        else:
            st.append("")
    st = pd.Series(st, index=df.index)
    ec = early_closes(1993, 2026)
    m = np.array([t.date() in ec for t in st.index])
    days = int(m.sum())
    return {"dias_cierre_13h_en_datos": days, "entradas_en_esos_dias": int((st[m] == "E").sum()),
            "salidas_en_esos_dias": int((st[m] == "X").sum()), "entradas_total": int((st == "E").sum()),
            "salidas_total": int((st == "X").sum()),
            "nota": "el servidor vivo (server/ibs.py) no decide si el mercado está cerrado a las 15:45: esas señales no se ejecutan"}


def main():
    root, outp = sys.argv[1], sys.argv[2]
    ydir = os.path.join(root, "data", "raw", "yahoo", "2026-12-07")
    q = quality(ydir, ["SPY", "QQQ", "IWM", "DIA", "BIL", "^IRX"])

    vq = quality_vix(root, ydir)
    res = {"script_sha256": hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest(),
           "inventario": inventory(root), "calidad_yahoo": {**q, **vq}, "ibs_dias_cortos": ibs_early(ydir)}
    json.dump(res, open(outp, "w"), indent=1, default=str, ensure_ascii=False)
    print(json.dumps(res, indent=1, default=str, ensure_ascii=False))


def quality_vix(root, ydir):
    """^VIX está en la carpeta del 6 dic; se compara con el calendario de SPY del 7 dic."""
    import shutil
    import tempfile
    tmp = tempfile.mkdtemp()
    shutil.copy(os.path.join(ydir, "SPY.json"), tmp)
    shutil.copy(os.path.join(root, "data", "raw", "yahoo", "2026-12-06", "^VIX.json"), tmp)
    return quality(tmp, ["^VIX"])


if __name__ == "__main__":
    main()
