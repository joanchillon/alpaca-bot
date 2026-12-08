"""A-IEXSIP (paridad, no es una hipótesis: no sube N). Investigador F §3 P1; entregable A, D1.

¿Cuántas decisiones de IBS (y del overnight) salen distintas con la cinta IEX (lo que ve server/ibs.py) que con SIP
(lo que usa backtest/lab9b.py)? Para SPY, QQQ e IWM, de 2020-01-02 a 2026-11-30 (registro
research/registro/alpaca-2026-12-08-iexsip.md, aceptado con los cambios del Validador):
  - pos_IEX y pos_SIP: posición del último cierre en el rango del día con barras de 5 min de 9:30 a 15:45 (las barras
    cuyo fin es <= 15:45, como server/ibs.py), misma fórmula (range_position);
  - pos_cierre: (C - L) / (H - L) de la barra diaria SIP (lo que usan los backtests al cierre).
Cuenta: días con señal distinta (entrada < 0,2, salida > 0,8, overnight < 0,25); decisiones distintas de la máquina
de estados de IBS (comprar/vender/nada), cada una con su propia posición; días en los que el servidor no decidiría
(< 60 barras IEX antes de las 15:45, igual que server/ibs.py). Días con cierre a las 13:00: fuera y contados.
PARIDAD (criterio fijado antes): coincidencia de entradas IEX 15:45 frente a SIP 15:45 = días con señal < 0,2 en las
dos / días con señal en alguna, >= 0,90. Lo del cierre solo se informa. Rendimiento DESCRIPTIVO (semi-visto) de IBS
con cada señal, 5 y 10 pb: fill principal al cierre (server/ibs.py manda órdenes "cls", subasta de cierre) y
sensibilidad con fill al cierre de la barra SIP 15:45-15:50. Barras pedidas aparte de la caché (sin data.py), adjustment=all, sin claves de trading.
Salida: results/rev16/paridad_ibs_<run>.json y .md.
"""
import hashlib
import json
import math
import os
import sys
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from alpaca_api import Alpaca  # noqa: E402

SYMS = ["SPY", "QQQ", "IWM"]
START, END = "2020-01-02", "2026-12-01"
PARIDAD_MIN = 0.90
ET = "America/New_York"
COSTS = (0.0005, 0.0010)
# Sesiones de NYSE con cierre a las 13:00 ET (calendario de la bolsa). Las barras SIP traen horas extendidas, así que
# contar barras NO las detecta (BUG-A2: la versión anterior excluía 0 días).
HALF_DAYS = pd.to_datetime(["2020-11-27", "2020-12-24", "2021-11-26", "2022-11-25", "2023-07-03", "2023-11-24",
                            "2024-07-03", "2024-11-29", "2024-12-24", "2025-07-03", "2025-11-28", "2025-12-24",
                            "2026-11-27"])


def frame(rows):
    if not rows:
        return pd.DataFrame(columns=["h", "l", "c"], dtype="float64")
    df = pd.DataFrame(rows).set_index("t").sort_index()
    df = df[~df.index.duplicated(keep="last")]
    df.index = pd.DatetimeIndex(df.index).tz_convert(ET).tz_localize(None)
    return df[["h", "l", "c"]].astype("float64")


def fetch(api, feed, tf):
    out = {}
    s = datetime.fromisoformat(START).replace(tzinfo=timezone.utc)
    e = datetime.fromisoformat(END).replace(tzinfo=timezone.utc)
    for y in range(s.year, e.year + 1):                       # por años, para no tener respuestas enormes
        a, b = max(s, datetime(y, 1, 1, tzinfo=timezone.utc)), min(e, datetime(y + 1, 1, 1, tzinfo=timezone.utc))
        raw = api.stock_bars(SYMS, tf, a, b, feed=feed)
        for sym in SYMS:
            out.setdefault(sym, []).extend(raw.get(sym, []))
        print(f"  {feed} {tf} {y}: " + ", ".join(f"{k} {len(raw.get(k, []))}" for k in SYMS), flush=True)
    return {k: frame(v) for k, v in out.items()}


