"""
A-INV: day trader invertido (espejo puro). Registro: research/registro/alpaca-2026-12-07-day-invertido.md.
Pregunta de Joan: si el day trader pierde, ¿ganaría vendiendo en corto con las mismas señales?

- Señales del vivo sin cambios (engine.orb_candidates, top 10, U.ORB). Se vende en corto donde el vivo compra
  (ruptura del máximo de 5 min, orden a las 9:35) y se recompra donde el vivo vende (su stop a 0,1 ATR o las 15:45).
  Mismo tamaño que el vivo. Cada (día, símbolo) una vez.
- Fill de la barra de entrada. Principal (conservador para el corto): el stop del vivo en la barra de entrada solo cuenta
  si la barra cierra por debajo. Informativo: con el mínimo de la barra (el "peor caso" del vivo).
- Coste por lado. Principal: media horquilla 605 del símbolo (backtest/ref/orb_605_media_horquilla.csv; sin dato,
  p90 de la tabla) + 1 pb de deriva. Sensibilidad que decide: 5 pb. Informativo: 0.
- Ajuste 2019-2022. El OOS 2023+ SOLO se calcula si el ajuste pasa (puerta fija en el código); las cifras del ajuste se
  escriben antes en su propio archivo (day_inv_ajuste_<run>.json). Todo es SEMI-VISTO (el largo ya se vio en los dos
  periodos): como mucho "prometedor".
- Fill del corto (Validador): venta límite en el máximo de 5 min, solo si se cotiza por encima (h > máximo); toma de
  beneficio con compra límite en el stop del vivo, solo si se atraviesa (l < stop; en la barra de entrada, cierre < stop);
  15:45 a mercado. Coste en las dos patas.
- Realismo (informativo): % de símbolos shortable / easy-to-borrow hoy (GET /v2/assets, sesgo de hoy); señales con la
  Rule 201 activa (mínimo de hoy antes de la entrada o de ayer ≤ 90% del cierre anterior); peor operación.
Datos: clave de solo datos (A 3.1). Escribe results/rev16/day_inv_<run>.md/.json; no sobrescribe.
"""
import json
import math
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import engine as E  # noqa: E402
import universes as U  # noqa: E402
from rev16_momo import sha  # noqa: E402
from rev16_var_faseA import nw_t  # noqa: E402
from boot_risk import boot_sharpe_dd  # noqa: E402

FIT0, IS_END, OOS_START = "2019-01-01", "2022-12-31", "2023-01-01"
T_FASE_A = 1.5
T_OOS = 1.645           # N = 1 en "2023+ acciones intradía", fijado por el Validador
DERIVA = 0.0001
STOP_K, TOP_N, EOD = 0.1, 10, 945
REGISTRO = "research/registro/alpaca-2026-12-07-day-invertido.md"
ETIQUETA = "SEMI-VISTO (el largo ya se vio en 2019-2022 y 2023+); como mucho prometedor"


def costes():
    t = pd.read_csv(os.path.join(HERE, "ref", "orb_605_media_horquilla.csv"), comment="#")
    m = dict(zip(t.symbol, t.media_horquilla_pb / 1e4))
    return m, float(np.quantile(t.media_horquilla_pb, 0.9) / 1e4)


def espejo(cand, minutes, daily=None):
    """Una fila por señal: entrada/salida del vivo con los dos supuestos de la barra de entrada."""
    rows = []
    for _, r in cand.iterrows():
        df = minutes.get(r["date"], {}).get(r["symbol"])
        if df is None or len(df) < 30:
            continue
        mins = (df.index.hour * 60 + df.index.minute).to_numpy()
        o, h, l, c = (df[k].to_numpy() for k in "ohlc")
        first = mins < 575
        if first.sum() < 3:
            continue
        hi = h[first].max()
        after = np.nonzero((mins >= 575) & (mins < 870) & (h > hi))[0]
        if not len(after):
            continue
        j = after[0]
        entry = max(hi, o[j])
        stop = entry - STOP_K * r["atr"]
        out = {}
        for caso, hit0 in (("conservador_corto", c[j] < stop), ("peor_caso_vivo", l[j] <= stop)):
            ex = stop if hit0 else None
            if ex is None:
                for k in np.nonzero((np.arange(len(mins)) > j) & (mins < EOD))[0]:
                    if l[k] < stop:
                        ex = min(stop, o[k])
                        break
            if ex is None:
                ex = c[np.nonzero(mins < EOD)[0][-1]]
            out[caso] = ex
        ssr = bool(r["prev_c"] and np.nanmin(l[:j + 1]) <= 0.9 * r["prev_c"])
        if daily is not None and r["symbol"] in daily:
            dd = daily[r["symbol"]]
            prev = dd[dd.index < r["date"]].tail(2)
            if len(prev) == 2 and prev["l"].iloc[-1] <= 0.9 * prev["c"].iloc[0]:
                ssr = True
        rows.append({"date": r["date"], "symbol": r["symbol"], "entry": entry, "stop_pct": (entry - stop) / entry,
                     "ssr": ssr,
                     "exit_conservador": out["conservador_corto"], "exit_peor": out["peor_caso_vivo"]})
    t = pd.DataFrame(rows).drop_duplicates(["date", "symbol"])
    t["weight"] = np.minimum(0.01 / t["stop_pct"], 1.0 / TOP_N)
    return t


