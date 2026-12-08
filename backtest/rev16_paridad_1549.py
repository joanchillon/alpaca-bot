"""Paridad 15:49 (aceptada por el Validador el 8 dic, LOG 22:06Z). PARIDAD / DESCRIPTIVO: NO suma a N, no es edge.

¿Cuánto del hueco entre decidir IBS a las 15:45 y al cierre se recupera decidiendo a las 15:49? (Alpaca rechaza las
órdenes cls enviadas después de las 15:50 ET.) Solo tres horas, ya fijadas: 15:45, 15:49 y cierre. SPY como señal,
IVV al cierre, 2020-01-02 a 2026-11-30, 5 y 10 pb, como el apéndice (rev16_ibs1545_vs_spy.py, del que reutiliza
las funciones).
  - 15:45 con barras de 5 min (control) y con barras de 1 min; 15:49 con barras de 1 min (las que terminan <= 15:49).
  - SIP principal; sensibilidad con IEX de 1 min (lo que ve el bot) y días en que falta la barra 15:48 de IEX.
  - Decide solo si hay barras en >= 60 tramos de 5 min (como server/ibs.py) y no es media sesión.
Cambiar la hora del bot sería un cambio de producción (PR al Arquitecto y sí de Joan): este estudio no lo autoriza.
Salida: results/rev16/paridad_1549_<run>.json y .md.
"""
import hashlib
import json
import os
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

import rev16_ibs1545_vs_spy as A

FIN_1545, FIN_1549 = 15 * 60 + 45, 15 * 60 + 49


def fetch1(api, syms, tf, feed):
    """Por meses y quedándose solo con 9:30-16:00, para no guardar millones de barras de horario extendido."""
    parts = {s: [] for s in syms}
    for m in pd.date_range(A.START[:8] + "01", A.END, freq="MS", inclusive="left"):
        a = max(m, pd.Timestamp(A.START)).to_pydatetime().replace(tzinfo=timezone.utc)
        b = min(m + pd.offsets.MonthBegin(1), pd.Timestamp(A.END)).to_pydatetime().replace(tzinfo=timezone.utc)
        raw = api.stock_bars(syms, tf, a, b, feed=feed)
        for s in syms:
            df = A.frame(raw.get(s, []))
            if len(df):
                mm = df.index.hour * 60 + df.index.minute
                parts[s].append(df[(mm >= 570) & (mm < 960)])
        if m.month == 12:
            print(f"  {feed} {tf} hasta {m:%Y-%m}", flush=True)
    return {s: pd.concat(v).sort_index() for s, v in parts.items()}


