"""
A-ORB, puerta de supervivencia (decisión del Validador, 8 dic): ANTES de calcular nada, se mide qué parte de las
empresas que salieron del S&P 500/400/600 entre 2016-01 y 2026-11 (quiebra, compra/fusión o baja; NO los traspasos
entre índices) tiene datos SIP en Alpaca hasta su salida.

Lista externa: backtest/ref/sp_bajas_2016_2026.csv (fuente pública, sin elegir a mano; sha256 en el LOG antes del run).
Elegibles: precio mediano > 5 $ y volumen medio > 1M en las 252 sesiones previas a la salida (con las diarias de
Alpaca; una baja SIN diarias no puede filtrarse y cuenta como NO cubierta: conservador, declarado).
Cubierta = diarias SIP con la última barra ≥ 5 sesiones antes de la salida Y barras de 5 min en alguna de esas
últimas 5 sesiones. Puerta: cubiertas / (elegibles + sin diarias) ≥ 90%.
Si la puerta no pasa, el run 2 corre pero queda "con sesgo de supervivencia", como mucho informativo, sin OOS.
Solo fechas y recuentos: ningún precio ni rendimiento sale de aquí.
"""
import hashlib
import os

import numpy as np
import pandas as pd

import rev16_orb_datos as OD

HERE = os.path.dirname(os.path.abspath(__file__))
LISTA = os.path.join(HERE, "ref", "sp_bajas_2016_2026.csv")
PUERTA, VENTANA, MIN_PX, MIN_VOL = 0.90, 5, 5.0, 1e6

MOTIVOS = (("quiebra", ("quiebra", "bankrupt", "chapter 11", "chapter 7", "liquidat")),
           ("compra/fusión", ("compra", "fusión", "fusion", "acqui", "merger", "merged", "bought", "take private",
                              "taken private", "buyout", "spun", "spin")),
           ("baja", ("baja", "delist", "deregist")))
TRASPASO = ("traspaso", "moved to", "move to", "transfer", "market cap", "market capitalization", "rebalanc",
            "promoted", "demoted", "migrat", "index change")


def motivo(txt):
    t = str(txt).lower()
    if any(w in t for w in TRASPASO):
        return None
    for nombre, words in MOTIVOS:
        if any(w in t for w in words):
            return nombre
    return "otro/no indicado"


def sha_file(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def cinco_min(A, s, d0, d1):
    """¿Hay barras de 5 min SIP de s entre d0 y d1 (yyyymmdd, ambos incluidos)? Devuelve el set de días con barras."""
    dias = set()

    def on_page(bars):
        for _, b in bars.items():
            for x in b:
                dias.add(int(x["t"][:10].replace("-", "")))
    a = f"{str(d0)[:4]}-{str(d0)[4:6]}-{str(d0)[6:]}T00:00:00Z"
    e = pd.Timestamp(str(d1)) + pd.Timedelta(days=1)
    OD._get_safe(A, [s], {"timeframe": "5Min", "start": a, "end": e.strftime("%Y-%m-%dT00:00:00Z"),
                          "limit": 10000, "feed": "sip", "adjustment": "raw"}, on_page)
    return dias


def cobertura(A=None, lista=LISTA):
    A = A or OD.api()
    if not os.path.exists(lista):
        return {"pasa_puerta": False, "error": f"falta la lista externa {os.path.basename(lista)}"}
    df = pd.read_csv(lista, comment="#")
    df.columns = [c.strip().lower() for c in df.columns]
    df["fecha"] = pd.to_datetime(df["fecha_salida"], errors="coerce")
    df["motivo_n"] = df["motivo"].map(motivo)
    base = len(df)
    df = df[df["fecha"].notna() & (df["fecha"] >= "2016-01-01") & (df["fecha"] <= "2026-11-30")]
    tras = int(df["motivo_n"].isna().sum())
    df = df[df["motivo_n"].notna()].copy()
    df["ticker"] = df["ticker"].astype(str).str.strip().str.upper().str.replace("-", ".", regex=False)
    df = df.drop_duplicates(["ticker", "fecha"])
    cal = OD.calendar()
    faltan = sorted({s for s in df["ticker"] if not os.path.exists(OD.path("day", "raw", s + ".npz"))})
    if faltan:
        OD.daily_all(A, faltan)
    filas = []
    for r in df.itertuples():
        E = int(r.fecha.strftime("%Y%m%d"))
        i = int(np.searchsorted(cal, E))                     # primera sesión ≥ salida
        lim = int(cal[max(i - VENTANA, 0)])                  # la última barra tiene que llegar al menos aquí
        z = OD.load_day("raw", r.ticker) if os.path.exists(OD.path("day", "raw", r.ticker + ".npz")) else None
        d = z["d"] if z is not None else np.array([], np.int32)
        antes = (d < E) & (d >= int(cal[max(i - 252, 0)]))
        st = {"ticker": r.ticker, "indice": getattr(r, "indice", ""), "salida": E, "anio": E // 10000,
              "motivo": r.motivo_n, "con_diarias": bool(antes.any())}
        if not antes.any():
            st.update(elegible=None, diarias_ok=False, cinco_ok=False)
        else:
            px, vol = z["c"][antes], z["v"][antes]
            st["elegible"] = bool(np.median(px) > MIN_PX and np.mean(vol) > MIN_VOL)
            last = int(d[antes].max()) if (d < E).any() else 0
            st["diarias_ok"] = bool(last >= lim)
            st["cinco_ok"] = False
            if st["elegible"] and st["diarias_ok"]:
                OD.check_time()
                dias = cinco_min(A, r.ticker, lim, int(cal[min(i, len(cal) - 1)]))
                st["cinco_ok"] = any(lim <= x < E or (x == E) for x in dias)
        filas.append(st)
    t = pd.DataFrame(filas)
    cuenta = t[(t["elegible"] == True) | (~t["con_diarias"])].copy()          # noqa: E712
    cuenta["cubierta"] = cuenta["diarias_ok"] & cuenta["cinco_ok"]

    def tabla(col):
        g = cuenta.groupby(col)
        return {str(k): {"n": int(len(x)), "cubiertas": int(x["cubierta"].sum()), "sin_diarias": int((~x["con_diarias"]).sum()),
                         "diarias_ok": int(x["diarias_ok"].sum()), "cinco_ok": int(x["cinco_ok"].sum()),
                         "frac": float(x["cubierta"].mean()) if len(x) else None} for k, x in g}
    frac = float(cuenta["cubierta"].mean()) if len(cuenta) else 0.0
    return {"lista": os.path.basename(lista), "lista_sha256": sha_file(lista), "filas_lista": base,
            "traspasos_excluidos": tras, "bajas_en_periodo": int(len(t)),
            "no_elegibles_por_filtro": int((t["elegible"] == False).sum()),  # noqa: E712
            "cuentan": int(len(cuenta)), "cubiertas": int(cuenta["cubierta"].sum()), "cobertura": frac,
            "cobertura_si_se_excluyen_sin_diarias": float(cuenta.loc[cuenta["con_diarias"], "cubierta"].mean())
            if cuenta["con_diarias"].any() else None,
            "por_anio": tabla("anio"), "por_motivo": tabla("motivo"),
            "no_cubiertas": cuenta.loc[~cuenta["cubierta"], ["ticker", "salida", "motivo", "con_diarias", "diarias_ok",
                                                              "cinco_ok"]].to_dict("records"),
            "puerta": PUERTA, "pasa_puerta": bool(frac >= PUERTA)}
