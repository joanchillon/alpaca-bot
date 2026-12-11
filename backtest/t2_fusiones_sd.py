"""EXPLORACION (no resultado). A-FUSIONES paso 1: cobertura SIP de los objetivos y sd por operacion. SOLO 2016-01-04..2018-10-31.
Declarado en EXPLORACION.md antes de mirar. NO calcula ni imprime medias, medianas, sumas ni cuantiles de rendimientos.
Entrada: cierre del primer dia de mercado posterior a la DEFM14A/SC TO-T. Salida: primer 8-K 1.02 o ultimo dia de la serie.
Si la serie sigue en 2018-10-31 sin 1.02, o 400 dias despues, la operacion queda abierta y se marca ahi."""
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from alpaca_api import Alpaca, AlpacaError  # noqa: E402
from rev16_momo import sha  # noqa: E402
from t2_tug import URL  # noqa: E402
from data import with_backoff  # noqa: E402

INI, FIN = pd.Timestamp("2016-01-04"), pd.Timestamp("2018-10-31")
DEST = os.path.join(os.path.dirname(HERE), "results", "t2_fusiones")


def serie(api, sym, ini, fin, asof):
    p = {"symbols": sym, "timeframe": "1Day", "start": ini.strftime("%Y-%m-%dT00:00:00Z"), "asof": asof,
         "end": fin.strftime("%Y-%m-%dT23:59:00Z"), "limit": 10000, "feed": "sip", "adjustment": "all"}
    try:
        raw = with_backoff(lambda: api._paged_bars(URL, p)).get(sym, [])
    except AlpacaError as e:
        if e.status not in (400, 404, 422):
            raise
        return None
    if not raw:
        return None
    t = pd.to_datetime([b["t"] for b in raw], utc=True).tz_convert("America/New_York").tz_localize(None).normalize()
    return pd.Series([float(b["c"]) for b in raw], index=t)


def sd(x):
    x = np.asarray(x, float)
    if len(x) < 30:
        return {"n": int(len(x))}
    corte = np.sort(np.abs(x))[-6]
    return {"n": int(len(x)), "sd_pct": float(x.std(ddof=1) * 100), "sd_sin_5_mayores_pct": float(x[np.abs(x) <= corte].std(ddof=1) * 100)}


def main():
    api = Alpaca(feed="sip")
    d = pd.read_csv(os.path.join(HERE, "ref", "fusiones_2016_2018.csv"), dtype={"symbol": str, "f_102": str}, keep_default_na=False)
    cal = serie(api, "SPY", INI, FIN, str(FIN.date())).index
    assert cal.max() <= FIN
    ops, motivo = [], {"sin_barras": 0, "sin_barra_de_entrada": 0, "precio_menor_2": 0, "sin_dia_de_entrada": 0}
    for x in d.itertuples():
        f = pd.Timestamp(x.fecha)
        k = int(cal.searchsorted(f, side="right"))
        if k >= len(cal) - 1:
            motivo["sin_dia_de_entrada"] += 1
            continue
        entrada = cal[k]
        tope = min(FIN, entrada + pd.Timedelta(days=400))
        s = serie(api, x.symbol, f - pd.Timedelta(days=10), tope, x.fecha)
        if s is None:
            motivo["sin_barras"] += 1
            continue
        assert s.index.max() <= FIN
        if entrada not in s.index:
            motivo["sin_barra_de_entrada"] += 1
            continue
        p0 = s[entrada]
        if p0 < 2:
            motivo["precio_menor_2"] += 1
            continue
        despues = s[s.index > entrada]
        fin_serie = despues.index[-1] if len(despues) else entrada
        termina = (cal[cal <= tope][-1] - fin_serie).days > 15
        salida, tipo = fin_serie, ("serie_termina" if termina else "abierta")
        if x.f_102:
            j = despues.index[despues.index >= pd.Timestamp(x.f_102)]
            if len(j):
                salida, tipo = j[0], "8k_102"
        ops.append({"r": s[salida] / p0 - 1, "dias": int(cal.searchsorted(salida) - k), "tipo": tipo,
                    "efectivo": int(x.efectivo), "form": x.form, "mes": str(entrada.to_period("M"))})
    o = pd.DataFrame(ops)
    out = {"tipo": "EXPLORACION A-FUSIONES paso 1 (sin medias)", "codigo_sha": sha(), "rango": [str(INI.date()), str(FIN.date())],
           "operaciones_en_lista": int(len(d)), "en_efectivo_en_lista": int(d["efectivo"].sum()), "descartes": motivo,
           "cobertura_pct": float(100 * len(o) / len(d)), "sets": {}}
    for nombre, g in (("efectivo", o[o.efectivo == 1]), ("todas", o), ("con_canje", o[o.efectivo == 0])):
        c = g[g.tipo != "abierta"]
        out["sets"][nombre] = {"con_abiertas": sd(g.r), "cerradas": sd(c.r), "por_tipo": g.tipo.value_counts().to_dict(),
                               "por_form": g.form.value_counts().to_dict(), "meses_distintos": int(g.mes.nunique()),
                               "dias_mercado_p50": float(g.dias.median()), "dias_mercado_p90": float(g.dias.quantile(0.9)),
                               "sd_cerradas_sd": {t: sd(c[c.tipo == t].r) for t in ("serie_termina", "8k_102")}}
    os.makedirs(DEST, exist_ok=True)
    json.dump(out, open(os.path.join(DEST, "resumen.json"), "w"), indent=1)
    print(json.dumps(out, indent=1), flush=True)


if __name__ == "__main__":
    main()
