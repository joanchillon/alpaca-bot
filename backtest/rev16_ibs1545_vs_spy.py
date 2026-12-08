"""Apéndice A-IEXSIP para la revisión del 16 dic (encargo del Validador, 8 dic). DESCRIPTIVO, semi-visto: NO suma a N.

¿IBS tal como lo ejecuta el bot (señal a las 15:45, fill en la subasta de cierre) bate a SPY comprado y mantenido
escalado al mismo riesgo? 2020-01-02 a 2026-11-30, costes 5 y 10 pb por lado.
  - Señal: posición del último cierre en el rango del día con barras SIP de 5 min de 9:30 a 15:45 (las que terminan
    a las 15:45 o antes), como server/ibs.py (IBS_SIGNAL = SPY). Sin decisión (se mantiene) si hay < 60 barras o el
    día cierra a las 13:00 (< 70 barras SIP de 5 min en el día). La paridad IEX-SIP pasó (run 48148656813): basta SIP.
  - Regla: sin posición y < 0,2 -> compra IVV (IBS_BUY) al cierre; con posición y > 0,8 -> vende al cierre (órdenes cls).
  - Rendimiento: pos_{t-1} * r_IVV_t + (1 - pos_{t-1}) * rf_t - |pos_t - pos_{t-1}| * coste. Efectivo en BIL (rf = BIL).
    Sensibilidad: efectivo sin rendimiento (rf_efectivo = 0; el ajuste frente a SPY sigue usando BIL).
  - Comparación: d = (r_IBS - rf) - k (r_SPY - rf), k = vol del exceso de IBS / vol del exceso de SPY (periodo
    entero, ex post); alfa anual = media(d) * 252, t Newey-West con 5 retardos. SPY B&H sin costes.
  - Referencia (misma tabla): la señal al cierre (barra diaria SIP), como en los backtests; y por año.
  - Canario de fuga: la señal de MAÑANA (desplazada) debe dar |t| > 5 (absurdo); si no, el pipeline está mal.
    Smoke con barras sintéticas: canario t = -18,7; señal real t = -1,0 (ruido).
Barras pedidas aparte de la caché (sin data.py, no le afecta AUD-A-D2), adjustment=all, sin claves de trading.
v2 (BUG-A2): medias sesiones excluidas por calendario, no por número de barras.
Salida: results/rev16/ibs1545_vs_spy_<run>.json y .md.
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

SIG, BUY, CASH, BENCH = "SPY", "IVV", "BIL", "SPY"
START, END = "2020-01-02", "2026-12-01"
ET = "America/New_York"
COSTS = (0.0005, 0.0010)
# Sesiones de NYSE con cierre a las 13:00 ET (calendario de la bolsa). Las barras SIP traen horas extendidas, así que
# contar barras NO las detecta (BUG-A2: la versión anterior excluía 0 días).
HALF_DAYS = pd.to_datetime(["2020-11-27", "2020-12-24", "2021-11-26", "2022-11-25", "2023-07-03", "2023-11-24",
                            "2024-07-03", "2024-11-29", "2024-12-24", "2025-07-03", "2025-11-28", "2025-12-24",
                            "2026-11-27"])
LAGS = 5


def frame(rows):
    if not rows:
        return pd.DataFrame(columns=["h", "l", "c"], dtype="float64")
    df = pd.DataFrame(rows).set_index("t").sort_index()
    df = df[~df.index.duplicated(keep="last")]
    df.index = pd.DatetimeIndex(df.index).tz_convert(ET).tz_localize(None)
    return df[["h", "l", "c"]].astype("float64")


def fetch(api, syms, tf):
    out = {}
    s = datetime.fromisoformat(START).replace(tzinfo=timezone.utc)
    e = datetime.fromisoformat(END).replace(tzinfo=timezone.utc)
    for y in range(s.year, e.year + 1):
        a, b = max(s, datetime(y, 1, 1, tzinfo=timezone.utc)), min(e, datetime(y + 1, 1, 1, tzinfo=timezone.utc))
        raw = api.stock_bars(syms, tf, a, b, feed="sip")
        for sym in syms:
            out.setdefault(sym, []).extend(raw.get(sym, []))
        print(f"  sip {tf} {y}: " + ", ".join(f"{k} {len(raw.get(k, []))}" for k in syms), flush=True)
    return {k: frame(v) for k, v in out.items()}


def pos_1545(df):
    m = df.index.hour * 60 + df.index.minute
    x = df[(m >= 570) & (m + 5 <= 945)]
    g = x.groupby(x.index.normalize())
    hi, lo, last, n = g["h"].max(), g["l"].min(), g["c"].last(), g["c"].size()
    return ((last - lo) / (hi - lo)).where(hi > lo), n


def state(sig, lo=0.2, hi=0.8):
    p, out = 0, []
    for v in sig.to_numpy():
        if not np.isnan(v):
            if p == 0 and v < lo:
                p = 1
            elif p == 1 and v > hi:
                p = 0
        out.append(p)
    return pd.Series(out, index=sig.index, dtype="float64")


def strat(pos, r_buy, rf_cash, cost):
    held = pos.shift().fillna(0.0)
    return held * r_buy + (1 - held) * rf_cash - pos.diff().abs().fillna(pos.iloc[0]) * cost


def nw_t(x, lags=LAGS):
    x = np.asarray(x, float)
    x = x[~np.isnan(x)]
    n, e = len(x), x - x.mean()
    v = e @ e / n
    for L in range(1, lags + 1):
        v += 2 * (1 - L / (lags + 1)) * (e[L:] @ e[:-L]) / n
    return float(x.mean() / math.sqrt(v / n)) if v > 0 else float("nan")


def stats(r, rf):
    ex = r - rf
    eq = (1 + r).cumprod()
    return {"cagr": float(eq.iloc[-1] ** (252 / len(r)) - 1), "exceso_anual": float(ex.mean() * 252),
            "vol": float(r.std() * math.sqrt(252)),
            "sharpe": float(ex.mean() / ex.std() * math.sqrt(252)) if ex.std() > 0 else float("nan"),
            "caida_max": float((eq / eq.cummax() - 1).min())}


def vs_spy(r, spy, rf):
    ex, sx = r - rf, spy - rf
    k = float(ex.std() / sx.std())
    d = ex - k * sx
    return {"k": k, "alfa_anual": float(d.mean() * 252), "t_nw5": nw_t(d.values), "dias": int(len(d)),
            "beta_ols": float(np.cov(ex, sx)[0, 1] / sx.var())}


def main():
    run = os.environ.get("GITHUB_RUN_ID", "local")
    sha = os.environ.get("GITHUB_SHA", "")
    api = Alpaca(feed="sip")
    t0 = time.time()
    m5 = fetch(api, [SIG], "5Min")[SIG]
    dd = fetch(api, sorted({SIG, BUY, CASH, BENCH}), "1Day")
    for d in dd.values():
        d.index = d.index.normalize()
    days = dd[SIG].index.intersection(dd[BUY].index).intersection(dd[CASH].index)
    c = {k: dd[k]["c"].reindex(days) for k in dd}
    r_buy, r_spy, rf = c[BUY].pct_change(), c[BENCH].pct_change(), c[CASH].pct_change()
    ps, ns = pos_1545(m5)
    full = m5.groupby(m5.index.normalize()).size().reindex(days).fillna(0)
    corto = pd.Series(days.isin(HALF_DAYS), index=days) | (full < 70)
    ps, ns = ps.reindex(days), ns.reindex(days).fillna(0)
    sig1545 = ps.where((ns >= 60) & ~corto)
    d0 = dd[SIG].reindex(days)
    sigC = ((d0["c"] - d0["l"]) / (d0["h"] - d0["l"])).where(d0["h"] > d0["l"]).where(~corto)
    senales = {"IBS_1545_SIP (bot)": sig1545, "IBS_cierre (referencia)": sigC,
               "CANARIO_senal_de_manana (debe dar |t| > 5)": sig1545.shift(-1)}
    ok = r_buy.notna() & r_spy.notna() & rf.notna()
    idx = days[ok.to_numpy()]
    res = {"tipo": "DESCRIPTIVO semi-visto (apéndice A-IEXSIP para el 16 dic; NO suma a N)", "run": run, "git_sha": sha,
           "script_sha256": hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest(),
           "periodo": [str(idx[0].date()), str(idx[-1].date())], "sesiones": int(len(idx)),
           "cobertura": {"dias_cortos_o_incompletos": int(corto.sum()),
                         "dias_sin_decision_<60_barras": int(((ns < 60) & ~corto).sum()),
                         "barras_5min_medianas_antes_1545": float(ns[~corto].median())},
           "SPY_BH": stats(r_spy[idx], rf[idx]), "BIL": stats(rf[idx], rf[idx]), "senales": {}}
    md = ["# Apéndice A-IEXSIP: IBS decidido a las 15:45 frente a SPY al mismo riesgo (2020–2026)", "",
          f"Run {run}, SHA {sha}. **DESCRIPTIVO, semi-visto, no suma a N.** Señal SPY (SIP 5 min, 15:45), compra IVV "
          f"en la subasta de cierre, efectivo en BIL. Periodo {res['periodo'][0]} a {res['periodo'][1]} "
          f"({len(idx)} sesiones).", "",
          "| señal | coste | efectivo | CAGR | Sharpe | caída máx | días invertido | operaciones | k | alfa/año vs SPY mismo riesgo | t NW(5) |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    spy = res["SPY_BH"]
    md.insert(4, f"SPY B&H: CAGR {spy['cagr']:.2%}, Sharpe {spy['sharpe']:.2f}, caída máx {spy['caida_max']:.1%}. "
                 f"Cobertura: {res['cobertura']}.")
    md.insert(5, "")
    for name, sg in senales.items():
        pos = state(sg)
        out = {"dias_invertido": float(pos.shift().fillna(0)[idx].mean()), "operaciones": int((pos.diff() == 1).sum())}
        for k in COSTS:
            for cash_name, rc in (("BIL", rf), ("sin_rendimiento", rf * 0.0)):
                r = strat(pos, r_buy, rc, k)[idx]
                st, vs = stats(r, rf[idx]), vs_spy(r, r_spy[idx], rf[idx])
                key = f"{int(k * 1e4)}pb_efectivo_{cash_name}"
                out[key] = {**st, **vs}
                md.append(f"| {name} | {int(k * 1e4)} pb | {cash_name} | {st['cagr']:.2%} | {st['sharpe']:.2f} | "
                          f"{st['caida_max']:.1%} | {out['dias_invertido']:.0%} | {out['operaciones']} | {vs['k']:.2f} | "
                          f"{vs['alfa_anual']:+.2%} | {vs['t_nw5']:.2f} |")
                if cash_name == "BIL":
                    d = (r - rf[idx]) - vs["k"] * (r_spy[idx] - rf[idx])
                    out[key]["alfa_por_ano"] = {str(y): float(g.mean() * 252) for y, g in d.groupby(d.index.year)}
        res["senales"][name] = out
    md += ["", "Alfa por año (5 pb, efectivo BIL, k del periodo entero):", "", "| año | " +
           " | ".join(senales) + " |", "|---|" + "---|" * len(senales)]
    yrs = sorted(res["senales"]["IBS_1545_SIP (bot)"]["5pb_efectivo_BIL"]["alfa_por_ano"])
    for y in yrs:
        md.append(f"| {y} | " + " | ".join(f"{res['senales'][n]['5pb_efectivo_BIL']['alfa_por_ano'].get(y, float('nan')):+.2%}"
                                          for n in senales) + " |")
    res["segundos"] = round(time.time() - t0)
    os.makedirs("results/rev16", exist_ok=True)
    p = f"results/rev16/ibs1545_vs_spy_{run}"
    json.dump(res, open(p + ".json", "w", encoding="utf-8"), indent=1, ensure_ascii=False, default=str)
    open(p + ".md", "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
