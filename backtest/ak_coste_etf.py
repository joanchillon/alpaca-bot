"""AK-SENAL paso 1, ETF al contado (IBIT, ETHA): spread y movimiento por plazo. Solo cifras agregadas: ni barras ni
cotizaciones salen del run, y no se usa la cache. No mira ninguna senal."""
import os
import random
from datetime import datetime, timedelta, timezone

import pandas as pd

from data import ET, Data, regular_session, with_backoff
from alpaca_api import DATA, iso

OUT = os.environ.get("BT_OUT", os.path.join(os.path.dirname(__file__), "..", "results", "ak_senal"))
END = datetime(2026, 12, 16, tzinfo=timezone.utc)
SYMS = {"IBIT": datetime(2024, 3, 18, tzinfo=timezone.utc), "ETHA": datetime(2024, 7, 23, tzinfo=timezone.utc)}
CORTE = pd.Timestamp("2026-05-16 23:59")  # EXPLORACION.md v1.22: despues, solo movimiento absoluto y spread
# franjas de spread (segundos desde medianoche, Nueva York); 100 cotizaciones al azar en cada una
FRANJAS = {"09:30-09:35": (34200, 34500), "09:35-10:00": (34500, 36000), "10-11": (36000, 39600),
           "11-12": (39600, 43200), "12-13": (43200, 46800), "13-14": (46800, 50400), "14-15": (50400, 54000),
           "15:00-15:55": (54000, 57300), "15:55-16:00": (57300, 57600)}


PAR = {"IBIT": "BTC/USD", "ETHA": "ETH/USD"}
COLUMNAS = {"simbolo", "periodo", "plazo", "franja_NY", "n", "mov_medio_pct", "mov_mediano_pct", "spread_usado_pct",
            "spread_mediano_pct", "spread_p90_pct", "acierto_necesario_pct", "acierto_con_peor_franja_pct",
            "dif_cripto_mediana_pct", "dif_cripto_p90_pct", "n_dif"}


def movimientos(x, sel):
    """Movimiento CON signo por plazo, solo para uso interno; indice = inicio del tramo (sesion y posicion)."""
    y = x[sel(x.index)]
    out = {}
    # intradia: apertura de la barra i al cierre de la barra i+k-1, sin solapar y dentro de la sesion
    for nombre, k in (("15 min", 1), ("1 h", 4), ("4 h", 16)):
        r, t = [], []
        for _, d in y.groupby(y.index.normalize()):
            for i in range(0, len(d) - k + 1, k):
                r.append((d["c"].iloc[i + k - 1] / d["o"].iloc[i] - 1) * 100)
                t.append(d.index[i])
        out[nombre] = pd.Series(r, index=t, dtype="float64")
    c = y["c"].groupby(y.index.normalize()).last()
    for nombre, k in (("1 dia (cierre a cierre)", 1), ("3 sesiones", 3), ("5 sesiones", 5)):
        p = c.iloc[::k]
        out[nombre] = (p / p.shift(1) - 1).dropna() * 100
    return out


def solo_agregados(t):
    """Condicion del Validador 2: nada de precios, barras, signos ni fechas sueltas en la salida."""
    assert set(t.columns) <= COLUMNAS and len(t) < 100
    num = t.select_dtypes("number")
    assert (num.fillna(0) >= 0).all().all()


def main():
    api = Data().api
    filas, franjas = [], []
    for sym, ini in SYMS.items():
        raw = with_backoff(lambda: api.stock_bars([sym], "15Min", ini, END))[sym]
        x = pd.DataFrame(raw).set_index("t").sort_index()
        x.index = x.index.tz_convert(ET).tz_localize(None)
        x = regular_session(x)
        dia = x.index.normalize()
        cierre = x["c"].groupby(dia).last()
        cr = with_backoff(lambda: api.crypto_bars([PAR[sym]], "15Min", ini))[PAR[sym]]
        cr = pd.DataFrame(cr).set_index("t").sort_index()
        cr.index = cr.index.tz_convert(ET).tz_localize(None)
        cr = cr[~cr.index.duplicated()].reindex(x.index)  # misma barra que el ETF; sin relleno
        rng = random.Random(f"20261216{sym}")
        dias = [d for d in cierre.index[cierre.index >= pd.Timestamp("2026-09-16")] if len(x[dia == d]) == 26]
        spreads = {}
        for franja, (s0, s1) in FRANJAS.items():
            sp = []
            for _ in range(100):
                d = rng.choice(dias)
                t = (pd.Timestamp(d) + pd.Timedelta(seconds=rng.randrange(s0, s1))).tz_localize(ET)
                page = with_backoff(lambda: api._req("GET", f"{DATA}/v2/stocks/quotes", params={
                    "symbols": sym, "start": iso(t.to_pydatetime()),
                    "end": iso((t + pd.Timedelta(seconds=30)).to_pydatetime()), "limit": 1, "feed": "sip"}))
                q = (page.get("quotes") or {}).get(sym) or []
                if q and q[0]["ap"] >= q[0]["bp"] > 0:
                    sp.append((q[0]["ap"] - q[0]["bp"]) / ((q[0]["ap"] + q[0]["bp"]) / 2) * 100)
            spreads[franja] = (float(pd.Series(sp).median()), float(pd.Series(sp).quantile(0.9)), len(sp))
        for franja, (med, p90, n) in spreads.items():
            franjas.append({"simbolo": sym, "franja_NY": franja, "spread_mediano_pct": round(med, 4),
                            "spread_p90_pct": round(p90, 4), "n": n})
        dia_entero = float(pd.Series([v[0] for v in spreads.values()]).median())
        peor = max(v[0] for v in spreads.values())  # incluye apertura y cierre
        cierre_sp = spreads["15:55-16:00"][0]
        for periodo, sel in (("exploracion hasta 2026-05-16", lambda i: i <= CORTE),
                             ("desde 2026-05-17 (solo absoluto)", lambda i: i > CORTE),
                             ("ultimo trimestre (desde 2026-09-16)", lambda i: i >= pd.Timestamp("2026-09-16"))):
            etf, cri = movimientos(x, sel), movimientos(cr, sel)
            for nombre, r in etf.items():
                m = r.abs()
                spread = cierre_sp if ("dia" in nombre or "sesiones" in nombre) else dia_entero
                dif = (r - cri[nombre].reindex(r.index)).abs().dropna()
                media = float(m.mean())
                filas.append({"simbolo": sym, "periodo": periodo, "plazo": nombre, "n": len(m),
                              "mov_medio_pct": round(media, 3), "mov_mediano_pct": round(float(m.median()), 3),
                              "spread_usado_pct": round(spread, 4),
                              "acierto_necesario_pct": round((0.5 + spread / (2 * media)) * 100, 2),
                              "acierto_con_peor_franja_pct": round((0.5 + peor / (2 * media)) * 100, 2),
                              "dif_cripto_mediana_pct": round(float(dif.median()), 3),
                              "dif_cripto_p90_pct": round(float(dif.quantile(0.9)), 3), "n_dif": len(dif)})
    os.makedirs(OUT, exist_ok=True)
    res, fr = pd.DataFrame(filas), pd.DataFrame(franjas)
    solo_agregados(res)
    solo_agregados(fr)
    print("spread: cotizaciones SIP")
    res.to_csv(os.path.join(OUT, "coste_etf.csv"), index=False)
    print(res.to_string(index=False))
    fr.to_csv(os.path.join(OUT, "spread_franjas.csv"), index=False)
    print(fr.to_string(index=False))


if __name__ == "__main__":
    main()
