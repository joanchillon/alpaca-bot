"""A-RELAMPAGO paso 1: SOLO RECUENTO de caidas >= 4 % en <= 60 min (condiciones del Validador 2, 16 dic 2026).
No calcula ningun precio posterior al minuto del episodio ni ninguna rentabilidad. Salida solo agregada (repo publico): sin tickers,
sin fechas sueltas, sin precios. Universo: acciones de Alpaca activas e inactivas, sin ETF, cierre previo sin ajustar > 5 $ y volumen
en dolares medio de los 20 dias previos > 20 M$; dato invalido si una rentabilidad diaria ajustada de la ventana pasa de +300 %.
Episodio: cierre de la barra de 1 min >= umbral por debajo del maximo de las barras de los 60 min previos (dentro de la sesion),
terminado a las 15:00 NY o antes (medias sesiones: 12:00), y SPY cayendo < 0,5 % desde el minuto de ese maximo. Primer minuto por
accion-dia para cada umbral k: caida >= max(4 %, k * sd20 / raiz(6,5)), con k = 0 (solo 4 %), 4, 6 (decide) y 8.
Limite declarado: simbolos de hoy (sin asof): un cambio de ticker puede perder historia. Sin cache."""
import json
import os
import random
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from data import ET, HALF_DAYS, with_backoff   # primero: data.py pone la raiz del repo en sys.path
from alpaca_api import DATA, Alpaca, AlpacaError, iso
from f4_barrido import ETF_CONOCIDOS, filtrar_activos

OUT = os.environ.get("BT_OUT", os.path.join(os.path.dirname(__file__), "..", "results", "relampago"))
TRAMOS = {"exploracion": ("2016-01-04", "2018-10-31"), "oos": ("2023-01-03", "2026-11-30")}
DIAS_MUESTRA, SEMILLA = 60, 20261216
UMBRALES = (0, 4, 6, 8)
DECIDE, CIERRE_N_EFF, RHO = 6, 1600, 0.2
CAIDA_MIN, SPY_MAX = 0.04, 0.005


def episodios(t, h, c, spy, sigma_h):
    """t: minutos desde medianoche NY (ordenados) de las barras; h, c: maximo y cierre; spy: cierre de SPY por minuto (dict);
    sigma_h: volatilidad horaria. Devuelve {k: minuto} y se detiene en cuanto estan todos: no lee nada posterior."""
    out = {}
    ini = 0
    for i in range(len(t)):
        while t[i] - t[ini] >= 60:
            ini += 1
        j = ini + int(np.argmax(h[ini:i + 1]))
        caida = 1 - c[i] / h[j]
        if caida < CAIDA_MIN:
            continue
        a, b = spy.get(t[j]), spy.get(t[i])
        if a is None or b is None or 1 - b / a >= SPY_MAX:
            continue
        for k in UMBRALES:
            if k not in out and caida >= max(CAIDA_MIN, k * sigma_h):
                out[k] = t[i]
        if len(out) == len(UMBRALES):
            break
    return out


def autoprueba():
    t = np.arange(570, 700)
    h = np.full(len(t), 100.0)
    c = np.full(len(t), 100.0)
    c[30] = 95.0
    spy = {int(m): 200.0 for m in t}
    base = episodios(t, h, c, spy, 0.007)
    assert base == {0: 600, 4: 600, 6: 600}, base                 # 5 % llega a 4x0,7 y 6x0,7 = 4,2 %, no a 8x
    c2 = c.copy()
    c2[31:] = 1.0                                                 # el futuro no cambia lo ya detectado
    assert episodios(t[:31], h[:31], c2[:31], spy, 0.007) == base
    spy[600] = 198.0                                              # el mercado cae 1 %: no cuenta
    assert episodios(t, h, c, spy, 0.007) == {}
    n, m2 = n_eff(np.array([2.0, 0.0]), 10)
    assert abs(n - 10 / 1.2) < 1e-9 and m2 == 2


def n_eff(m, dias_tramo):
    """n efectivo proyectado al tramo a partir de los recuentos por dia de la muestra."""
    s = m.sum()
    if s == 0:
        return 0.0, 0.0
    mp = float((m ** 2).sum() / s)
    return float(m.mean() * dias_tramo / (1 + (mp - 1) * RHO)), mp


def barras(api, syms, tf, ini, fin, adj):
    params = {"symbols": ",".join(syms), "timeframe": tf, "start": iso(ini), "end": iso(fin), "limit": 10000,
              "feed": "sip", "adjustment": adj}
    return with_backoff(lambda: api._paged_bars(f"{DATA}/v2/stocks/bars", params))


def lotes(x, n):
    return [x[i:i + n] for i in range(0, len(x), n)]


def tabla(rows):
    df = pd.DataFrame(rows).set_index("t")
    df.index = df.index.tz_convert(ET).tz_localize(None)
    return df[~df.index.duplicated()].sort_index()