def serie(t, exit_col, cost, dates):
    """Corto: vende a entry*(1-c), recompra a exit*(1+c)."""
    ret = (t["entry"] * (1 - cost) - t[exit_col] * (1 + cost)) / t["entry"]
    return (t["weight"] * ret).groupby(t["date"]).sum().reindex(dates).fillna(0.0), ret


def stats(r, ret, t, spy):
    eq = (1 + r).cumprod()
    sx = spy.reindex(r.index).fillna(0.0)
    k = r.std() / sx.std() if sx.std() > 0 else 0.0
    d = r - k * sx
    n = len(t)
    contrib = (t["weight"] * ret)
    return {"operaciones": n, "media_diaria_pb": float(r.mean() * 1e4), "t_nw5": nw_t(r.values, 5),
            "CAGR": float(eq.iloc[-1] ** (252 / len(r)) - 1), "Sharpe": float(r.mean() / r.std() * math.sqrt(252)),
            "caida_max": float((eq / eq.cummax() - 1).min()), "acierto": float((ret > 0).mean()),
            "ret_medio_op_pb": float(ret.mean() * 1e4), "alfa_spy_misma_vol_anual": float(d.mean() * 252),
            "t_alfa": nw_t(d.values, 5),
            "max_op_frac": float(contrib.max() / contrib.sum()) if contrib.sum() > 0 else None,
            "tramos_t": [nw_t(np.asarray(x), 5) for x in np.array_split(r.values, 3)],
            "peor_operacion_pct": float(ret.min()), "peor_operacion_contrib_cartera": float(contrib.min())}


def bloque(t, dates, spy, cmap, p90):
    c_pr = t["symbol"].map(cmap).fillna(p90) + DERIVA
    out = {}
    for nombre, col, cost in (("principal", "exit_conservador", c_pr), ("5pb", "exit_conservador", 0.0005),
                              ("0pb_informativo", "exit_conservador", 0.0),
                              ("peor_caso_vivo_principal_informativo", "exit_peor", c_pr)):
        r, ret = serie(t, col, cost, dates)
        out[nombre] = stats(r, ret, t, spy)
        if nombre == "principal":
            out[nombre]["boot_1d"] = boot_sharpe_dd(r.values, 1)
            out[nombre]["coste_medio_lado_pb"] = float(np.mean(c_pr) * 1e4)
    return out


def shortable(api, syms):
    """Informativo: estado de hoy (sesgo de hoy). Solo GET de metadatos de activos; nunca órdenes."""
    from alpaca_api import PAPER
    out = {"consultados": 0, "shortable": 0, "easy_to_borrow": 0, "error": None}
    for s in syms:
        try:
            a = api._req("GET", f"{PAPER}/v2/assets/{s}")
        except Exception as e:            # la clave de datos puede no tener acceso: se informa y se sigue
            out["error"] = str(e)[:120]
            break
        out["consultados"] += 1
        out["shortable"] += int(bool(a.get("shortable")))
        out["easy_to_borrow"] += int(bool(a.get("easy_to_borrow")))
    return out


