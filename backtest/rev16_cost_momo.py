"""
A-COST: coste real de ejecución de momo (QQQ/PSQ) con quotes SIP de Alpaca y momo rehecho con ese coste.
Registro: research/registro/alpaca-2026-12-07-coste-momo.md (ver sha en LOG). No es prueba de edge; no suma al N.

Fase 1, MEDICIÓN (MERCADO), antes de leer ningún resultado de momo:
 a) Eventos de momo del último año (2025-12-01..2026-11-30) según las señales del backtest (reglas vivas): entrada y
    salida intradía de cada operación (larga = QQQ, corta = PSQ). Hora de decisión = cierre de la barra de 5 min.
    Último quote SIP antes de la hora: media horquilla (pb); punto medio a +60 s: deriva CON SIGNO en la dirección de
    la operación (compra: subir es coste; venta: bajar es coste). Las salidas al cierre (cls) solo miden la media
    horquilla a las 15:59 (sin deriva).
 b) Tabla informativa: 60 días al azar del último año, horas de momo + 15:45 y 15:59, QQQ/PSQ/SPY.
 Coste principal por pata = media recortada al 1% de la media horquilla + media de la deriva con signo (eventos).
 Sensibilidades: coste con |deriva| (cota superior) y coste principal x2. Mediana y p90: informativos.
 Las cifras se escriben en results/rev16/cost_momo_coste_<run>.json y su sha256 se imprime ANTES de la fase 2.
Fase 2: momo con las reglas vivas (rev16_momo) con esos costes. BACKTEST 2019-2022 y OOS 2023+ = semi-vistos;
 último año aparte. Simplificación: el mismo coste en la entrada y en la salida.
PAPER (solo contraste): punto medio y media horquilla en el momento de los 6 fills de paper de momo (solo horas; los
 precios de fill se cruzan en el PC, no van al repo).
Etiquetas: MERCADO / PAPER descompuesto / BACKTEST / OOS (semi-visto). Ninguna cifra mezcla dos.
Datos: clave de solo datos (A 3.1).
"""
import hashlib
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import engine as E  # noqa: E402
import data as DM  # noqa: E402
from alpaca_api import DATA, iso  # noqa: E402
from boot_risk import boot_sharpe_dd  # noqa: E402
from rev16_momo import BASE, IS_END, OOS_START, daily_from_trades, psq_short_returns, sha, stats  # noqa: E402

SYMS = ["QQQ", "PSQ", "SPY"]
TAB_T = [(h, m) for h in range(10, 16) for m in (0, 30)] + [(15, 45), (15, 59)]
Y0, Y1 = "2025-12-01", "2026-11-30"
N_DAYS, SEED = 60, 20261207
PAPER_FILLS = [("QQQ", "2026-12-03 16:05:24"), ("QQQ", "2026-12-03 17:05:23"), ("QQQ", "2026-12-03 17:35:20"),
               ("QQQ", "2026-12-03 18:05:23"), ("PSQ", "2026-12-04 15:05:23"), ("PSQ", "2026-12-04 16:05:21")]
COB = Counter()


def last_quote(api, sym, t_utc, tag, window_s=120):
    p = {"start": iso(t_utc - timedelta(seconds=window_s)), "end": iso(t_utc), "limit": 1, "sort": "desc", "feed": "sip"}
    q = api._req("GET", f"{DATA}/v2/stocks/{sym}/quotes", params=p).get("quotes") or []
    if not q:
        COB[f"sin_quote|{tag}"] += 1
        return None
    x = q[0]
    if not (x.get("bp", 0) > 0 and x.get("ap", 0) > x.get("bp", 0)):
        COB[f"absurda(cruzada o 0)|{tag}"] += 1
        return None
    return (x["ap"] + x["bp"]) / 2, (x["ap"] - x["bp"]) / 2


def et(day, minutes):
    t = pd.Timestamp(day).tz_localize(DM.ET) + pd.Timedelta(minutes=minutes)
    return t.to_pydatetime().astimezone(timezone.utc)


def tmean(x, q=0.01):
    x = np.asarray([v for v in x if v is not None and not np.isnan(v)])
    if not len(x):
        return float("nan")
    lo, hi = np.quantile(x, [q, 1 - q])
    return float(x[(x >= lo) & (x <= hi)].mean())


