"""EXPLORACION (no resultado). A-REV10: las 10 peores del S&P 500 del dia, vendidas al cierre siguiente. SOLO 2016-01-04..2018-10-31.
Declarado en EXPLORACION.md antes de mirar. M=4: {todos, VIX > mediana 252 d} x {cierre D -> cierre D+1, apertura D+1 -> cierre D+1}.
Control: 10 del medio. Filtro principal: volumen del dia > 3x media 20 d; descriptivo: 8-K 2.02 de la SEC. Canario: ordenar por D+1. Solo agregados."""
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from alpaca_api import Alpaca  # noqa: E402
from lab4 import sp500_members  # noqa: E402
from rev16_momo import sha  # noqa: E402
from t2_matriz_acciones import marco  # noqa: E402
from t2_tug import barras, malos  # noqa: E402

INI, FIN = pd.Timestamp("2016-01-04"), pd.Timestamp("2018-10-31")
DEST = os.path.join(os.path.dirname(HERE), "results", "t2_rev10")
N = 10


def sec_resultados(cal, syms):
    """T x N: 8-K 2.02 aceptado en (D-1 16:00, D 16:00] hora de NY."""
    e = pd.read_csv(os.path.join(HERE, "ref", "earn_8k202_2016_2018.csv"))
    t = pd.to_datetime(e["accepted_utc"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    cierres = (cal + pd.Timedelta(hours=16)).to_numpy()
    col = {s: j for j, s in enumerate(syms)}
    m = np.zeros((len(cal), len(syms)), bool)
    for s, x in zip(e["symbol"], t.to_numpy()):
        i = int(np.searchsorted(cierres, x))
        if s in col and i < len(cal):
            m[i, col[s]] = True
    return m


def resumen(d):
    """d: DataFrame diario con columnas bruto, control, spy."""
    d = d.dropna()
    if len(d) < 20:
        return {"dias": int(len(d))}
    out = {}
    grandes = d["bruto"].abs().nlargest(5).index
    for nombre, y in (("todo", d), ("sin_5_dias_mayores", d.drop(grandes)), ("2016", d.loc["2016"]), ("2017", d.loc["2017"]), ("2018", d.loc["2018"])):
        if len(y) < 20:
            continue
        t = lambda x: float(x.mean() / x.std() * len(x) ** .5) if x.std() else 0.0
        out[nombre] = {"dias": int(len(y)), "bruto_pb": float(y["bruto"].mean() * 1e4), "neto_10pb_pb": float(y["bruto"].mean() * 1e4 - 10),
                       "neto_20pb_pb": float(y["bruto"].mean() * 1e4 - 20), "t_neto": t(y["bruto"] - 0.001), "control_pb": float(y["control"].mean() * 1e4),
                       "exceso_control_pb": float((y["bruto"] - y["control"]).mean() * 1e4), "t_control": t(y["bruto"] - y["control"]),
                       "exceso_spy_pb": float((y["bruto"] - y["spy"]).mean() * 1e4), "t_spy": t(y["bruto"] - y["spy"]), "sd_pct": float(y["bruto"].std() * 100)}
    return out


def main():
    api = Alpaca(feed="sip")
    sp = sp500_members(pd.bdate_range("2015-12-01", FIN))
    syms = sorted(set(sp.columns) | {"SPY"})
    diario = {}
    for i in range(0, len(syms), 20):
        for s, raw in barras(api, syms[i:i + 20], "1Day", "2015-12-01T00:00:00Z", "2018-10-31T23:59:00Z").items():
            x = marco(raw)
            x.index = x.index.normalize()
            diario[s] = x
    cal = diario["SPY"].index
    assert cal.max() <= FIN
    cols = [s for s in sp.columns if s in diario]
    p = {k: pd.DataFrame({s: diario[s][k] for s in cols}).reindex(cal) for k in ("o", "c", "v")}
    miembro = sp.reindex(cal, method="ffill").fillna(False)[cols].astype(bool).to_numpy()
    c, o, v = p["c"].to_numpy(), p["o"].to_numpy(), p["v"].to_numpy()
    ret = p["c"] / p["c"].shift(1) - 1
    R = ret.to_numpy()
    cc = np.full_like(c, np.nan)
    cc[:-1] = c[1:] / c[:-1] - 1                          # cierre D -> cierre D+1
    oc = np.full_like(c, np.nan)
    oc[:-1] = c[1:] / o[1:] - 1                           # apertura D+1 -> cierre D+1
    media = p["v"].shift(1).rolling(20, min_periods=10).mean().to_numpy()
    f_vol = ~(v > 3 * media)
    f_sec = ~sec_resultados(cal, cols)
    spy = diario["SPY"]
    spy_cc = (spy["c"].shift(-1) / spy["c"] - 1).to_numpy()
    spy_oc = (spy["c"] / spy["o"] - 1).shift(-1).to_numpy()
    vx = pd.read_csv(os.path.join(HERE, "ref", "vix_2015_2018.csv"), parse_dates=["date"]).set_index("date")["close"]
    alto = (vx > vx.rolling(252, min_periods=200).median()).reindex(cal).fillna(False).to_numpy()
    idx = np.flatnonzero((cal >= INI) & (np.arange(len(cal)) < len(cal) - 1))
    sin_dato = {"seleccion_sin_dia_siguiente": 0}

    def cartera(filtro, destino, canario=False):
        sel, ctl = np.full(len(cal), np.nan), np.full(len(cal), np.nan)
        for t in idx:
            ok = np.flatnonzero(miembro[t] & filtro[t] & ~np.isnan(R[t]))
            if len(ok) < 100:
                continue
            clave = -destino[t, ok] if canario else R[t, ok]
            clave = np.where(np.isnan(clave), np.inf, clave)
            orden = ok[np.argsort(clave, kind="stable")]
            medio = len(orden) // 2
            a, b = destino[t, orden[:N]], destino[t, orden[medio - N // 2: medio + N // 2]]
            sin_dato["seleccion_sin_dia_siguiente"] += int(np.isnan(a).sum())
            sel[t], ctl[t] = np.nanmean(a), np.nanmean(b)
        return sel, ctl

    sets = {}
    for filtro_n, filtro in (("vol", f_vol), ("sec", f_sec)):
        for tramo, destino, ref in (("cierre_cierre", cc, spy_cc), ("apertura_cierre", oc, spy_oc)):
            sel, ctl = cartera(filtro, destino)
            d = pd.DataFrame({"bruto": sel, "control": ctl, "spy": ref}, index=cal)
            sets[f"{filtro_n}_{tramo}_todos"] = resumen(d)
            sets[f"{filtro_n}_{tramo}_vix_alto"] = resumen(d[alto])
    sel, ctl = cartera(f_vol, cc, canario=True)
    sets["canario"] = resumen(pd.DataFrame({"bruto": sel, "control": ctl, "spy": spy_cc}, index=cal))
    mi = miembro[cal >= INI]
    out = {"tipo": "EXPLORACION A-REV10", "codigo_sha": sha(), "rango": [str(INI.date()), str(FIN.date())], "M": 4, "simbolos_pedidos": len(syms),
           "con_datos": len(diario), "rechazados": len(malos), "miembro_dias_sin_precio_pct": float(100 * np.isnan(c[cal >= INI])[mi].mean()),
           "miembros_sin_barras": int(len(sp.columns) - len(cols)), "dias_vix_alto": int(alto[idx].sum()), "dias": int(len(idx)), **sin_dato, "sets": sets}
    os.makedirs(DEST, exist_ok=True)
    json.dump(out, open(os.path.join(DEST, "resumen.json"), "w"), indent=1)
    print(json.dumps(out, indent=1), flush=True)


if __name__ == "__main__":
    main()
