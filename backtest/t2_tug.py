"""EXPLORACION (no resultado). A-TUG: compra a las 09:35 tras un hueco <= -3 % en el S&P 500, venta a las 15:55. SOLO 2016-01-04..2018-10-31.
Declarado en EXPLORACION.md antes de mirar. M=3: V1 sin resultados (8-K 2.02 o, sin ticker en la SEC, volumen de la vispera > 3x), V2 sin filtro, V3 solo volumen.
Control: hueco en (-2 %, -1 %] con el filtro V1. Canario: sucesos elegidos con el futuro (cierre > apertura). Solo agregados."""
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from alpaca_api import Alpaca, AlpacaError  # noqa: E402
from data import with_backoff  # noqa: E402
from lab4 import sp500_members  # noqa: E402
from rev16_momo import sha  # noqa: E402
from t2_matriz_acciones import marco  # noqa: E402

INI, FIN = pd.Timestamp("2016-01-04"), pd.Timestamp("2018-10-31")
URL = "https://data.alpaca.markets/v2/stocks/bars"
MEDIAS = {"2016-11-25", "2017-07-03", "2017-11-24", "2018-07-03"}   # cierre 13:00; Alpaca da barras hasta las 16:00
DEST = os.path.join(os.path.dirname(HERE), "results", "t2_tug")
malos = set()


def barras(api, syms, tf, ini, fin):
    params = {"symbols": ",".join(syms), "timeframe": tf, "start": ini, "end": fin, "limit": 10000, "feed": "sip", "adjustment": "all"}
    try:
        return with_backoff(lambda: api._paged_bars(URL, params))
    except AlpacaError as e:
        if e.status not in (400, 404, 422):
            raise
        if len(syms) == 1:
            malos.add(syms[0])
            return {}
        h = len(syms) // 2
        return {**barras(api, syms[:h], tf, ini, fin), **barras(api, syms[h:], tf, ini, fin)}


