"""
Ciclo semanal, idea #1 del Validador: compras de directivos (Form 4). Solo DENTRO DE MUESTRA, 2016-03 a 2019.

Registro v2: research/registro/alpaca-2026-12-07-compras-insiders-v2.md (sha256 69329e39...) (N=8, umbral t ≥ 2,73). OOS reservado 2020+:
los precios se piden solo hasta IS_END y la serie de la estrategia termina ahí (posiciones abiertas, valoradas
al cierre del 31 dic 2019).
Entrada: backtest/ref/insider_signals_is.csv (preparado en local desde los datasets Form 345 de la SEC y la API
XBRL; sin nombres de personas): emisor, ticker, fecha de filing, recuentos y valor de compras de directivos en 30
días, y acciones en circulación conocidas en esa fecha.
Regla: compra al cierre del primer día hábil después del filing (proxy de las 15:45), 1/10 del sleeve por posición,
máximo 10, mantener H sesiones. Filtros en la fecha del filing: precio ≥ 5 $, capitalización 300 M$–10.000 M$,
volumen medio de 60 días ≥ 1 M$. La serie se corta en huecos de más de 5 sesiones (ticker reutilizado):
sin 40 sesiones en el tramo antes del filing se descarta; durante la tenencia se cierra antes del hueco.
Variantes (N=8): H 20/60 × mínimo 1/2 directivos × con/sin filtro de rutinarios. Principal: 60, 2, con filtro.
Costes por lado: 300 M$–1.000 M$: 10 bp + 1 bp; 1.000–10.000 M$: 5 bp + 1 bp. Estrés: el doble. Escenario del
Validador: 30 bp para 300 M$–1.000 M$.
Métrica: alfa anual frente a SPY (y frente a IWM), t Newey-West. Escribe results/rev16/insiders_is_<run>.*.
Datos: Alpaca diario con la clave de solo datos (A 3.1).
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
from rev16_momo import sha  # noqa: E402

IS_START, IS_END = "2016-03-01", "2019-12-31"
MAX_GAP = 5
SLOTS = 10
VARIANTS = [(h, k, rf) for h in (20, 60) for k in (1, 2) for rf in (True, False)]
PRIMARY = (60, 2, True)
COSTS = {"base": (0.0011, 0.0006), "estres": (0.0022, 0.0012), "validador_30bp": (0.0031, 0.0006)}


def ols_nw(y, x, lags=5):
    X = np.column_stack([np.ones(len(x)), x])
    b = np.linalg.lstsq(X, y, rcond=None)[0]
    e = y - X @ b
    xe = X * e[:, None]
    S = xe.T @ xe
    for l in range(1, lags + 1):
        g = xe[l:].T @ xe[:-l]
        S += (1 - l / (lags + 1)) * (g + g.T)
    inv = np.linalg.inv(X.T @ X)
    return b, b / np.sqrt(np.diag(inv @ S @ inv))


def segment(df):
    """Etiqueta de tramo: cambia en cada hueco de más de MAX_GAP sesiones (días hábiles sin festivos)."""
    d = df.index.values.astype("datetime64[D]")
    gaps = np.r_[0, np.busday_count(d[:-1], d[1:]) - 1]
    return np.cumsum(gaps > MAX_GAP)


def prepare(sig, daily):
    """Aplica los filtros de universo en la fecha del filing; devuelve candidatos y recuento de descartes."""
    motivos = ["sin_simbolo", "sin_precios_en_Alpaca", "sin_historia_o_hueco", "sin_acciones_XBRL", "precio<5",
               "capitalizacion_fuera_rango", "volumen<1M", "ok"]
    drop = {g: dict.fromkeys(motivos, 0) for g in ("siguen_cotizando", "dejaron_de_cotizar")}
    rows = []
    for _, s in sig.iterrows():
        g = drop["siguen_cotizando" if s["sigue_cotizando"] else "dejaron_de_cotizar"]
        if not s["ticker"]:
            g["sin_simbolo"] += 1
            continue
        df = daily.get(s["ticker"])
        if df is None or not len(df):
            g["sin_precios_en_Alpaca"] += 1
            continue
        d = pd.Timestamp(s["filing_date"])
        i = int(df.index.searchsorted(d, side="right"))          # primera barra posterior al filing
        seg = df["seg"].values
        if i < 40 or i >= len(df) or seg[i] != seg[i - 1] or seg[i - 40] != seg[i]:
            g["sin_historia_o_hueco"] += 1
            continue
        past = df.iloc[max(0, i - 60):i]
        past = past[past["seg"] == seg[i]]
        if s["shares_out"] <= 0:
            g["sin_acciones_XBRL"] += 1
            continue
        px = past["c"].iloc[-1]
        mcap = px * s["shares_out"]
        adv = (past["c"] * past["v"]).mean()
        if px < 5:
            g["precio<5"] += 1
        elif not (3e8 <= mcap <= 1e10):
            g["capitalizacion_fuera_rango"] += 1
        elif adv < 1e6:
            g["volumen<1M"] += 1
        else:
            g["ok"] += 1
            rows.append({**s.to_dict(), "entry": df.index[i], "mcap": mcap, "small": mcap < 1e9})
    return pd.DataFrame(rows), drop


def simulate(cand, daily, days, hold, k, routine_filter, cost):
    n_col, v_col = ("n_no_rutinarios", "valor_no_rutinarios") if routine_filter else ("n_directivos", "valor")
    c = cand[(cand[n_col] >= k) & (cand[v_col] >= 100000)].sort_values("entry")
    open_pos, ret = [], pd.Series(0.0, index=days)
    trades = 0
    held = set()
    for _, s in c.iterrows():
        e = s["entry"]
        open_pos = [p for p in open_pos if p["exit"] > e]
        held = {p["ticker"] for p in open_pos}
        if len(open_pos) >= SLOTS or s["ticker"] in held:
            continue
        df = daily[s["ticker"]]
        df = df[df.index >= e]
        path = df["c"][df["seg"] == df["seg"].iloc[0]]            # se cierra antes de un hueco > 5 sesiones
        if len(path) < 2:
            continue
        path = path.iloc[: hold + 1]
        exit_day = path.index[-1]
        r = path.pct_change().dropna()
        r = r[r.index.isin(days)]
        side = cost[0] if s["small"] else cost[1]
        ret = ret.add(r.groupby(level=0).sum().reindex(days, fill_value=0.0) / SLOTS)
        if e in ret.index:
            ret.loc[e] -= side / SLOTS
        if exit_day < days[-1] and exit_day in ret.index:                 # salida dentro de la muestra; si no, queda valorada al último cierre
            ret.loc[exit_day] -= side / SLOTS
        open_pos.append({"ticker": s["ticker"], "exit": exit_day})
        trades += 1
    return ret.astype("float64"), trades


def main():
    from data import Data
    D = Data()
    sig = pd.read_csv(os.path.join(HERE, "ref", "insider_signals_is.csv"), dtype={"issuer_cik": str})
    sig = sig[(sig.filing_date >= IS_START) & (sig.filing_date <= IS_END)].copy()
    sig["ticker"] = sig.ticker.fillna("").str.strip('"').str.strip()
    sig.loc[~sig.ticker.str.fullmatch(r"[A-Z][A-Z0-9.]{0,9}"), "ticker"] = ""   # símbolo inválido = sin símbolo
    D.end = datetime(2019, 12, 31, tzinfo=timezone.utc)          # no se piden precios del OOS
    syms = sorted((set(sig.ticker) - {""}) | {"SPY", "IWM"})
    daily = D.daily(syms)
    daily = {s: df[(df.index <= pd.Timestamp(IS_END)) & ~df.index.duplicated()] for s, df in daily.items() if len(df)}      # corte duro: nada del OOS
    daily = {s: df.assign(seg=segment(df)) for s, df in daily.items() if len(df)}
    assert all(df.index.max() <= pd.Timestamp(IS_END) for df in daily.values() if len(df))
    days = daily["SPY"].index[daily["SPY"].index >= IS_START]
    spy = daily["SPY"]["c"].astype("float64").pct_change().reindex(days)
    iwm = daily["IWM"]["c"].astype("float64").pct_change().reindex(days)
    cand, drop = prepare(sig, daily)

    rows, res = [], {}
    for hold, k, rf in VARIANTS:
        for cname, cost in COSTS.items():
            if cname == "validador_30bp" and (hold, k, rf) != PRIMARY:
                continue
            r, n = simulate(cand, daily, days, hold, k, rf, cost)
            eq = (1 + r).cumprod()
            yrs = len(r) / 252
            out = {"operaciones": n, "CAGR": float(eq.iloc[-1] ** (1 / yrs) - 1),
                   "vol": float(r.std() * math.sqrt(252)), "max_DD": float((eq / eq.cummax() - 1).min())}
            for bn, b in (("SPY", spy), ("IWM", iwm)):
                df = pd.DataFrame({"s": r, "m": b}).astype("float64").dropna()
                beta, t = ols_nw(df.s.values, df.m.values)
                out[f"alfa_{bn}"], out[f"t_{bn}"], out[f"beta_{bn}"] = float((1 + beta[0]) ** 252 - 1), float(t[0]), float(beta[1])
            key = f"H={hold}, mín. {k} directivos, {'sin rutinarios' if rf else 'todos'}, coste {cname}"
            res[key] = {**out, "principal": (hold, k, rf) == PRIMARY}
            mark = " **(principal)**" if (hold, k, rf) == PRIMARY else ""
            rows.append(f"| {key}{mark} | {n} | {out['CAGR'] * 100:.1f}% | {out['max_DD'] * 100:.1f}% | "
                        f"{out['alfa_SPY'] * 100:.1f}% | {out['t_SPY']:.2f} | {out['beta_SPY']:.2f} | "
                        f"{out['alfa_IWM'] * 100:.1f}% | {out['t_IWM']:.2f} |")

    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    md, js = os.path.join(outdir, f"insiders_is_{run}.md"), os.path.join(outdir, f"insiders_is_{run}.json")
    if os.path.exists(md) or os.path.exists(js):
        sys.exit("ya existe: no se sobrescribe")
    have = sum(1 for s in set(sig.ticker) if s in daily and len(daily[s]))
    tab = ["| motivo | siguen cotizando | dejaron de cotizar |", "|---|---|---|"]
    for mo in drop["siguen_cotizando"]:
        tab.append(f"| {mo} | {drop['siguen_cotizando'][mo]} | {drop['dejaron_de_cotizar'][mo]} |")
    tot = {g: sum(v.values()) for g, v in drop.items()}
    pct = {g: 1 - drop[g]["ok"] / tot[g] if tot[g] else 0 for g in drop}
    tab.append(f"| % descartado | {pct['siguen_cotizando']:.0%} de {tot['siguen_cotizando']} | "
               f"{pct['dejaron_de_cotizar']:.0%} de {tot['dejaron_de_cotizar']} |")
    tab = ["Descartes por motivo (dejaron de cotizar = sin filings de directivos ni XBRL desde 2025-10; separado por "
           "la condición del Validador sobre el sesgo de supervivencia). Los filtros de precio, capitalización y "
           "volumen son reglas del universo, no pérdida de datos.", "", *tab, ""]
    lines = ["# Compras de directivos (Form 4): BACKTEST dentro de muestra 2016-03 a 2019", "",
             f"Código {sha()}, ejecución {run}. Precios de Alpaca (clave de solo datos) cortados el {IS_END}: el OOS "
             "reservado (2020+) no se ha abierto. Registro N=8, umbral t ≥ 2,73.",
             f"Filings con compras en la muestra: {len(sig)} filas, {sig.ticker.nunique()} tickers; con precios en "
             f"Alpaca: {have}. Candidatos tras filtros de universo: {len(cand)}.", "", *tab,
             "Aviso del registro v2: con menos de ~150 señales operables el resultado solo sirve para comprobar que "
             "todo funciona.", "",
             "| variante | operaciones | CAGR | peor caída | alfa vs SPY | t | beta | alfa vs IWM | t |",
             "|---|---|---|---|---|---|---|---|---|", *rows, ""]
    open(md, "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"tipo": "BACKTEST (dentro de muestra)", "codigo_sha": sha(), "ejecucion": run,
               "script": "backtest/rev16_insiders_is.py", "senales": "backtest/ref/insider_signals_is.csv",
               "corte": IS_END, "variantes": VARIANTS, "principal": PRIMARY, "costes": COSTS,
               "tickers_con_precio": have, "candidatos": len(cand), "descartes": drop,
               "registro": "research/registro/alpaca-2026-12-07-compras-insiders-v2.md (sha256 69329e39...)", "resultados": res},
              open(js, "w"), indent=2, default=str)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