def pos_1545(df):
    m = df.index.hour * 60 + df.index.minute
    x = df[(m >= 570) & (m + 5 <= 945)]
    g = x.groupby(x.index.normalize())
    hi, lo, last, n = g["h"].max(), g["l"].min(), g["c"].last(), g["c"].size()
    pos = ((last - lo) / (hi - lo)).where(hi > lo)
    return pos, n


def state(sig, lo=0.2, hi=0.8):
    """Máquina de estados de IBS. sig con NaN = ese día no se decide (se mantiene). Devuelve posición y acción."""
    p, pos, act = 0, [], []
    for v in sig.to_numpy():
        a = ""
        if not np.isnan(v):
            if p == 0 and v < lo:
                p, a = 1, "compra"
            elif p == 1 and v > hi:
                p, a = 0, "venta"
        pos.append(p)
        act.append(a)
    return pd.Series(pos, index=sig.index), pd.Series(act, index=sig.index)


def perf(pos, c, f, cost):
    """Log-rendimiento diario: posición decidida en t y ejecutada al precio f_t; se marca al cierre c_t.
    Con f = c (fill al cierre) es el close-to-close de siempre."""
    p0 = pos.shift().fillna(0)
    lr = p0 * np.log(f / c.shift()) + pos * np.log(c / f)
    rr = np.expm1(lr.fillna(0.0)) - pos.diff().abs().fillna(0) * cost
    eq = (1 + rr).cumprod()
    return {"rend_anual": float(eq.iloc[-1] ** (252 / len(rr)) - 1),
            "sharpe": float(rr.mean() / rr.std() * math.sqrt(252)) if rr.std() > 0 else float("nan"),
            "dias_invertido": float(p0.mean()), "operaciones": int((pos.diff() == 1).sum())}


def cmp(a, b, th, below):
    x, y = (a < th, b < th) if below else (a > th, b > th)
    ok = a.notna() & b.notna()
    x, y = x[ok], y[ok]
    return {"dias": int(ok.sum()), "senal_A": int(x.sum()), "senal_B": int(y.sum()), "ambas": int((x & y).sum()),
            "solo_A": int((x & ~y).sum()), "solo_B": int((~x & y).sum()),
            "frac_distinta_sobre_union": float(((x ^ y).sum()) / max(1, (x | y).sum()))}


