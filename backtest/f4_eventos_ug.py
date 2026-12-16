"""
F4 eventos: medidas (u) y (g) por ano y clase, Alpaca tester. EXPLORACION, no resultado. SIN ninguna rentabilidad posterior.
Entrada: backtest/ref/f4_eventos.csv (o --eventos): columnas simbolo, fecha (AAAA-MM-DD), aceptacion_utc, clase. Solo identificadores
publicos de la SEC, sin precios. aceptacion_utc = fecha-hora ISO (2017-03-02T21:30:00Z) o solo hora (HH:MM[:SS]; entonces se combina con 'fecha' como UTC).
(u) % de eventos cuyo simbolo esta en el universo del dia de presentacion (precio sin ajustar >= 5 $ y volumen en dolares medio 20 d >= 5 M$,
    con datos HASTA EL DIA HABIL ANTERIOR; mismo universo y filtro de ETF/bolsa que f4_barrido.py: se importa de ahi).
(g) de los eventos en el universo y presentados DESPUES de las 16:00 ET en un dia habil, % que abre el dia habil siguiente a -2 % o peor
    frente al cierre del dia de la presentacion. SOLO la apertura de ese dia (barra diaria sin ajustar: columnas o/c); nada posterior.
Dia de presentacion = fecha ET de la aceptacion. Si no es dia habil, el evento cuenta en (u) (universo del ultimo dia habil anterior) pero no en (g).
Sin ajustar: un split entre el cierre y la apertura distorsionaria el hueco; se cuentan los huecos <= -40 % (n_hueco_extremo) y no se tocan.
Las barras empiezan en 2016-01-04: los eventos de los primeros 20 dias habiles quedan fuera del universo (sin_20_dias_previos).
Exploracion: assert de fecha maxima 2018-10-31 (tramo de f4_barrido.py); el script no carga ni mira nada posterior.
Salida: results/f4/f4_eventos_ug_<GITHUB_RUN_ID>.json con SOLO agregados (n, k, %, Wilson 95 %). Uso: python f4_eventos_ug.py [--sintetico]
"""
import argparse
import hashlib
import json
import math
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import f4_barrido as F  # noqa: E402

UMBRAL_GAP = -0.02
HUECO_EXTREMO = -0.40
Z95 = 1.959964
TZ = "America/New_York"


def wilson(k, n, z=Z95):
    if n == 0:
        return None, None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def celda(k, n):
    lo, hi = wilson(k, n)
    return {"n": int(n), "k": int(k), "pct": (k / n * 100 if n else None),
            "wilson95_pct": [None if lo is None else lo * 100, None if hi is None else hi * 100]}


def aceptacion_et(fecha, acept):
    """Fecha-hora de aceptacion en hora de Nueva York (con tz)."""
    a = str(acept).strip()
    if "T" in a or (" " in a and "-" in a):
        ts = pd.Timestamp(a)
        ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
    else:
        ts = pd.Timestamp(f"{fecha} {a}").tz_localize("UTC")
    return ts.tz_convert(TZ)


def leer_eventos(ruta):
    ev = pd.read_csv(ruta, dtype=str).fillna("")
    falta = {"simbolo", "fecha", "aceptacion_utc", "clase"} - set(ev.columns)
    assert not falta, f"faltan columnas {falta}"
    return ev[["simbolo", "fecha", "aceptacion_utc", "clase"]]


def sinteticos(raw, fechas, rng, n=600):
    syms = sorted(raw)
    out = []
    for _ in range(n):
        d = fechas[int(rng.integers(30, len(fechas) - 3))]
        hora = "21:30:00" if rng.random() < 0.5 else "13:00:00"
        s = syms[int(rng.integers(0, len(syms)))] if rng.random() < 0.9 else "NOEXISTE"
        out.append((s, str(d.date()), f"{d.date()}T{hora}Z", "A" if rng.random() < 0.5 else "B"))
    return pd.DataFrame(out, columns=["simbolo", "fecha", "aceptacion_utc", "clase"])


