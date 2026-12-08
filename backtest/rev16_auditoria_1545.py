"""Entregable A: ¿cuánto cambia la señal de IBS (y la del overnight) entre las 15:45 y el cierre? Solo Yahoo, sin claves.

python -I rev16_auditoria_1545.py <dir con SYM_5m.json y SYM_1d.json> <salida.json>
Por día completo: rango del día con barras de 5 min de 9:30 a 15:45 (la última es la de 15:40, como server/ibs.py)
frente al rango del día entero (barra diaria). Cuenta coincidencias de entrada (< 0,2), salida (> 0,8) y del cuarto bajo
(< 0,25, overnight). Los días con menos de 60 barras antes de las 15:45 (cierre a las 13:00) se cuentan aparte.
Yahoo es el consolidado (como SIP); el vivo usa IEX: esa parte de la diferencia NO se mide aquí.
"""
import hashlib
import json
import os
import sys

import numpy as np
import pandas as pd


def bars(p):
    j = json.load(open(p))["chart"]["result"][0]
    q = j["indicators"]["quote"][0]
    idx = pd.to_datetime(j["timestamp"], unit="s", utc=True).tz_convert("America/New_York").tz_localize(None)
    return pd.DataFrame({"h": q["high"], "l": q["low"], "c": q["close"]}, index=idx).dropna()


def main():
    d, outp = sys.argv[1], sys.argv[2]
    res = {"script_sha256": hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest(), "simbolos": {}}
    for s in ("SPY", "QQQ", "IWM"):
        b5, b1 = bars(os.path.join(d, f"{s}_5m.json")), bars(os.path.join(d, f"{s}_1d.json"))
        b1.index = b1.index.normalize()
        rows = []
        for day, g in b5.groupby(b5.index.normalize()):
            if day not in b1.index:
                continue
            m = g.index.hour * 60 + g.index.minute
            pre = g[(m >= 570) & (m + 5 <= 945)]
            full = g[(m >= 570) & (m < 960)]
            if len(full) < 70 and len(full) > 40:
                rows.append({"dia": str(day.date()), "corto": True, "barras_1545": len(pre)})
                continue
            if len(pre) < 60 or len(full) < 77:
                continue                                   # día incompleto (p. ej. hoy)
            r1545 = (pre.c.iloc[-1] - pre.l.min()) / (pre.h.max() - pre.l.min())
            dd = b1.loc[day]
            rc = (dd.c - dd.l) / (dd.h - dd.l)
            rows.append({"dia": str(day.date()), "corto": False, "ibs_1545": float(r1545), "ibs_cierre": float(rc)})
        df = pd.DataFrame(rows)
        n = df[~df.corto]
        a, c = n.ibs_1545, n.ibs_cierre

        def agree(th, below):
            x, y = (a < th, c < th) if below else (a > th, c > th)
            return {"senal_1545": int(x.sum()), "senal_cierre": int(y.sum()), "ambas": int((x & y).sum()),
                    "solo_1545": int((x & ~y).sum()), "solo_cierre": int((~x & y).sum())}
        res["simbolos"][s] = {"dias": int(len(n)), "desde": n.dia.min(), "hasta": n.dia.max(),
                              "dias_cortos": df[df.corto].dia.tolist(),
                              "corr": float(np.corrcoef(a, c)[0, 1]), "dif_abs_media": float((a - c).abs().mean()),
                              "entrada_IBS_<0.2": agree(0.2, True), "salida_IBS_>0.8": agree(0.8, False),
                              "overnight_<0.25": agree(0.25, True)}
    res["datos_sha256"] = {f: hashlib.sha256(open(os.path.join(d, f), "rb").read()).hexdigest() for f in sorted(os.listdir(d))}
    json.dump(res, open(outp, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    for s, v in res["simbolos"].items():
        print(s, {k: v[k] for k in v if k != "dias_cortos"}, "cortos:", v["dias_cortos"])


if __name__ == "__main__":
    main()
