"""SOMBRA CARRIL (Alpaca) A-TOM: cambio de mes. Registro research/registro/carril-2026-12-16-alpaca-atom.md. Sin ordenes.

Un caso = un cambio de mes desde diciembre 2026. Ventana: del cierre del dia -2 al cierre del +3 (dia -1 = ultima sesion del mes).
Exceso por ETF = suma de los 4 rendimientos log de la ventana - 4 x media diaria del ETF en sesiones fuera de ventana desde
2026-12-04 hasta la entrada (max. 252). r = media de los 12 ETF - coste (10 pb ida y vuelta). Barras diarias ajustadas de Alpaca.
Caso perdido (con motivo) si falta una barra de un ETF principal en la ventana. Sin cache. Salida solo agregada (medias entre ETF por mes), sin precios ni cifras por ETF. Posterior: tools/carril_normal.py."""
import json
import math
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
COSTE_PB, ESTRES_PB, SEMILLA, SORTEOS, SD_PB = 10.0, 20.0, 20261216, 1000, 250.0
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


def exceso(lr, a, base, n=4, estricto=True):
    """Media entre ETF del exceso (pb) de la ventana de n rendimientos desde a; None si no esta completa (estricto: en todos los ETF)."""
    w = lr.iloc[a:a + n]
    if a < 1 or len(w) < n:
        return None
    x = w.sum(min_count=n) - n * base
    if estricto and x.isna().any():
        return None
    x = x.dropna()
    return float(x.mean()) * 1e4 if len(x) else None


def prob_ventaja(r, sd=SD_PB):
    """P(mu > 0) como en tools/carril_normal.py: prior N(0; (0,2 sd)^2); sd observada si es mayor y hay >= 20 casos."""
    if len(r) >= 20:
        sd = max(sd, float(np.std(r, ddof=1)))
    prec = 1 / (0.2 * sd) ** 2 + len(r) / sd ** 2
    z = (sum(r) / sd ** 2) / prec * math.sqrt(prec)
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def puntuar(px):
    """px: cierres ajustados (indice = fecha de sesion). Devuelve (casos, resumen)."""
    lr = np.log(px).diff()
    d = px.index
    ultimos = ultimas_sesiones(d)
    # la ventana del mes en curso tambien se excluye de la base aunque el mes no haya terminado: la base acaba en la entrada
    tom = en_ventana(len(d), ultimos)
    rnd = random.Random(SEMILLA)
    casos, placebo, azar, paises = [], {k: [] for k in PLACEBOS}, [], []
    perdidos, meseta = [], {"k-1": [], "k+1": [], "ventana3": [], "ventana5": []}
    for p in ultimos:
        if d[p].to_period("M") < PRIMER_MES or p + 3 >= len(d):
            continue
        entrada = d[p - 1]
        hist = lr.iloc[:p][(~tom[:p]) & (d[:p] >= BASE_DESDE)].iloc[-252:]
        comprobar_asof(hist, entrada)
        base = hist.mean()
        x = exceso(lr[ETF], p, base[ETF])
        if x is None:
            faltan = [c for c in ETF if px[c].iloc[p - 1:p + 4].isna().any()]
            perdidos.append({"caso_id": str(d[p].to_period("M")), "motivo": f"falta barra en la ventana en {len(faltan)} ETF principales"})
            continue
        for nombre, a, n in (("k-1", p - 1, 4), ("k+1", p + 1, 4), ("ventana3", p, 3), ("ventana5", p, 5)):
            y = exceso(lr[ETF], a, base[ETF], n)
            if y is not None:
                meseta[nombre].append(y - COSTE_PB)
        casos.append({"caso_id": str(d[p].to_period("M")), "fecha_utc": entrada.strftime("%Y-%m-%d"), "r_pb": x - COSTE_PB,
                      "bruto_pb": x, "estres_pb": x - ESTRES_PB, "sesiones_base": int(len(hist))})
        cols = [c for c in PAISES if c in px.columns]
        if cols:
            y = exceso(lr[cols], p, base[cols], estricto=False)
            if y is not None:
                paises.append(y)
        for k in PLACEBOS:
            y = exceso(lr[ETF], p + k, base[ETF])
            if y is not None:
                placebo[k].append(y - COSTE_PB)
        libres = [a for a in range(1, len(d) - 3) if not tom[a:a + 4].any() and d[a].to_period("M") == d[p].to_period("M")]
        sorteables = [v - COSTE_PB for v in (exceso(lr[ETF], a, base[ETF]) for a in libres) if v is not None]
        if sorteables:
            azar.append([rnd.choice(sorteables) for _ in range(SORTEOS)])
    media = lambda v: float(np.mean(v)) if len(v) else None
    r = [c["r_pb"] for c in casos]
    res = {"tipo": "SOMBRA CARRIL (Alpaca) A-TOM", "casos": len(casos), "media_r_pb": media(r), "media_estres_pb": media([c["estres_pb"] for c in casos]),
           "sd_observada_pb": float(np.std(r, ddof=1)) if len(r) > 1 else None,
           "sin_las_5_mejores_pb": media(sorted(r)[:-5]) if len(r) > 5 else None,
           "placebos_media_pb": {str(k): media(v) for k, v in placebo.items()},
           "azar_p95_de_la_media_pb": float(np.percentile(np.mean(azar, axis=0), 95)) if azar else None,
           "azar_meses": len(azar),
           "azar_pct_sorteos_P95": float(np.mean([prob_ventaja(list(c)) >= 0.95 for c in zip(*azar)])) * 100 if azar else None,
           "meseta_media_pb": {k: media(v) for k, v in meseta.items()}, "meseta_casos": {k: len(v) for k, v in meseta.items()},
           "P_ventaja": prob_ventaja(r) if r else None, "P_ventaja_estres": prob_ventaja([c["estres_pb"] for c in casos]) if casos else None,
           "perdidos": perdidos, "paises_descriptivo_pb": media(paises), "semilla": SEMILLA, "coste_pb": COSTE_PB, "estres_pb": ESTRES_PB}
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
