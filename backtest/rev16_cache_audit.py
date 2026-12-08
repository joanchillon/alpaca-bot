"""
Auditoría de la caché de mercado (BUG-A2), sin llamar a la API. Va PRIMERO en su run, antes de que ningún script
amplíe la caché. Para cada .pkl de ~/.btcache/day y ~/.btcache/5min da la primera y la última fecha. Marca las
diarias que empiezan después del 2019-05-01 (lo que habría dejado rev16_insiders_oos, que pedía desde 2019-06-01)
y las cruza con los universos de A-INV (U.ORB) y de A-DAY fase A (miembros del S&P 500 2019–2022).
Escribe results/rev16/cache_audit_<run>.md/json. Solo fechas y recuentos: ningún precio ni rendimiento.
"""
import json
import os
import pickle
import sys
from datetime import datetime, timezone

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import data as DM  # noqa: E402
import universes as U  # noqa: E402

CORTE = pd.Timestamp("2019-05-01")


def span(p):
    with open(p, "rb") as f:
        df = pickle.load(f)
    if df is None or not len(df):
        return None
    ix = df.index.tz_convert(None) if getattr(df.index, "tz", None) is not None else df.index
    return ix[0], ix[-1], len(df)


def inventario(kind):
    d = os.path.join(DM.CACHE, kind)
    out = {}
    if not os.path.isdir(d):
        return out
    for fn in sorted(os.listdir(d)):
        if fn.endswith(".pkl"):
            try:
                s = span(os.path.join(d, fn))
            except Exception as e:  # noqa: BLE001
                out[fn[:-4]] = {"error": str(e)[:80]}
                continue
            if s:
                out[fn[:-4]] = {"primera": str(s[0].date()), "ultima": str(s[1].date()), "filas": s[2]}
    return out


def miembros_sp500():
    try:
        from rev16_day_faseA import sp500_members
        spy = DM._load("day", "SPY")
        ix = spy.index.tz_convert(DM.ET).normalize().tz_localize(None)
        ix = ix[(ix >= "2015-01-01") & (ix <= "2022-12-30")]
        return set(sp500_members(ix).columns), None
    except Exception as e:  # noqa: BLE001
        return set(), str(e)[:200]


def main():
    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    md, js = os.path.join(outdir, f"cache_audit_{run}.md"), os.path.join(outdir, f"cache_audit_{run}.json")
    if os.path.exists(md) or os.path.exists(js):
        sys.exit("ya existe: no se sobrescribe")
    day, five = inventario("day"), inventario("5min")
    tarde = {s: v for s, v in day.items() if "primera" in v and pd.Timestamp(v["primera"]) >= CORTE}
    member, err = miembros_sp500()
    orb = set(U.ORB)
    res = {"tipo": "auditoría de caché BUG-A2", "ejecucion": run, "cache": DM.CACHE,
           "diarias": len(day), "cinco_min": len(five),
           "diarias_desde_2019_05_o_despues": len(tarde),
           "en_U_ORB_A_INV": {s: tarde[s] for s in sorted(orb & set(tarde))},
           "en_SP500_A_DAY": {s: tarde[s] for s in sorted(member & set(tarde))},
           "miembros_error": err, "n_miembros": len(member),
           "cinco_min_detalle": five, "diarias_tarde_detalle": tarde}
    json.dump(res, open(js, "w"), indent=1)
    L = [f"# Auditoría de la caché (BUG-A2), ejecución {run}", "",
         f"Diarias en caché: {len(day)}; de 5 min: {len(five)}. Diarias que empiezan el 2019-05-01 o después: {len(tarde)}.",
         f"Miembros S&P 500 (A-DAY) calculados: {len(member)}{' (error: ' + err + ')' if err else ''}.", "",
         f"- U.ORB (A-INV) con diarias tardías: {len(res['en_U_ORB_A_INV'])} → {json.dumps(res['en_U_ORB_A_INV'])}",
         f"- S&P 500 (A-DAY) con diarias tardías: {len(res['en_SP500_A_DAY'])} → {json.dumps(res['en_SP500_A_DAY'])}",
         "", "Nota: una salida a bolsa posterior a 2019-05 también aparece aquí; mirar la primera fecha.", "",
         "| 5 min | primera | última |", "|---|---|---|"]
    for s, v in five.items():
        L.append(f"| {s} | {v.get('primera')} | {v.get('ultima')} |")
    open(md, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