def main():
    D = DM.Data()
    api = D.api
    i5 = D.intraday(["QQQ", "PSQ"])
    daily = D.daily(["QQQ", "PSQ", "SPY"])
    q5, qd = i5["QQQ"], daily["QQQ"]

    # ---------------- fase 1a: eventos de momo del último año (solo señales; el coste no cambia las decisiones)
    _, tr = E.noise_momentum(q5, qd, dict(BASE, short=True, slip=0.0))
    tr = tr[(pd.to_datetime(tr["date"]) >= Y0) & (pd.to_datetime(tr["date"]) <= Y1)]
    ev = []
    for _, t in tr.iterrows():
        sym = "QQQ" if t["side"] == "long" else "PSQ"
        ev.append((sym, t["date"], int(t["entry_bar"]), +1, "entrada"))
        ev.append((sym, t["date"], int(t["exit_bar"]), -1, "salida"))
    erows = []
    for sym, d, j, sgn, kind in ev:
        if j >= 77:                                                   # salida al cierre (cls): solo horquilla 15:59
            a = last_quote(api, sym, et(d, 959), f"{sym}|cls")
            erows.append({"simbolo": sym, "tipo": "cls", "mh_pb": a[1] / a[0] * 1e4 if a else np.nan, "deriva_pb": np.nan})
            continue
        t0 = et(d, 570 + 5 * (j + 1))
        a = last_quote(api, sym, t0, f"{sym}|evento")
        b = last_quote(api, sym, t0 + timedelta(seconds=60), f"{sym}|evento+60") if a else None
        erows.append({"simbolo": sym, "tipo": kind, "mh_pb": a[1] / a[0] * 1e4 if a else np.nan,
                      "deriva_pb": sgn * (b[0] - a[0]) / a[0] * 1e4 if (a and b) else np.nan})
    E_ = pd.DataFrame(erows)
    intra = E_[E_.tipo != "cls"]
    coste = {}
    for s in ("QQQ", "PSQ"):
        x = intra[intra.simbolo == s]
        mh, dr, adr = tmean(x.mh_pb), float(x.deriva_pb.mean()), float(x.deriva_pb.abs().mean())
        coste[s] = {"principal_pb": mh + dr, "con_abs_deriva_pb": mh + adr, "principal_x2_pb": 2 * (mh + dr),
                    "media_horquilla_media_recortada_pb": mh, "deriva_con_signo_media_pb": dr,
                    "media_horquilla_mediana_pb": float(x.mh_pb.median()), "media_horquilla_p90_pb": float(x.mh_pb.quantile(0.9)),
                    "eventos": int(len(x)), "eventos_con_quote": int(x.mh_pb.notna().sum()),
                    "cls_media_horquilla_15_59_pb": float(E_[(E_.tipo == "cls") & (E_.simbolo == s)].mh_pb.mean())}

    # ---------------- fase 1b: tabla informativa (MERCADO), 60 días al azar
    cand = daily["SPY"].index[(daily["SPY"].index >= Y0) & (daily["SPY"].index <= Y1)]
    days = sorted(np.random.default_rng(SEED).choice(cand, size=min(N_DAYS, len(cand)), replace=False))
    rows = []
    for d in days:
        for (h, m) in TAB_T:
            for s in SYMS:
                a = last_quote(api, s, et(d, h * 60 + m), f"{s}|{h:02d}:{m:02d}")
                if a:
                    rows.append({"dia": str(pd.Timestamp(d).date()), "hora": f"{h:02d}:{m:02d}", "simbolo": s,
                                 "mh_pb": a[1] / a[0] * 1e4})
    T = pd.DataFrame(rows)
    tab = T.groupby(["simbolo", "hora"]).mh_pb.agg(media="mean", mediana="median",
                                                   p90=lambda x: x.quantile(0.9), n="size").reset_index()
    dias_con = int(T.dia.nunique()) if len(T) else 0

    paper = []
    for s, ts in PAPER_FILLS:
        a = last_quote(api, s, pd.Timestamp(ts, tz="UTC").to_pydatetime(), f"{s}|paper", window_s=30)
        paper.append({"simbolo": s, "fill_utc": ts, "punto_medio": a[0] if a else None,
                      "media_horquilla_pb": a[1] / a[0] * 1e4 if a else None})

    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    cf = os.path.join(outdir, f"cost_momo_coste_{run}.json")
    md, js = os.path.join(outdir, f"cost_momo_{run}.md"), os.path.join(outdir, f"cost_momo_{run}.json")
    if any(os.path.exists(p) for p in (cf, md, js)):
        sys.exit("ya existe: no se sobrescribe")
    cob = {"dias_sorteados": len(days), "dias_con_quotes": dias_con, "eventos_momo_ultimo_ano": len(ev),
           "fallos_por_hora_y_simbolo": dict(COB)}
    json.dump({"etiqueta": "MERCADO (quotes SIP)", "codigo_sha": sha(), "ejecucion": run, "coste_por_lado": coste,
               "cobertura": cob}, open(cf, "w"), indent=2)
    h = hashlib.sha256(open(cf, "rb").read()).hexdigest()
    print(f"FASE 1 CONGELADA: {os.path.basename(cf)} sha256 {h}", flush=True)

    # ---------------- fase 2: momo con los costes congelados (se releen del archivo)
    cz = json.load(open(cf))["coste_por_lado"]
    mdays = pd.DatetimeIndex(sorted(set(q5.index.normalize())))
    dvol = qd["c"].pct_change().rolling(14).std().shift().reindex(mdays)
    size = np.minimum(BASE["vol"] / dvol, BASE["max_size"])
    out, lines_m = {}, []
    for key in ("principal_pb", "con_abs_deriva_pb", "principal_x2_pb"):
        cq, cp = max(cz["QQQ"][key], 0) / 1e4, max(cz["PSQ"][key], 0) / 1e4
        for short in (False, True):
            r, t = E.noise_momentum(q5, qd, dict(BASE, short=short, slip=cq))
            name = f"{'long/short con PSQ' if short else 'solo largo'}, coste {key}"
            if short and len(t):
                t = t.copy()
                t["ret_psq"] = np.where(t["side"] == "short", psq_short_returns(t, i5["PSQ"], cp), t["ret"])
                t["ret_psq"] = t["ret_psq"].fillna(t["ret"])
                r = daily_from_trades(t, "ret_psq", size, r.index)
            for lab, a, b in (("BACKTEST 2019-2022 (semi-visto)", None, IS_END), ("OOS 2023+ (semi-visto)", OOS_START, None),
                              ("último año 2025-12..2026-11", Y0, Y1)):
                tt = t[(pd.to_datetime(t["date"]) >= (a or "1900")) & (pd.to_datetime(t["date"]) <= (b or "2100"))] if len(t) else t
                s_ = stats(r.loc[a:b], tt)
                if s_:
                    s_["bootstrap_1dia"] = boot_sharpe_dd(r.loc[a:b].dropna().values, 1)
                out.setdefault(name, {})[lab] = s_
                if s_:
                    lines_m.append(f"| {name} | {lab} | {s_['CAGR'] * 100:.1f}% | {s_['Sharpe']:.2f} | {s_['t']:.2f} | "
                                   f"{s_['max_DD'] * 100:.1f}% | {s_['operaciones']} |")
    lines = ["# A-COST: coste de ejecución de momo y momo rehecho", "",
             f"Código {sha()}, ejecución {run}. Coste congelado en {os.path.basename(cf)} (sha256 {h}).", "",
             "## MERCADO: coste por lado en los eventos de momo del último año (pb)", "", "```", json.dumps(cz, indent=1), "```", "",
             f"Cobertura: {json.dumps(cob)}", "",
             "## MERCADO (informativo): media horquilla por símbolo y hora, 60 días al azar (pb)", "",
             tab.to_markdown(index=False, floatfmt=".2f"), "",
             "## Momo con las reglas vivas y el coste medido (BACKTEST / OOS semi-vistos; informativo para el 16 dic)", "",
             "Aviso: el coste se midió en el último año y se aplica también a 2019-2022 y 2023+, cuando las horquillas eran otras. "
             "La truncación a 0 se aplica a la media de cada pata, no evento a evento.", "",
             "| versión | periodo | CAGR | Sharpe | t | caída máx. | operaciones |", "|---|---|---|---|---|---|---|", *lines_m, "",
             "## PAPER descompuesto (solo contraste): punto medio en el momento de los 6 fills", "",
             pd.DataFrame(paper).to_markdown(index=False)]
    open(md, "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"tipo": "A-COST", "codigo_sha": sha(), "ejecucion": run, "coste_archivo_sha256": h, "coste": cz,
               "cobertura": cob, "tabla_informativa": tab.to_dict("records"), "momo": out, "paper": paper},
              open(js, "w"), indent=2, default=str)
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
