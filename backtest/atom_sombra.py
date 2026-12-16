"""SOMBRA CARRIL (Alpaca) A-TOM: cambio de mes. Registro research/registro/carril-2026-12-16-alpaca-atom.md. Sin ordenes.

Un caso = un cambio de mes desde diciembre 2026. Ventana: del cierre del dia -2 al cierre del +3 (dia -1 = ultima sesion del mes).
Exceso por ETF = suma de los 4 rendimientos log de la ventana - 4 x media diaria del ETF en sesiones fuera de ventana desde
2026-12-04 hasta la entrada (max. 252). r = media de los 12 ETF - coste (10 pb ida y vuelta). Barras diarias ajustadas de Alpaca.
Sin cache. Salida solo agregada (medias entre ETF por mes), sin precios ni cifras por ETF. Posterior: tools/carril_normal.py."""
import json
import os
import random
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from data import ET, with_backoff   # primero: data.py pone la raiz del repo en sys.path
from alpaca_api import Alpaca

OUT = os.environ.get("BT_OUT", os.path.join(os.path.dirname(__file__), "..", "results", "atom_sombra"))
ETF = ["SPY", "DIA", "IWM", "XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]
PAISES = ["EWA", "EWC", "EWD", "EWG", "EWH", "EWI", "EWJ", "EWK", "EWL", "EWM", "EWN", "EWO", "EWP", "EWQ", "EWS", "EWU", "EWW"]
PRIMER_MES = pd.Period("2026-12", "M")
BASE_DESDE = pd.Timestamp("2026-12-04")
DESCARGA_DESDE = datetime(2026, 12, 1, tzinfo=timezone.utc)
COSTE_PB, ESTRES_PB, SEMILLA, SORTEOS = 10.0, 20.0, 20261216, 1000
PLACEBOS = [k for k in range(-12, 15) if abs(k) >= 4]


def comprobar_asof(datos, entrada):
    """Lo que decide una entrada no puede tener ninguna fecha posterior a ella."""
    if len(datos) and datos.index.max() > entrada:
        raise ValueError("fuga: dato posterior a la hora de decision")


def ultimas_sesiones(d):
    """Posiciones de la ultima sesion de cada mes YA terminado (hay alguna sesion posterior)."""
    mes = d.to_period("M")
    return [i for i in range(len(d) - 1) if mes[i] != mes[i + 1]]


def en_ventana(n, ultimos):
    m = np.zeros(n, bool)
    for p in ultimos:
        m[p:p + 4] = True
    return m


def exceso(lr, a, base):
    """Media entre ETF del exceso (pb) de la ventana de 4 rendimientos que empieza en a; None si no esta completa."""
    w = lr.iloc[a:a + 4]
    if a < 1 or len(w) < 4:
        return None
    x = (w.sum(min_count=4) - 4 * base).dropna()
    return float(x.mean()) * 1e4 if len(x) else None


def puntuar(px):
    """px: cierres ajustados (indice = fecha de sesion). Devuelve (casos, resumen)."""
    lr = np.log(px).diff()
    d = px.index
    ultimos = ultimas_sesiones(d)
    # la ventana del mes en curso tambien se excluye de la base aunque el mes no haya terminado: la base acaba en la entrada
    tom = en_ventana(len(d), ultimos)
    rnd = random.Random(SEMILLA)
    casos, placebo, azar, paises = [], {k: [] for k in PLACEBOS}, [], []
    for p in ultimos:
        if d[p].to_period("M") < PRIMER_MES or p + 3 >= len(d):
            continue
        entrada = d[p - 1]
        hist = lr.iloc[:p][(~tom[:p]) & (d[:p] >= BASE_DESDE)].iloc[-252:]
        comprobar_asof(hist, entrada)
        base = hist.mean()
        x = exceso(lr[ETF], p, base[ETF])
        casos.append({"caso_id": str(d[p].to_period("M")), "fecha_utc": entrada.strftime("%Y-%m-%d"), "r_pb": x - COSTE_PB,
                      "bruto_pb": x, "estres_pb": x - ESTRES_PB, "sesiones_base": int(len(hist))})
        cols = [c for c in PAISES if c in px.columns]
        if cols:
            paises.append(exceso(lr[cols], p, base[cols]))
        for k in PLACEBOS:
            y = exceso(lr[ETF], p + k, base[ETF])
            if y is not None:
                placebo[k].append(y - COSTE_PB)
        libres = [a for a in range(1, len(d) - 3) if not tom[a:a + 4].any() and d[a].to_period("M") == d[p].to_period("M")]
        if libres:
            azar.append([exceso(lr[ETF], rnd.choice(libres), base[ETF]) - COSTE_PB for _ in range(SORTEOS)])
    media = lambda v: float(np.mean(v)) if len(v) else None
    r = [c["r_pb"] for c in casos]
    res = {"tipo": "SOMBRA CARRIL (Alpaca) A-TOM", "casos": len(casos), "media_r_pb": media(r), "media_estres_pb": media([c["estres_pb"] for c in casos]),
           "sd_observada_pb": float(np.std(r, ddof=1)) if len(r) > 1 else None,
           "sin_las_5_mejores_pb": media(sorted(r)[:-5]) if len(r) > 5 else None,
           "placebos_media_pb": {str(k): media(v) for k, v in placebo.items()},
           "azar_p95_de_la_media_pb": float(np.percentile(np.mean(azar, axis=0), 95)) if azar else None,
           "azar_meses": len(azar), "paises_descriptivo_pb": media(paises), "semilla": SEMILLA, "coste_pb": COSTE_PB, "estres_pb": ESTRES_PB}
    return casos, res


def autoprueba():
    """Canario: un dato posterior a la entrada tiene que ser rechazado."""
    d = pd.bdate_range("2026-12-01", periods=10)
    try:
        comprobar_asof(pd.Series(range(10), index=d), d[5])
    except ValueError:
        return
    raise AssertionError("el canario no se ha rechazado")


def descargar():
    api = Alpaca(feed="sip")
    hasta = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(minutes=1)
    syms = ETF + PAISES
    raw = with_backoff(lambda: api.stock_bars(syms, "1Day", DESCARGA_DESDE, hasta))
    series = {}
    for s in syms:
        filas = raw.get(s, [])
        if filas:
            x = pd.DataFrame(filas).set_index("t")["c"].astype("float64")
            x.index = pd.DatetimeIndex(x.index).tz_convert(ET).normalize().tz_localize(None)
            series[s] = x[~x.index.duplicated()]
    faltan = [s for s in ETF if s not in series]
    if faltan:
        raise SystemExit(f"faltan series principales: {len(faltan)}")
    return pd.DataFrame(series).sort_index()


def main():
    autoprueba()
    px = descargar()
    casos, res = puntuar(px)
    res["datos"] = {"desde": str(px.index.min().date()), "hasta": str(px.index.max().date()), "sesiones": len(px),
                    "huecos_principales": int(px[ETF].isna().sum().sum())}
    os.makedirs(OUT, exist_ok=True)
    pd.DataFrame(casos, columns=["caso_id", "fecha_utc", "r_pb", "bruto_pb", "estres_pb", "sesiones_base"]).to_csv(os.path.join(OUT, "casos.csv"), index=False)
    with open(os.path.join(OUT, "resumen.json"), "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
