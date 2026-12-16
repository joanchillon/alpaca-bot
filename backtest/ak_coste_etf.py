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
SYMS = {"IBIT": datetime(2024, 1, 11, tzinfo=timezone.utc), "ETHA": datetime(2024, 7, 23, tzinfo=timezone.utc)}


def main():
    api = Data().api
    filas = []
    for sym, ini in SYMS.items():
        raw = with_backoff(lambda: api.stock_bars([sym], "15Min", ini, END))[sym]
        x = pd.DataFrame(raw).set_index("t").sort_index()
        x.index = x.index.tz_convert(ET).tz_localize(None)
        x = regular_session(x)
        dia = x.index.normalize()
        cierre = x["c"].groupby(dia).last()
        movs = {}
        # intradia: apertura de la barra i al cierre de la barra i+k-1, sin solapar y dentro de la sesion
        for nombre, k in (("15 min", 1), ("1 h", 4), ("4 h", 16)):
            r = []
            for _, d in x.groupby(dia):
                for i in range(0, len(d) - k + 1, k):
                    r.append(abs(d["c"].iloc[i + k - 1] / d["o"].iloc[i] - 1) * 100)
            movs[nombre] = pd.Series(r)
        for nombre, k in (("1 dia (cierre a cierre)", 1), ("3 sesiones", 3), ("5 sesiones", 5)):
            p = cierre.iloc[::k]
            movs[nombre] = (p / p.shift(1) - 1).abs().dropna() * 100
        rng = random.Random(f"20261216{sym}")
        dias = list(cierre.index[cierre.index >= pd.Timestamp("2026-09-16")])
        sp = []
        for _ in range(300):
            d = rng.choice(dias)
            t = (pd.Timestamp(d) + pd.Timedelta(seconds=rng.randrange(35100, 46500))).tz_localize(ET)  # 9:45-12:55
            page = with_backoff(lambda: api._req("GET", f"{DATA}/v2/stocks/quotes", params={
                "symbols": sym, "start": iso(t.to_pydatetime()), "end": iso((t + pd.Timedelta(minutes=1)).to_pydatetime()),
                "limit": 1, "feed": "sip"}))
            q = (page.get("quotes") or {}).get(sym) or []
            if q and q[0]["ap"] >= q[0]["bp"] > 0:
                sp.append((q[0]["ap"] - q[0]["bp"]) / ((q[0]["ap"] + q[0]["bp"]) / 2) * 100)
        spread = float(pd.Series(sp).median())
        for nombre, m in movs.items():
            media = float(m.mean())
            filas.append({"simbolo": sym, "plazo": nombre, "n": len(m), "mov_medio_pct": round(media, 3),
                          "mov_mediano_pct": round(float(m.median()), 3), "spread_mediano_pct": round(spread, 4),
                          "n_spread": len(sp), "acierto_necesario_pct": round((0.5 + spread / (2 * media)) * 100, 2)})
    os.makedirs(OUT, exist_ok=True)
    res = pd.DataFrame(filas)
    res.to_csv(os.path.join(OUT, "coste_etf.csv"), index=False)
    print(res.to_string(index=False))


if __name__ == "__main__":
    main()