def resultados_previos(cal):
    """(simbolo, sesion D) con 8-K 2.02 aceptado en (D-1 16:00, D 09:30] hora de NY."""
    e = pd.read_csv(os.path.join(HERE, "ref", "earn_8k202_2016_2018.csv"))
    t = pd.to_datetime(e["accepted_utc"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    aperturas = (cal + pd.Timedelta(hours=9, minutes=30)).to_numpy()
    cierres = (cal + pd.Timedelta(hours=16)).to_numpy()
    out = set()
    for s, x in zip(e["symbol"], t.to_numpy()):
        i = int(np.searchsorted(aperturas, x))          # primera apertura >= x
        if 0 < i < len(cal) and x > cierres[i - 1]:
            out.add((s, cal[i]))
    return out, set(e["symbol"])


def resumen(x):
    """x: filas (dia, bruto, spy, hueco_5min)."""
    if len(x) < 2:
        return {"n": int(len(x))}
    d = pd.DataFrame(x, columns=["dia", "bruto", "spy", "roto"])
    d["rel"] = d["bruto"] - d["spy"]
    out = {"n": int(len(d)), "dias": int(d["dia"].nunique())}
    top = d["dia"].value_counts().head(5).index
    for nombre, y in (("todo", d), ("sin_5_dias_mayores", d[~d["dia"].isin(top)]), ("sin_dias_con_corte", d[~d["roto"]]),
                      ("2016", d[d["dia"].dt.year == 2016]), ("2017", d[d["dia"].dt.year == 2017]), ("2018", d[d["dia"].dt.year == 2018])):
        if len(y) < 2:
            continue
        g = y.groupby("dia")[["bruto", "rel"]].mean()
        t = lambda c: float(g[c].mean() / g[c].std() * len(g) ** .5) if len(g) > 1 and g[c].std() else 0.0
        out[nombre] = {"n": int(len(y)), "dias": int(len(g)), "bruto_pct": float(y["bruto"].mean() * 100), "bruto_mediana_pct": float(y["bruto"].median() * 100),
                       "rel_spy_pct": float(y["rel"].mean() * 100), "bruto_media_diaria_pct": float(g["bruto"].mean() * 100), "rel_media_diaria_pct": float(g["rel"].mean() * 100),
                       "t_dias_bruto": t("bruto"), "t_dias_rel": t("rel"), "acierto": float((y["bruto"] > 0).mean()),
                       "neto_5pb_pct": float((y["bruto"].mean() - 0.001) * 100), "neto_10pb_pct": float((y["bruto"].mean() - 0.002) * 100)}
    return out


def main():
    api = Alpaca(feed="sip")
    cal_all = pd.bdate_range("2015-12-01", FIN)
    sp = sp500_members(cal_all)
    syms = sorted(set(sp.columns) | {"SPY"})
    diario = {}
    for i in range(0, len(syms), 20):
        for s, raw in barras(api, syms[i:i + 20], "1Day", "2015-12-01T00:00:00Z", "2018-10-31T23:59:00Z").items():
            diario[s] = marco(raw)
    cal = diario["SPY"].index.normalize()
    assert cal.max() <= FIN
    prev, mapeados = resultados_previos(cal)
    cand = {}                                            # dia -> [(simbolo, hueco, sin_resultados, volumen_ok, fuga)]
    miembro_dias, sin_precio = 0, 0
    sp = sp.reindex(cal, method="ffill").fillna(False)
    for s in sp.columns:
        m = sp[s].astype(bool)
        d = diario.get(s)
        miembro_dias += int(m[m.index >= INI].sum())
        if d is None:
            sin_precio += int(m[m.index >= INI].sum())
            continue
        d = d.copy()
        d.index = d.index.normalize()
        d = d.reindex(cal)
        sin_precio += int((m & d["c"].isna() & (cal >= INI)).sum())
        hueco = d["o"] / d["c"].shift(1) - 1
        vol_alto = (d["v"].shift(1) > 3 * d["v"].shift(2).rolling(20, min_periods=10).mean())
        for dia in cal[(m & (hueco <= -0.01) & (cal >= INI)).to_numpy()]:
            h = float(hueco[dia])
            if -0.02 >= h > -0.03:
                continue
            vol_ok = not bool(vol_alto[dia])
            sin_res = ((s, dia) not in prev) if s in mapeados else vol_ok
            cand.setdefault(dia, []).append((s, h, sin_res, vol_ok, bool(d["c"][dia] > d["o"][dia])))
    print("dias con candidatos", len(cand), "candidatos", sum(map(len, cand.values())), flush=True)
    sets = {k: [] for k in ("V1", "V2", "V3", "control", "canario")}
    medias_sesiones, sin_barra, descartados_resultados = 0, 0, 0
    for k, dia in enumerate(sorted(cand)):
        lst = cand[dia]
        nombres = sorted({x[0] for x in lst})
        ds = dia.strftime("%Y-%m-%d")
        got = {}
        for i in range(0, len(nombres) + 1, 40):
            got.update(barras(api, (["SPY"] + nombres)[i:i + 40], "1Min", ds + "T13:30:00Z", ds + "T21:00:00Z"))

        def precios(s):
            raw = got.get(s)
            if not raw:
                return None
            df = pd.DataFrame(raw)
            t = pd.DatetimeIndex(df["t"]).tz_convert("America/New_York")
            mi = (t.hour * 60 + t.minute).to_numpy()
            ok = (mi >= 570) & (mi < 960)
            mi, o = mi[ok], df["o"].to_numpy(float)[ok]
            a, b = np.where((mi >= 575) & (mi <= 580))[0], np.where((mi >= 955) & (mi < 960))[0]
            if not len(a) or not len(b):
                return None
            return o[b[0]] / o[a[0]] - 1, bool((np.diff(mi) >= 6).any())

        spy = None if ds in MEDIAS else precios("SPY")
        if spy is None:                                   # media sesion
            medias_sesiones += 1
            continue
        for s, h, sin_res, vol_ok, fuga in lst:
            p = precios(s)
            if p is None:
                sin_barra += 1
                continue
            fila = (dia, p[0], spy[0], p[1])
            if h <= -0.03:
                sets["V2"].append(fila)
                if sin_res:
                    sets["V1"].append(fila)
                else:
                    descartados_resultados += 1
                if vol_ok:
                    sets["V3"].append(fila)
                if sin_res and fuga:
                    sets["canario"].append(fila)
            elif sin_res:
                sets["control"].append(fila)
        if k % 100 == 0:
            print(f"  {k}/{len(cand)} {ds}", flush=True)
    por_dia = pd.Series([x[0] for x in sets["V1"]]).value_counts().head(8)
    out = {"tipo": "EXPLORACION A-TUG", "codigo_sha": sha(), "rango": [str(INI.date()), str(FIN.date())], "M": 3,
           "simbolos_pedidos": len(syms), "con_datos": len(diario), "rechazados": len(malos), "miembro_dias_sin_precio_pct": 100 * sin_precio / max(1, miembro_dias),
           "pct_miembros_con_ticker_sec": 100 * len(set(sp.columns) & mapeados) / len(sp.columns), "sucesos_descartados_por_resultados": descartados_resultados,
           "medias_sesiones": medias_sesiones, "sucesos_sin_barra_0935_o_1555": sin_barra, "dias_con_mas_sucesos_V1": {str(k.date()): int(v) for k, v in por_dia.items()},
           "sets": {k: resumen(v) for k, v in sets.items()}}
    os.makedirs(DEST, exist_ok=True)
    json.dump(out, open(os.path.join(DEST, "resumen.json"), "w"), indent=1)
    print(json.dumps(out, indent=1), flush=True)


if __name__ == "__main__":
    main()
