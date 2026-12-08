"""
A-DAY fase A (AJUSTE 2016-2022) de F1 (reversión de huecos a la baja) y F2 (continuación de huecos con resultados).
Registro: research/registro/alpaca-2026-12-07-day-intradia.md (sha256 b61f41e2...), aceptado por el Validador.

- Datos cortados en 2022-12-31: no se pide ninguna barra de 2023 en adelante.
- Resultados: 8-K con la Item 2.02 de EDGAR (submissions), ya unidos a los símbolos del S&P point-in-time en
  ref/aday_8k202_2016_2022.csv (simbolo, acceptance_ny). Los miembros sin CIK (ref/aday_sin_cik_2016_2022.csv)
  quedan fuera de F1 y F2 (no se puede saber si tuvieron resultados) y se cuentan.
- Hueco: apertura diaria / cierre diario anterior - 1 (barras diarias de Alpaca, adjustment=all).
- F1 decide a las 9:35 (última barra que cierra a las 9:35 o antes); F2a a las 10:00 y F2c a las 9:45, si el
  cierre de la barra de decisión está por encima de la apertura del día. Fill al cierre de la barra de 1 min
  siguiente; salida al cierre de la última barra con minuto <= 15:55 (como F4). Máximo 5 al día, los de mayor
  |hueco|; rendimiento del día = suma de operaciones / 5.
- Costes: 5 pb por lado; entradas antes de las 10:00 (F1 a las 9:35, F2c a las 9:45): 15 pb (SUPUESTO del registro;
  no se usan cotizaciones). F2a entra a las 10:01: 5 pb.
- F1c, volumen relativo de los primeros 5 min (INTERPRETACIÓN, el registro no fija la base): volumen de la barra
  de 5 min de las 9:30 del día / media de la misma barra en las 20 sesiones anteriores (mínimo 10); sin base, fuera.
- F1, "sin 8-K 2.02 en las 24 h previas": aceptación en (9:35 del día - 24 h, 9:35 del día].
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
from lab4 import sp500_members  # noqa: E402
from rev16_momo import sha  # noqa: E402
from rev16_var_faseA import alpha  # noqa: E402

START, END = "2016-01-01", "2022-12-31"
C_BASE, C_OPEN = 0.0005, 0.0015
REGISTRO = "research/registro/alpaca-2026-12-07-day-intradia.md (sha256 b61f41e26e59fb81...)"
F1 = {"F1a": {"gap": -0.04}, "F1b": {"gap": -0.06}, "F1c": {"gap": -0.04, "rv": 2.0}}
F2 = {"F2a": {"gap": 0.03, "dec": 599}, "F2b": {"gap": 0.05, "dec": 599}, "F2c": {"gap": 0.03, "dec": 584}}
DEC_F1 = 574          # la barra de las 9:34 cierra a las 9:35
EXIT = 955


def mins(df):
    return (df.index.hour * 60 + df.index.minute).to_numpy()


def minute_bars(D, day, syms):
    start = pd.Timestamp(day).tz_localize(DM.ET) + pd.Timedelta(minutes=570)
    raw = D.api.stock_bars(sorted(syms), "1Min", start.to_pydatetime(), (start + pd.Timedelta(minutes=390)).to_pydatetime())
    out = {}
    for s in syms:
        df = DM._frame(raw.get(s, []))
        if len(df):
            df.index = df.index.tz_convert(DM.ET).tz_localize(None)
            out[s] = DM.regular_session(df)                      # BUG-A3: medias sesiones hasta las 13:00
    return out


def first5_rv(D, day, prev_days, syms):
    """Volumen relativo de la barra de 5 min de las 9:30 frente a la media de las 20 sesiones anteriores."""
    a = pd.Timestamp(prev_days[0]).tz_localize(DM.ET) + pd.Timedelta(minutes=570)
    b = pd.Timestamp(day).tz_localize(DM.ET) + pd.Timedelta(minutes=575)
    raw = D.api.stock_bars(sorted(syms), "5Min", a.to_pydatetime(), b.to_pydatetime())
    out = {}
    for s in syms:
        df = DM._frame(raw.get(s, []))
        if not len(df):
            continue
        df.index = df.index.tz_convert(DM.ET).tz_localize(None)
        f = df[mins(df) == 570]["v"]
        f.index = f.index.normalize()
        today = f.get(pd.Timestamp(day))
        hist = f[f.index.isin(pd.DatetimeIndex(prev_days))]
        if today is not None and len(hist) >= 10 and hist.mean() > 0:
            out[s] = float(today / hist.mean())
    return out


def trade(df, dec, c_in, need_above_open=False):
    m = mins(df)
    c = df["c"].to_numpy(float)
    d = np.nonzero(m <= dec)[0]
    if not len(d) or m[d[-1]] < dec - 5:
        return None
    if need_above_open and not c[d[-1]] > df["o"].iloc[0]:
        return None
    j = d[-1] + 1
    last = np.nonzero(m <= EXIT)[0]
    if j >= len(c) or not len(last) or last[-1] <= j:
        return None
    return c[last[-1]] * (1 - C_BASE) / (c[j] * (1 + c_in)) - 1


def main():
    D = DM.Data()
    D.end = datetime(2023, 1, 1, tzinfo=timezone.utc)
    ref = os.path.join(HERE, "ref")
    e8 = pd.read_csv(os.path.join(ref, "aday_8k202_2016_2022.csv"), parse_dates=["acceptance_ny"])
    sin = pd.read_csv(os.path.join(ref, "aday_sin_cik_2016_2022.csv"))
    sin_q = set(zip(sin.simbolo, sin.trimestre))
    ev = {s: np.sort(g.acceptance_ny.values) for s, g in e8.groupby("simbolo")}

    base = D.daily(["SPY"])
    spy_d = base["SPY"][(base["SPY"].index >= "2015-01-01") & (base["SPY"].index <= END)]
    alld = spy_d.index
    days = alld[alld >= START]
    member = sp500_members(alld)
    daily = D.daily(sorted(set(member.columns)))
    daily = {s: d[d.index <= END] for s, d in daily.items() if len(d) > 20}
    gap = pd.DataFrame({s: d["o"] / d["c"].shift() - 1 for s, d in daily.items()}).reindex(alld)
    gap = gap.where(member.reindex(columns=gap.columns, fill_value=False))

    def news(s, a, b):
        x = ev.get(s)
        if x is None:
            return False
        i = np.searchsorted(x, np.datetime64(a), side="right")
        return i < len(x) and x[i] <= np.datetime64(b)

    r = {k: pd.Series(0.0, index=days) for k in (*F1, *F2)}
    n = {k: 0 for k in r}
    cnt = {"excluidos_sin_cik": 0, "f1c_sin_base_rv": 0, "errores_dia": 0}
    for i, d in enumerate(days):
        q = f"{d.year}q{(d.month - 1) // 3 + 1}"
        g = gap.loc[d].dropna()
        prev = alld[alld.get_loc(d) - 1]
        t935 = d + pd.Timedelta(minutes=575)
        cand1, cand2 = [], []
        for s, x in g.items():
            if (s, q) in sin_q:
                cnt["excluidos_sin_cik"] += int(x <= -0.04 or x >= 0.03)
                continue
            if x <= -0.04 and not news(s, t935 - pd.Timedelta(hours=24), t935):
                cand1.append((x, s))
            if x >= 0.03 and news(s, prev + pd.Timedelta(hours=16), d + pd.Timedelta(minutes=570)):
                cand2.append((x, s))
        if not cand1 and not cand2:
            continue
        try:
            bars = minute_bars(D, d, sorted({s for _, s in cand1 + cand2}))
            rv = {}
            if cand1:
                p20 = alld[max(0, alld.get_loc(d) - 20):alld.get_loc(d)]
                rv = first5_rv(D, d, p20, sorted({s for _, s in cand1}))
        except Exception as e:  # noqa: BLE001
            print(f"{d.date()}: error {e}", flush=True)
            cnt["errores_dia"] += 1
            continue
        for k, p in F1.items():
            sel = sorted([(x, s) for x, s in cand1 if x <= p["gap"]])
            if "rv" in p:
                cnt["f1c_sin_base_rv"] += sum(1 for _, s in sel if s not in rv)
                sel = [(x, s) for x, s in sel if rv.get(s, np.inf) < p["rv"]]
            rets = [t for t in (trade(bars[s], DEC_F1, C_OPEN) for _, s in sel[:5] if s in bars) if t is not None]
            r[k][d], n[k] = sum(rets) / 5, n[k] + len(rets)
        for k, p in F2.items():
            sel = sorted([(x, s) for x, s in cand2 if x >= p["gap"]], reverse=True)
            c_in = C_OPEN if p["dec"] < 599 else C_BASE   # 9:45 -> apertura; 10:00 -> base
            rets = [t for t in (trade(bars[s], p["dec"], c_in, True) for _, s in sel[:5] if s in bars) if t is not None]
            r[k][d], n[k] = sum(rets) / 5, n[k] + len(rets)
        if i % 100 == 0:
            print(f"{d.date()} {i}/{len(days)} {n} {cnt}", flush=True)

    spy_r = spy_d["c"].pct_change()
    rf = spy_d["c"] * 0
    res = {"F1": {k: {**alpha(r[k], spy_r, rf, 20), "operaciones": n[k]} for k in F1},
           "F2": {k: {**alpha(r[k], spy_r, rf, 20), "operaciones": n[k]} for k in F2}}

    def choose(dd):
        ok = [(k, v) for k, v in dd.items() if v["alfa_anual"] > 0 and v["t_nw"] >= 1.5 and v["operaciones"] >= 50]
        ok.sort(key=lambda kv: -kv[1]["t_nw"])
        return [k for k, _ in ok[:2]]
    eleg = {f: choose(v) for f, v in res.items()}
    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    md, js = os.path.join(outdir, f"day_faseA_f12_{run}.md"), os.path.join(outdir, f"day_faseA_f12_{run}.json")
    if os.path.exists(md) or os.path.exists(js):
        sys.exit("ya existe: no se sobrescribe")
    lines = ["# A-DAY fase A (AJUSTE 2016-2022): F1 y F2", "", f"Código {sha()}, ejecución {run}. Registro {REGISTRO}.",
             "OOS no calculado. F1c: volumen relativo según la interpretación del docstring.", f"Recuentos: {json.dumps(cnt)}", "",
             "| familia | variante | alfa/año (misma vol.) | t NW | operaciones | CAGR | vol | caída máx. |", "|---|---|---|---|---|---|---|---|"]
    for f, dd in res.items():
        for k, v in dd.items():
            lines.append(f"| {f} | {k} | {v['alfa_anual'] * 100:.2f}% | {v['t_nw']:.2f} | {v['operaciones']} | "
                         f"{v['cagr'] * 100:.1f}% | {v['vol'] * 100:.1f}% | {v['max_dd'] * 100:.1f}% |")
    lines += ["", f"Pasan a OOS: {json.dumps(eleg)}"]
    open(md, "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"tipo": "A-DAY fase A (AJUSTE) F1/F2", "codigo_sha": sha(), "ejecucion": run, "registro": REGISTRO,
               "periodo": [START, END], "recuentos": cnt, "resultados": res, "elegidas": eleg},
              open(js, "w"), indent=2, default=str)
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