def medir(ev, raw, fechas, U, keep):
    """Devuelve (filas por evento en memoria, contadores). Las filas no se escriben."""
    cols = set(keep)
    filas, cont = [], {"sin_barras": 0, "fuera_universo": 0, "no_habil_o_sin_dia_previo": 0, "sin_dia_siguiente": 0,
                       "fecha_distinta_de_ET": 0, "n_hueco_extremo": 0,
                       "sin_20_dias_previos": 0}
    pos_fechas = {d: i for i, d in enumerate(fechas)}
    for sim, fec, ac, cl in ev.itertuples(index=False):
        sim = F.ALIAS_SP500.get(sim, sim)
        fd = pd.Timestamp(fec)
        assert F.TRAMO_INI <= fd <= F.TRAMO_FIN, f"evento fuera del tramo de exploracion: {fec}"
        et = aceptacion_et(fec, ac)
        dia = pd.Timestamp(et.date())
        assert dia <= F.TRAMO_FIN, "aceptacion posterior al tramo"
        cont["fecha_distinta_de_ET"] += int(dia != fd)
        despues = (et.hour, et.minute) >= (16, 0)
        i_prev = int(np.searchsorted(fechas.values, dia.to_datetime64(), side="left")) - 1   # ultimo dia habil < dia
        habil = dia in pos_fechas
        cont["sin_20_dias_previos"] += int(i_prev < 19)                 # arranque del tramo: dv20 sin historia -> fuera del universo
        en_uni = False
        if i_prev >= 0 and sim in cols:
            en_uni = bool(U[sim].iloc[i_prev])
        elif sim not in raw:
            cont["sin_barras"] += 1
        if i_prev < 0:
            cont["no_habil_o_sin_dia_previo"] += 1
        if sim in cols and not en_uni:
            cont["fuera_universo"] += 1
        gap = None
        if en_uni and despues and habil:
            i = pos_fechas[dia]
            if i + 1 >= len(fechas):
                cont["sin_dia_siguiente"] += 1
            else:
                d = raw[sim]
                c0 = d["c"].get(fechas[i], np.nan)
                o1 = d["o"].get(fechas[i + 1], np.nan)
                if np.isfinite(c0) and np.isfinite(o1) and c0 > 0:
                    gap = float(o1 / c0 - 1)
                    cont["n_hueco_extremo"] += int(gap <= HUECO_EXTREMO)
        elif en_uni and despues and not habil:
            cont["no_habil_o_sin_dia_previo"] += 1
        filas.append({"anio": int(dia.year), "clase": cl, "u": en_uni, "g_elegible": gap is not None,
                      "g_hit": bool(gap is not None and gap <= UMBRAL_GAP)})
    return pd.DataFrame(filas), cont


def agregar(df):
    def bloque(d):
        el = d[d["g_elegible"]]
        return {"u": celda(int(d["u"].sum()), len(d)), "g": celda(int(el["g_hit"].sum()), len(el))}
    out = {"total": bloque(df), "por_anio": {}, "por_clase": {}, "por_anio_clase": {}}
    for a, d in df.groupby("anio"):
        out["por_anio"][str(a)] = bloque(d)
    for c, d in df.groupby("clase"):
        out["por_clase"][str(c)] = bloque(d)
    for (a, c), d in df.groupby(["anio", "clase"]):
        out["por_anio_clase"][f"{a}|{c}"] = bloque(d)
    return out


def correr(args, ev=None):
    rng = np.random.default_rng(F.SEMILLA)
    raw, _bajar, inactivos, info = F.sintetico(args, rng) if args.sintetico else F.cargar_real(args)
    fechas, keep, cr, vr, dv20, U = F.universo(raw)
    assert fechas.max() <= F.TRAMO_FIN, "fecha posterior al tramo"
    if ev is None:
        ev = sinteticos(raw, fechas, rng) if args.sintetico else leer_eventos(args.eventos)
    df, cont = medir(ev, raw, fechas, U, keep)
    return {"agregados": agregar(df), "contadores": cont, "n_eventos": int(len(df)), "fechas": fechas, "info": info}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--sintetico", action="store_true")
    ap.add_argument("--n-sint", type=int, default=150)
    ap.add_argument("--efecto", type=float, default=0.0)
    ap.add_argument("--eventos", default=os.path.join(HERE, "ref", "f4_eventos.csv"))
    args = ap.parse_args(argv)
    r = correr(args)
    run_id = "sintetico" if args.sintetico else os.environ.get("GITHUB_RUN_ID", "local")
    man = {"tipo": "DATOS INVENTADOS" if args.sintetico else "EXPLORACION F4 eventos (u,g); NO es resultado; sin rentabilidades posteriores",
           "run": run_id, "sha_codigo": F.sha_codigo(),
           "script_sha256": hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest(),
           "f4_barrido_sha256": hashlib.sha256(open(F.__file__, "rb").read()).hexdigest(),
           "rango_datos": [str(r["fechas"].min().date()), str(r["fechas"].max().date())],
           "tramo": [str(F.TRAMO_INI.date()), str(F.TRAMO_FIN.date())],
           "universo": {"precio_sin_ajustar_min": F.MIN_PRECIO, "dolares_medios_20d_min": F.MIN_DOLARES, "datos_hasta": "dia habil anterior"},
           "umbral_gap_apertura": UMBRAL_GAP, "n_eventos": r["n_eventos"],
           "cobertura": {k: r["info"].get(k) for k in ("activos_activos", "activos_inactivos", "inactivos_ok", "error_active", "error_inactive")},
           "eventos_archivo": None if args.sintetico else os.path.basename(args.eventos),
           "generado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    cuerpo = json.dumps({"manifiesto": man, "contadores": r["contadores"], "agregados": r["agregados"]}, indent=1, default=float)
    print(cuerpo)
    if not args.sintetico:
        out = os.path.join(ROOT, "results", "f4")
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, f"f4_eventos_ug_{run_id}.json"), "x", encoding="utf-8") as f:
            f.write(cuerpo)
    return r


if __name__ == "__main__":
    main()