def pos_at(df, cut, width):
    m = df.index.hour * 60 + df.index.minute
    x = df[m + width <= cut]
    day = x.index.normalize()
    g = x.groupby(day)
    hi, lo, last = g["h"].max(), g["l"].min(), g["c"].last()
    xm = x.index.hour * 60 + x.index.minute
    n5 = pd.Series((xm // 5).to_numpy(), index=day).groupby(level=0).nunique()
    return ((last - lo) / (hi - lo)).where(hi > lo), n5


def entries(a, b):
    ok = a.notna() & b.notna()
    x, y = a[ok] < 0.2, b[ok] < 0.2
    both, one = int((x & y).sum()), int((x | y).sum())
    return {"dias": int(ok.sum()), "ambas": both, "en_alguna": one, "coincidencia": both / max(1, one)}


def main():
    run = os.environ.get("GITHUB_RUN_ID", "local")
    sha = os.environ.get("GITHUB_SHA", "")
    api = A.Alpaca(feed="sip")
    t0 = time.time()
    sip1 = fetch1(api, [A.SIG], "1Min", "sip")[A.SIG]
    iex1 = fetch1(api, [A.SIG], "1Min", "iex")[A.SIG]
    sip5 = A.fetch(api, [A.SIG], "5Min")[A.SIG]
    dd = A.fetch(api, sorted({A.SIG, A.BUY, A.CASH, A.BENCH}), "1Day")
    for d in dd.values():
        d.index = d.index.normalize()
    days = dd[A.SIG].index.intersection(dd[A.BUY].index).intersection(dd[A.CASH].index)
    c = {k: dd[k]["c"].reindex(days) for k in dd}
    r_buy, r_spy, rf = c[A.BUY].pct_change(), c[A.BENCH].pct_change(), c[A.CASH].pct_change()
    half = pd.Series(days.isin(A.HALF_DAYS), index=days)

    def signal(df, cut, width):
        p, n = pos_at(df, cut, width)
        return p.reindex(days).where((n.reindex(days).fillna(0) >= 60) & ~half)

    d0 = dd[A.SIG].reindex(days)
    sigC = ((d0["c"] - d0["l"]) / (d0["h"] - d0["l"])).where(d0["h"] > d0["l"]).where(~half)
    S = {"SIP_5min_1545 (control)": signal(sip5, FIN_1545, 5), "SIP_1min_1545": signal(sip1, FIN_1545, 1),
         "SIP_1min_1549": signal(sip1, FIN_1549, 1), "IEX_1min_1545": signal(iex1, FIN_1545, 1),
         "IEX_1min_1549": signal(iex1, FIN_1549, 1), "cierre": sigC}
    S["CANARIO_senal_de_manana"] = S["SIP_1min_1549"].shift(-1)
    ok = r_buy.notna() & r_spy.notna() & rf.notna()
    idx = days[ok.to_numpy()]
    mins = iex1.index[(iex1.index.hour == 15) & (iex1.index.minute == 48)].normalize()
    res = {"tipo": "PARIDAD / DESCRIPTIVO (no suma a N, no es edge)", "run": run, "git_sha": sha,
           "script_sha256": hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest(),
           "periodo": [str(idx[0].date()), str(idx[-1].date())], "sesiones": int(len(idx)),
           "cobertura": {"medias_sesiones": int(half.sum()),
                         "dias_sin_barra_IEX_1548": int((~days.isin(mins) & ~half.to_numpy()).sum()),
                         "dias_sin_decision": {k: int((v.isna() & ~half)[idx].sum()) for k, v in S.items()}},
           "entradas": {}, "senales": {}}
    for k in ("SIP_1min_1545", "SIP_1min_1549", "IEX_1min_1545", "IEX_1min_1549"):
        res["entradas"][k + " vs cierre"] = entries(S[k], sigC)
    res["entradas"]["control 1min vs 5min (15:45)"] = entries(S["SIP_1min_1545"], S["SIP_5min_1545 (control)"])
    md = ["# Paridad 15:49: IBS decidido a las 15:45, 15:49 y al cierre (2020–2026)", "",
          f"Run {run}, SHA {sha}. **PARIDAD / DESCRIPTIVO, no suma a N.** k de cada señal = ratio de vol del exceso en "
          f"el periodo entero (escalado ex post, solo informativo). {res['periodo'][0]} a {res['periodo'][1]}, "
          f"{len(idx)} sesiones.", "", f"Cobertura: {res['cobertura']}", "",
          "| señal | coste | CAGR | Sharpe | caída máx | k | alfa/año vs SPY mismo riesgo | t NW(5) |",
          "|---|---|---|---|---|---|---|---|"]
    for name, sg in S.items():
        pos = A.state(sg)
        out = {"operaciones": int((pos.diff() == 1).sum()), "dias_invertido": float(pos.shift().fillna(0)[idx].mean())}
        for k in A.COSTS:
            r = A.strat(pos, r_buy, rf, k)[idx]
            st, vs = A.stats(r, rf[idx]), A.vs_spy(r, r_spy[idx], rf[idx])
            out[f"{int(k * 1e4)}pb"] = {**st, **vs}
            md.append(f"| {name} | {int(k * 1e4)} pb | {st['cagr']:.2%} | {st['sharpe']:.2f} | {st['caida_max']:.1%} | "
                      f"{vs['k']:.2f} | {vs['alfa_anual']:+.2%} | {vs['t_nw5']:.2f} |")
        res["senales"][name] = out
    md += ["", "Entradas (< 0,2), coincidencia:", ""]
    md += [f"- {k}: {v['coincidencia']:.1%} ({v['ambas']}/{v['en_alguna']})" for k, v in res["entradas"].items()]
    md += ["", "Hueco recuperado por las 15:49 (alfa y Sharpe; 1 = todo el hueco hasta el cierre):", ""]
    res["hueco_recuperado"] = {}
    for feed in ("SIP", "IEX"):
        for k in A.COSTS:
            key = f"{int(k * 1e4)}pb"
            g = {}
            for met in ("alfa_anual", "sharpe"):
                a, b, z = (res["senales"][n][key][met] for n in (f"{feed}_1min_1545", f"{feed}_1min_1549", "cierre"))
                g[met] = {"1545": a, "1549": b, "cierre": z, "fraccion": float((b - a) / (z - a)) if z != a else float("nan")}
            res["hueco_recuperado"][f"{feed}_{key}"] = g
            md.append(f"- {feed} {key}: alfa {g['alfa_anual']['1545']:+.2%} → {g['alfa_anual']['1549']:+.2%} (cierre "
                      f"{g['alfa_anual']['cierre']:+.2%}), fracción {g['alfa_anual']['fraccion']:.2f}; Sharpe "
                      f"{g['sharpe']['1545']:.2f} → {g['sharpe']['1549']:.2f} (cierre {g['sharpe']['cierre']:.2f})")
    res["segundos"] = round(time.time() - t0)
    os.makedirs("results/rev16", exist_ok=True)
    p = f"results/rev16/paridad_1549_{run}"
    json.dump(res, open(p + ".json", "w", encoding="utf-8"), indent=1, ensure_ascii=False, default=str)
    open(p + ".md", "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