def main():
    run = os.environ.get("GITHUB_RUN_ID", "local")
    sha = os.environ.get("GITHUB_SHA", "")
    api = Alpaca(feed="sip")
    t0 = time.time()
    iex5, sip5 = fetch(api, "iex", "5Min"), fetch(api, "sip", "5Min")
    sipd = fetch(api, "sip", "1Day")
    res = {"tipo": "PARIDAD (no es backtest de una idea; no sube N)", "encargo": "A-IEXSIP", "run": run,
           "git_sha": sha, "script_sha256": hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest(),
           "periodo_pedido": [START, END], "simbolos": {}}
    md = ["# A-IEXSIP: paridad de la señal de IBS, IEX frente a SIP (15:45) y frente al cierre", "",
          f"Run {run}, SHA {sha}. Tipo: PARIDAD. Periodo pedido {START} a {END}.", ""]
    for s in SYMS:
        d = sipd[s].copy()
        d.index = d.index.normalize()
        days = d.index
        pi, ni = pos_1545(iex5[s])
        ps, ns = pos_1545(sip5[s])
        full = sip5[s].groupby(sip5[s].index.normalize()).size().reindex(days).fillna(0)
        corto = pd.Series(days.isin(HALF_DAYS), index=days) | (full < 70)  #                                            # cierre a las 13:00 (o día incompleto)
        pc = ((d["c"] - d["l"]) / (d["h"] - d["l"])).where(d["h"] > d["l"])
        pi, ps, ni, ns = pi.reindex(days), ps.reindex(days), ni.reindex(days).fillna(0), ns.reindex(days).fillna(0)
        m5 = sip5[s].index.hour * 60 + sip5[s].index.minute
        b50 = sip5[s][m5 == 945]["c"]                                  # barra 15:45-15:50: su cierre
        b50.index = b50.index.normalize()
        f1550 = b50.reindex(days).fillna(d["c"])                       # sin barra (día corto): al cierre
        sin1550 = int(b50.reindex(days).isna().sum())
        srv_iex = pi.where((ni >= 60) & ~corto)                    # lo que decidiría el servidor
        srv_sip = ps.where((ns >= 60) & ~corto)
        cob = {"sesiones_SIP_diario": int(len(days)), "primera": str(days[0].date()), "ultima": str(days[-1].date()),
               "dias_cortos_o_incompletos": int(corto.sum()),
               "dias_con_IEX_<60_barras_(servidor_no_decide)": int(((ni < 60) & ~corto).sum()),
               "dias_con_SIP_<60_barras": int(((ns < 60) & ~corto).sum()),
               "barras_IEX_medianas_antes_1545": float(ni[~corto].median()),
               "barras_SIP_medianas_antes_1545": float(ns[~corto].median()),
               "primer_dia_con_IEX": str(iex5[s].index.min()) if len(iex5[s]) else None,
               "dias_sin_barra_1545_SIP_(fill_1550_al_cierre)": sin1550}
        both = srv_iex.notna() & srv_sip.notna()
        a, b = srv_iex[both], srv_sip[both]
        posI, actI = state(srv_iex)
        posS, actS = state(srv_sip)
        posC, actC = state(pc.where(~corto))
        dif_IS = (actI != actS)
        r = {"cobertura": cob,
             "pos_IEX_vs_SIP": {"dias": int(both.sum()), "corr": float(np.corrcoef(a, b)[0, 1]),
                                "dif_abs_media": float((a - b).abs().mean()),
                                "dif_abs_p95": float((a - b).abs().quantile(0.95))},
             "entrada_<0.2_IEX_vs_SIP": cmp(srv_iex, srv_sip, 0.2, True),
             "salida_>0.8_IEX_vs_SIP": cmp(srv_iex, srv_sip, 0.8, False),
             "overnight_<0.25_IEX_vs_SIP": cmp(srv_iex, srv_sip, 0.25, True),
             "entrada_<0.2_SIP1545_vs_cierre": cmp(srv_sip, pc, 0.2, True),
             "salida_>0.8_SIP1545_vs_cierre": cmp(srv_sip, pc, 0.8, False),
             "decisiones_IBS": {"compras_IEX": int((actI == "compra").sum()), "compras_SIP": int((actS == "compra").sum()),
                                "ventas_IEX": int((actI == "venta").sum()), "ventas_SIP": int((actS == "venta").sum()),
                                "dias_con_accion_distinta_IEX_vs_SIP": int(dif_IS.sum()),
                                "dias_con_posicion_distinta_IEX_vs_SIP": int((posI != posS).sum()),
                                "dias_con_posicion_distinta_SIP1545_vs_cierre": int((posS != posC).sum())},
             "rendimiento_DESCRIPTIVO_semivisto": {
                 f"{fill}_{int(k * 1e4)}pb": {"IEX_1545": perf(posI, d["c"], fp, k), "SIP_1545": perf(posS, d["c"], fp, k),
                                              "SIP_cierre": perf(posC, d["c"], d["c"], k)}
                 for fill, fp in (("fill_cierre", d["c"]), ("fill_1550", f1550)) for k in COSTS}}
        ent = r["entrada_<0.2_IEX_vs_SIP"]
        coinc = ent["ambas"] / max(1, ent["ambas"] + ent["solo_A"] + ent["solo_B"])
        r["PARIDAD"] = {"coincidencia_entradas_IEX_SIP": float(coinc), "umbral": PARIDAD_MIN, "PASA": bool(coinc >= PARIDAD_MIN)}
        res["simbolos"][s] = r
        md += [f"## {s}", "", "```", json.dumps(r, indent=1, ensure_ascii=False), "```", ""]
    res["segundos"] = round(time.time() - t0)
    os.makedirs("results/rev16", exist_ok=True)
    p = f"results/rev16/paridad_ibs_{run}"
    json.dump(res, open(p + ".json", "w", encoding="utf-8"), indent=1, ensure_ascii=False, default=str)
    open(p + ".md", "w", encoding="utf-8").write("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