def main():
    from data import Data
    D = Data()
    daily = D.daily(sorted(set(U.ORB) | {"SPY"}))
    spyd = daily["SPY"]
    spy = spyd["c"].pct_change()
    intraday = D.intraday(U.ORB)
    prep = E.orb_prepare(intraday, daily)
    del intraday
    cand = E.orb_candidates(prep, {"top_n": TOP_N})
    cand = cand[cand["date"] >= pd.Timestamp(FIT0)]
    cmap, p90 = costes()
    fit_c = cand[cand["date"] <= pd.Timestamp(IS_END)]
    want = {}
    for _, row in fit_c.iterrows():
        want.setdefault(row["date"], []).append(row["symbol"])
    t = espejo(fit_c, D.minute_days(want), daily)
    dates = spyd.index[(spyd.index >= t["date"].min()) & (spyd.index <= pd.Timestamp(IS_END))]
    res = {"ajuste_2019_2022": bloque(t, dates, spy, cmap, p90)}
    a = res["ajuste_2019_2022"]
    pasa_a = bool(a["principal"]["media_diaria_pb"] > 0 and a["principal"]["t_nw5"] >= T_FASE_A
                  and a["5pb"]["media_diaria_pb"] > 0 and a["principal"]["operaciones"] >= 200)
    res["pasa_ajuste"] = pasa_a
    res["realismo_informativo"] = {"senales_con_ssr_frac_ajuste": float(t["ssr"].mean()),
                                   "activos_hoy": shortable(D.api, sorted(set(t["symbol"])))}
    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    md, js = os.path.join(outdir, f"day_inv_{run}.md"), os.path.join(outdir, f"day_inv_{run}.json")
    ja = os.path.join(outdir, f"day_inv_ajuste_{run}.json")
    if any(os.path.exists(x) for x in (md, js, ja)):
        sys.exit("ya existe: no se sobrescribe")
    json.dump({"tipo": "A-INV ajuste", "etiqueta": ETIQUETA, "codigo_sha": sha(), "ejecucion": run,
               "ajuste": res["ajuste_2019_2022"], "pasa_ajuste": pasa_a, "realismo": res["realismo_informativo"]},
              open(ja, "w"), indent=1, default=str)
    print(f"AJUSTE ESCRITO ANTES DEL OOS: {os.path.basename(ja)} pasa={pasa_a}", flush=True)
    if pasa_a:                                            # una sola mirada al OOS, solo si el ajuste pasa
        oos_c = cand[cand["date"] >= pd.Timestamp(OOS_START)]
        want = {}
        for _, row in oos_c.iterrows():
            want.setdefault(row["date"], []).append(row["symbol"])
        to = espejo(oos_c, D.minute_days(want), daily)
        do = spyd.index[(spyd.index >= pd.Timestamp(OOS_START)) & (spyd.index <= to["date"].max())]
        res["oos_2023"] = bloque(to, do, spy, cmap, p90)
        o = res["oos_2023"]
        res["aprueba_oos"] = bool(T_OOS is not None and o["principal"]["t_nw5"] >= T_OOS
                                  and o["5pb"]["media_diaria_pb"] > 0
                                  and sum(x > 0 for x in o["principal"]["tramos_t"]) >= 2
                                  and min(o["principal"]["tramos_t"]) > -1.5
                                  and (o["principal"]["max_op_frac"] or 1) <= 0.25)
        res["realismo_informativo"]["senales_con_ssr_frac_oos"] = float(to["ssr"].mean())
    else:
        res["oos_2023"] = "no calculado: el ajuste no pasa"
    json.dump({"tipo": "A-INV", "etiqueta": ETIQUETA, "codigo_sha": sha(), "ejecucion": run, "registro": REGISTRO, "t_oos": T_OOS,
               "resultados": res}, open(js, "w"), indent=1, default=str)
    L = [f"# A-INV: day trader invertido (espejo), código {sha()}, ejecución {run}", "", f"Etiqueta: {ETIQUETA}.", "",
         "| periodo | coste | operaciones | media diaria (pb) | t NW5 | CAGR | caída máx. | acierto |", "|---|---|---|---|---|---|---|---|"]
    for per in ("ajuste_2019_2022", "oos_2023"):
        if isinstance(res.get(per), dict):
            for k, s in res[per].items():
                L.append(f"| {per} | {k} | {s['operaciones']} | {s['media_diaria_pb']:.2f} | {s['t_nw5']:.2f} | "
                         f"{s['CAGR']:.1%} | {s['caida_max']:.1%} | {s['acierto']:.1%} |")
    L += ["", f"Realismo (informativo): {json.dumps(res['realismo_informativo'])}", f"Pasa el ajuste: {pasa_a}. OOS: {res['oos_2023'] if not pasa_a else res.get('aprueba_oos')}"]
    open(md, "w").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
