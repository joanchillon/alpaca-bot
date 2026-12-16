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
                             ("desde 2026-05-17 (solo absoluto)", lambda i: i > CORTE)):
            y = x[sel(x.index)]
            movs = {}
            # intradia: apertura de la barra i al cierre de la barra i+k-1, sin solapar y dentro de la sesion
            for nombre, k in (("15 min", 1), ("1 h", 4), ("4 h", 16)):
                r = []
                for _, d in y.groupby(y.index.normalize()):
                    for i in range(0, len(d) - k + 1, k):
                        r.append(abs(d["c"].iloc[i + k - 1] / d["o"].iloc[i] - 1) * 100)
                movs[nombre] = (pd.Series(r), dia_entero)
            c = cierre[sel(cierre.index)]
            for nombre, k in (("1 dia (cierre a cierre)", 1), ("3 sesiones", 3), ("5 sesiones", 5)):
                p = c.iloc[::k]
                movs[nombre] = ((p / p.shift(1) - 1).abs().dropna() * 100, cierre_sp)
            for nombre, (m, spread) in movs.items():
                media = float(m.mean())
                filas.append({"simbolo": sym, "periodo": periodo, "plazo": nombre, "n": len(m),
                              "mov_medio_pct": round(media, 3), "mov_mediano_pct": round(float(m.median()), 3),
                              "spread_usado_pct": round(spread, 4),
                              "acierto_necesario_pct": round((0.5 + spread / (2 * media)) * 100, 2),
                              "acierto_con_peor_franja_pct": round((0.5 + peor / (2 * media)) * 100, 2)})
    os.makedirs(OUT, exist_ok=True)
    res = pd.DataFrame(filas)
    res.to_csv(os.path.join(OUT, "coste_etf.csv"), index=False)
    print(res.to_string(index=False))
    fr = pd.DataFrame(franjas)
    fr.to_csv(os.path.join(OUT, "spread_franjas.csv"), index=False)
    print(fr.to_string(index=False))


if __name__ == "__main__":
    main()
