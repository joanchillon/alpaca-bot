"""
A-DAY fase A (AJUSTE 2016-2022) de F3 (presión de ETF apalancados al cierre) y F4 (reversión a VWAP).
Registro: research/registro/alpaca-2026-12-07-day-intradia.md (sha256 b61f41e2...), aceptado por el Validador.
F1 y F2 necesitan EDGAR (pendiente de aprobación del contacto) y van en otro run.

- Datos cortados en 2022-12-31: no se pide ninguna barra de 2023 en adelante.
- Barras de 1 min de Alpaca pedidas día a día sin caché en disco (la clave de solo datos).
- Fills: a mercado al cierre de la barra de 1 min siguiente a la decisión, 5 bp por lado. Salida de F4 al VWAP con
  límite: solo si el máximo de una barra posterior atraviesa el límite (el VWAP de la barra anterior), sin coste.
- Métrica: alfa frente a SPY con la misma volatilidad, t NW 20 lags, efectivo sin interés. Paso: alfa > 0, t >= 1,5,
  >= 50 operaciones; máximo 2 por familia, las de mayor t.
"""
import json
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import data as DM  # noqa: E402
from lab4 import sp500_members, top_by_dollar_volume  # noqa: E402
from rev16_momo import sha  # noqa: E402
from rev16_var_faseA import alpha  # noqa: E402

START, END = "2016-01-01", "2022-12-31"
COST = 0.0005
REGISTRO = "research/registro/alpaca-2026-12-07-day-intradia.md (sha256 b61f41e26e59fb81...)"
F3 = {"F3a": ("SPY", 0.01), "F3b": ("SPY", 0.015), "F3c": ("QQQ", 0.01)}
F4 = {"F4a": 2.0, "F4b": 3.0}


def minutes(D, day, syms):
    start = pd.Timestamp(day).tz_localize(DM.ET) + pd.Timedelta(minutes=570)
    out = {}
    for i in range(0, len(syms), 100):
        raw = D.api.stock_bars(sorted(syms[i:i + 100]), "1Min", start.to_pydatetime(),
                               (start + pd.Timedelta(minutes=390)).to_pydatetime())
        for s in syms[i:i + 100]:
            df = DM._frame(raw.get(s, []))
            if len(df):
                df.index = df.index.tz_convert(DM.ET).tz_localize(None)
                m = df.index.hour * 60 + df.index.minute
                out[s] = df[(m >= 570) & (m < 960)]
    return out


def f3_day(df, prev_c, thr):
    m = (df.index.hour * 60 + df.index.minute).to_numpy()
    c = df["c"].to_numpy()
    dec = np.nonzero(m <= 929)[0]                    # última barra que cierra a las 15:30 o antes
    if not len(dec) or m[dec[-1]] < 925:
        return None
    if c[dec[-1]] / prev_c - 1 < thr:
        return None
    j = dec[-1] + 1                                   # fill al cierre de la barra siguiente
    last = np.nonzero(m <= 959)[0]
    if j >= len(c) or not len(last) or last[-1] <= j:
        return None
    return c[last[-1]] * (1 - COST) / (c[j] * (1 + COST)) - 1


def f4_day(bars, k):
    """bars: {sym: df 1 min}. Devuelve la lista de rendimientos de las operaciones del día (peso 1/5 cada una)."""
    sig = []
    for s, df in bars.items():
        if len(df) < 200:
            continue
        m = (df.index.hour * 60 + df.index.minute).to_numpy()
        h, l, c, v = (df[x].to_numpy(float) for x in "hlcv")
        tp = (h + l + c) / 3
        vw = np.cumsum(tp * v) / np.maximum(np.cumsum(v), 1)
        dev = c - vw
        sd = pd.Series(dev).expanding(min_periods=30).std().to_numpy()
        ok = np.nonzero((m >= 630) & (m <= 900) & (c < vw - k * sd))[0]
        if len(ok):
            sig.append((ok[0], m[ok[0]], s, m, h, c, vw))
    sig.sort(key=lambda x: x[1])
    open_until, rets = [], []
    for j, t, s, m, h, c, vw in sig:
        open_until = [u for u in open_until if u > t]
        if len(open_until) >= 5 or j + 1 >= len(c):
            continue
        e = j + 1
        entry = c[e] * (1 + COST)
        ex, ext = None, None
        for q in range(e + 1, len(c)):
            if m[q] >= 955:
                break
            if h[q] > vw[q - 1]:
                ex, ext = vw[q - 1], m[q]
                break
        if ex is None:
            last = np.nonzero(m <= 955)[0][-1]
            ex, ext = c[last] * (1 - COST), m[last]
        rets.append(ex / entry - 1)
        open_until.append(ext)
    return rets