def un_dia(api, d, simbolos, inactivas):
    fin = d.tz_localize(ET) + pd.Timedelta(hours=23)
    ini = fin - pd.Timedelta(days=45)
    cand = {}
    for lote in lotes(simbolos, 200):
        for s, rows in barras(api, lote, "1Day", ini.to_pydatetime(), fin.to_pydatetime(), "raw").items():
            x = tabla(rows)
            x.index = x.index.normalize()
            if d not in x.index:
                continue
            prev = x[x.index < d].tail(20)
            if len(prev) < 20 or prev["c"].iloc[-1] <= 5 or (prev["c"] * prev["v"]).mean() <= 20e6:
                continue
            hoy = x.loc[d]
            if (hoy["h"] - hoy["l"]) / hoy["h"] >= CAIDA_MIN:
                cand[s] = None
    sigma = {}
    for lote in lotes(sorted(cand), 200):
        for s, rows in barras(api, lote, "1Day", ini.to_pydatetime(), fin.to_pydatetime(), "all").items():
            x = tabla(rows)
            x.index = x.index.normalize()
            r = x["c"].pct_change()
            if (r[r.index <= d].tail(21) > 3.0).any():
                continue
            previos = r[r.index < d].tail(20).dropna()
            if len(previos) >= 19 and previos.std() > 0:
                sigma[s] = float(previos.std() / np.sqrt(6.5))
    corte = 12 * 60 if d in HALF_DAYS else 15 * 60
    a = (d + pd.Timedelta(minutes=570)).tz_localize(ET).to_pydatetime()
    b = (d + pd.Timedelta(minutes=corte)).tz_localize(ET).to_pydatetime()

    def minutos(x):
        m = x.index.hour * 60 + x.index.minute
        ok = (m >= 570) & (m < corte)                     # la barra t cierra en t+1: la ultima usada cierra a las 15:00
        return m[ok].to_numpy(), x[ok]

    m, x = minutos(tabla(barras(api, ["SPY"], "1Min", a, b, "raw")["SPY"]))
    spy = dict(zip(m.tolist(), x["c"].tolist()))
    cuenta = {k: 0 for k in UMBRALES}
    sin_barras, con_inactiva = 0, 0
    for lote in lotes(sorted(sigma), 50):
        got = barras(api, lote, "1Min", a, b, "raw")
        for s in lote:
            if not got.get(s):
                sin_barras += 1
                continue
            m, x = minutos(tabla(got[s]))
            for k in episodios(m, x["h"].to_numpy(), x["c"].to_numpy(), spy, sigma[s]):
                cuenta[k] += 1
            con_inactiva += s in inactivas
    return cuenta, {"prefiltro": len(cand), "con_sigma": len(sigma), "sin_barras_1min": sin_barras, "de_inactivas": con_inactiva}


def main():
    autoprueba()
    api = Alpaca(feed="sip")
    listas = {e: filtrar_activos(api._req("GET", f"{api.base}/v2/assets", params={"status": e, "asset_class": "us_equity"}), e)[0]
              for e in ("active", "inactive")}
    simbolos = sorted((listas["active"] | listas["inactive"]) - ETF_CONOCIDOS)
    inactivas = listas["inactive"] - listas["active"]
    assert listas["inactive"], "sin lista de inactivas: solo supervivientes, no vale"
    res = {"codigo": os.environ.get("GITHUB_SHA"), "semilla": SEMILLA, "simbolos": len(simbolos), "inactivas": len(inactivas),
           "tramos": {}}
    for nombre, (ini, fin) in TRAMOS.items():
        spy = barras(api, ["SPY"], "1Day", datetime.fromisoformat(ini).replace(tzinfo=timezone.utc),
                     datetime.fromisoformat(fin).replace(tzinfo=timezone.utc) + timedelta(hours=23), "raw")["SPY"]
        dias = tabla(spy).index.normalize()
        rng = random.Random(f"{SEMILLA}-{nombre}")
        anios = sorted(set(dias.year))
        muestra = []
        for i, y in enumerate(anios):                       # reparto por anio, mismo numero por anio
            cupo = DIAS_MUESTRA // len(anios) + (i < DIAS_MUESTRA % len(anios))
            muestra += rng.sample(list(dias[dias.year == y]), cupo)
        filas, cobertura = [], []
        for n, d in enumerate(sorted(muestra), 1):
            cuenta, cob = un_dia(api, d, simbolos, inactivas)
            filas.append({"anio": d.year, **cuenta})
            cobertura.append(cob)
            print(f"{nombre}: dia {n} de {len(muestra)}", flush=True)
        f = pd.DataFrame(filas)
        out = {"dias_del_tramo": len(dias), "dias_muestra": len(f), "cobertura_total": pd.DataFrame(cobertura).sum().to_dict(),
               "umbrales": {}}
        rs = np.random.default_rng(SEMILLA)
        for k in UMBRALES:
            m = f[k].to_numpy(float)
            central, mp = n_eff(m, len(dias))
            boot = [n_eff(rs.choice(m, len(m)), len(dias))[0] for _ in range(5000)]
            out["umbrales"][str(k)] = {
                "episodios_muestra": int(m.sum()), "por_dia_media": round(float(m.mean()), 2),
                "por_dia_p90": float(np.percentile(m, 90)), "por_dia_max": int(m.max()), "m_prima": round(mp, 2),
                "por_anio": {int(y): int(v) for y, v in f.groupby("anio")[k].sum().items()},
                "n_tramo": round(float(m.mean() * len(dias))), "n_eff_tramo": round(central),
                "n_eff_ic95": [round(float(np.percentile(boot, q))) for q in (2.5, 97.5)]}
        res["tramos"][nombre] = out
    lo, hi = res["tramos"]["oos"]["umbrales"][str(DECIDE)]["n_eff_ic95"]
    res["decision"] = "cerrar" if hi < CIERRE_N_EFF else "seguir (8x exacto y 8-K)" if lo > CIERRE_N_EFF else "ampliar a 120 dias"
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "recuento.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    try:
        main()
    except AlpacaError as e:                                  # sin el cuerpo del error: el log es publico
        raise SystemExit(f"Alpaca HTTP {e.status}") from None