def main():
    D = DM.Data()
    D.end = datetime(2023, 1, 1, tzinfo=timezone.utc)
    base = D.daily(sorted({"SPY", "QQQ"}))
    spy_d = base["SPY"][(base["SPY"].index >= "2015-01-01") & (base["SPY"].index <= END)]
    days = spy_d.index[spy_d.index >= START]
    member = sp500_members(spy_d.index)
    daily = D.daily(sorted(set(member.columns)))
    daily = {s: d[d.index <= END] for s, d in daily.items()}
    have = [s for s in member.columns if s in daily and len(daily[s]) > 20]
    top100 = top_by_dollar_volume(daily, member[have], 100).shift(1).fillna(False)   # ranking con datos hasta ayer (anti-futuro)
    prev = {s: base[s]["c"].shift() for s in ("SPY", "QQQ")}
    spy_r = spy_d["c"].pct_change()
    r3 = {k: pd.Series(0.0, index=days) for k in F3}
    n3 = {k: 0 for k in F3}
    r4 = {k: pd.Series(0.0, index=days) for k in F4}
    n4 = {k: 0 for k in F4}
    for i, d in enumerate(days):
        uni = [s for s in top100.columns[top100.loc[d].fillna(False).astype(bool)]] if d in top100.index else []
        try:
            bars = minutes(D, d, sorted(set(uni) | {"SPY", "QQQ"}))
        except Exception as e:
            print(f"{d.date()}: error {e}", flush=True)
            continue
        for k, (sym, thr) in F3.items():
            if sym in bars and not np.isnan(prev[sym].get(d, np.nan)):
                x = f3_day(bars[sym], prev[sym][d], thr)
                if x is not None:
                    r3[k][d] = x
                    n3[k] += 1
        stocks = {s: bars[s] for s in uni if s in bars}
        for k, kk in F4.items():
            rr = f4_day(stocks, kk)
            r4[k][d] = sum(rr) / 5
            n4[k] += len(rr)
        if i % 100 == 0:
            print(f"{d.date()} {i}/{len(days)} F3 {n3} F4 {n4}", flush=True)
    rf = base["SPY"]["c"] * 0                         # efectivo sin interés (conservador, como A-VAR)
    res = {"F3": {k: {**alpha(r3[k], spy_r, rf, 20), "operaciones": n3[k]} for k in F3},
           "F4": {k: {**alpha(r4[k], spy_r, rf, 20), "operaciones": n4[k]} for k in F4}}

    def choose(d):
        ok = [(k, v) for k, v in d.items() if v["alfa_anual"] > 0 and v["t_nw"] >= 1.5 and v["operaciones"] >= 50]
        ok.sort(key=lambda kv: -kv[1]["t_nw"])
        return [k for k, _ in ok[:2]]
    eleg = {f: choose(v) for f, v in res.items()}
    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    md, js = os.path.join(outdir, f"day_faseA_{run}.md"), os.path.join(outdir, f"day_faseA_{run}.json")
    if os.path.exists(md) or os.path.exists(js):
        sys.exit("ya existe: no se sobrescribe")
    lines = ["# A-DAY fase A (AJUSTE 2016-2022): F3 y F4", "", f"Código {sha()}, ejecución {run}. Registro {REGISTRO}.",
             "F3 etiquetada semi-vista. OOS no calculado.", "",
             "| familia | variante | alfa/año (misma vol.) | t NW | operaciones | CAGR | vol | caída máx. |", "|---|---|---|---|---|---|---|---|"]
    for f, d in res.items():
        for k, v in d.items():
            lines.append(f"| {f} | {k} | {v['alfa_anual'] * 100:.2f}% | {v['t_nw']:.2f} | {v['operaciones']} | "
                         f"{v['cagr'] * 100:.1f}% | {v['vol'] * 100:.1f}% | {v['max_dd'] * 100:.1f}% |")
    lines += ["", f"Pasan a OOS: {json.dumps(eleg)}"]
    open(md, "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"tipo": "A-DAY fase A (AJUSTE)", "codigo_sha": sha(), "ejecucion": run, "registro": REGISTRO,
               "periodo": [START, END], "resultados": res, "elegidas": eleg}, open(js, "w"), indent=2, default=str)
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
