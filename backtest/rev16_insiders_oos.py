"""
A-INS2: compras de directivos (Form 4), ÚNICO disparo del OOS 2020+ (registro v4).

Registro: research/registro/alpaca-2026-12-07-compras-insiders-v4-oos.md (sha256 6f209727...), aceptado por el
Validador. N=1 (regla principal de v2: 60 sesiones, mín. 2 directivos no rutinarios, ≥100 k$), umbral t ≥ 2,24 en las
dos medidas, con 20 bp por lado; media > 0 con 30 bp; media positiva en ≥4 de 7 años; ≥300 eventos válidos.
Prueba principal: estudio por evento. Rendimiento anormal = rendimiento de la acción en 60 sesiones − costes −
rendimiento medio (pesos iguales) de su cartera de referencia: mismo universo point-in-time en la fecha de entrada,
misma división SIC (primer dígito) y mismo tercil de capitalización; sin la propia acción, sin emisores con señal en
los 60 días anteriores ni con evento vivo. Celda < 10 acciones → solo tercil → todo el universo.
Medidas de error: (i) agrupado por mes de entrada; (ii) cartera mensual en tiempo calendario, Newey-West 3 lags.
Secundarios: las otras 7 variantes, cartera de 10 posiciones frente a SPY e IWM, por año y tercil, deslistadas −30%,
frente a IWM, y 10 bp.
Entradas (backtest/ref/, preparadas en local desde la SEC; sin nombres de personas): insider_signals_oos.csv,
universe_symbols_oos.csv, universe_shares_oos.csv. Precios: Alpaca diario con la clave de solo datos (A 3.1).
Escribe results/rev16/insiders_oos_<run>.md y .json.
"""
import json
import math
import re
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from rev16_insiders_is import ols_nw, prepare, segment, simulate  # noqa: E402
from rev16_momo import sha  # noqa: E402

PX_START = datetime(2019, 6, 1, tzinfo=timezone.utc)
END = "2026-11-30"
SIG_START, SIG_END = "2020-01-01", "2026-08-31"
VARIANTS = [(h, k, rf) for h in (20, 60) for k in (1, 2) for rf in (True, False)]
PRIMARY = (60, 2, True)
COST_SIDE = {"base_20bp": 0.0020, "30bp": 0.0030, "10bp": 0.0010}
T_MIN, MIN_EVENTS = 2.24, 300


def cluster_t(x, groups):
    x = np.asarray(x, float)
    m = x.mean()
    e = x - m
    g = pd.Series(e).groupby(np.asarray(groups)).sum().values
    G, n = len(g), len(x)
    se = math.sqrt((g ** 2).sum() * G / max(G - 1, 1)) / n
    return m, m / se if se > 0 else float("nan")


def nw_mean_t(y, lags=3):
    y = np.asarray(y, float)
    n = len(y)
    e = y - y.mean()
    s = (e ** 2).sum() / n
    for L in range(1, lags + 1):
        s += 2 * (1 - L / (lags + 1)) * (e[L:] * e[:-L]).sum() / n
    se = math.sqrt(s / n)
    return y.mean(), y.mean() / se if se > 0 else float("nan")


def main():
    from data import Data
    ref = os.path.join(HERE, "ref")
    sig = pd.read_csv(os.path.join(ref, "insider_signals_oos.csv"), dtype={"issuer_cik": str})
    uni = pd.read_csv(os.path.join(ref, "universe_symbols_oos.csv"), dtype={"cik": str, "sic": str})
    shr = pd.read_csv(os.path.join(ref, "universe_shares_oos.csv"), dtype={"cik": str})
    sig["issuer_cik"] = sig.issuer_cik.str.zfill(10)
    sig = sig[(sig.filing_date >= SIG_START) & (sig.filing_date <= SIG_END)].copy()
    sig["ticker"] = sig.ticker.fillna("").str.strip('"').str.strip()
    sig.loc[~sig.ticker.str.fullmatch(r"[A-Z][A-Z0-9.]{0,9}"), "ticker"] = ""
    uni["cik"] = uni.cik.str.zfill(10)
    shr["cik"] = shr.cik.str.zfill(10)

    D = Data()
    D.end = datetime(2026, 11, 30, tzinfo=timezone.utc)
    syms = sorted(set(uni.sym) | (set(sig.ticker) - {""}) | {"SPY", "IWM", "BIL"})
    # Run 47857385336 cayó con HTTP 400 "invalid symbol: AXIA3" (ticker extranjero en la SEC) antes de
    # calcular nada. Solo símbolos con forma de ticker de EE. UU.; si Alpaca rechaza alguno más, se quita y se reintenta.
    quitados = sorted(s for s in syms if not re.fullmatch(r"[A-Z]{1,5}(\.[A-Z]{1,2})?", s))   # solo la forma del ticker
    syms = [s for s in syms if s not in set(quitados)]
    from alpaca_api import AlpacaError
    malos = []
    while True:
        try:
            raw = D.daily(syms, start=PX_START)
            break
        except AlpacaError as e:
            m = re.search(r"invalid symbol: ([A-Z0-9.\-/]+)", str(e))
            if not m or m.group(1) not in syms or len(malos) >= 200:
                raise
            malos.append(m.group(1))
            syms.remove(m.group(1))
    print(f"simbolos pedidos {len(syms)}, rechazados por Alpaca {len(malos)}: {malos[:20]}", flush=True)
    raw = {s: df[(df.index <= pd.Timestamp(END)) & ~df.index.duplicated()] for s, df in raw.items() if len(df)}
    grid = raw["SPY"].index[raw["SPY"].index >= pd.Timestamp("2019-06-01")]

    # ---- pares (cik, símbolo) con su periodo; un símbolo reutilizado se asigna al par con más filings
    uni = uni.sort_values("n_filings", ascending=False)
    pairs, taken, dropped = [], defaultdict(list), 0
    for r in uni.itertuples():
        if r.sym not in raw:
            continue
        lo = pd.Timestamp(r.desde) - pd.Timedelta(days=365)
        hi = pd.Timestamp(r.hasta) + pd.Timedelta(days=90)
        if any(not (hi < a or lo > b) for a, b in taken[r.sym]):
            dropped += 1
            continue
        taken[r.sym].append((lo, hi))
        pairs.append((r.cik, r.sym, lo, hi, (r.sic or "")[:1] if isinstance(r.sic, str) else ""))
    N, T = len(pairs), len(grid)
    C = np.full((T, N), np.nan, np.float32)
    ADV = np.full((T, N), np.nan, np.float32)
    F = {h: np.full((T, N), np.nan, np.float32) for h in (20, 60)}
    RET = np.full((T, N), np.nan, np.float32)
    HIST = np.zeros((T, N), bool)
    ENDED = np.zeros((T, N), bool)          # la serie del tramo acaba antes de 60 sesiones
    pos = {d: i for i, d in enumerate(grid)}
    for j, (cik, sym, lo, hi, _) in enumerate(pairs):
        df = raw[sym]
        df = df[(df.index >= lo) & (df.index <= hi)]
        df = df[df.index.isin(grid)]
        if len(df) < 2:
            continue
        seg = segment(df)
        c = df["c"].values.astype(float)
        dv = pd.Series(c * df["v"].values).groupby(seg).transform(lambda x: x.rolling(60, min_periods=20).mean()).values
        idx = np.array([pos[d] for d in df.index])
        k = np.arange(len(df))
        segstart = pd.Series(k).groupby(seg).transform("min").values
        segend = pd.Series(k).groupby(seg).transform("max").values
        C[idx, j] = c
        ADV[idx, j] = dv
        HIST[idx, j] = (k - segstart) >= 40
        for h in (20, 60):
            jj = np.minimum(k + h, segend)
            F[h][idx, j] = c[jj] / c - 1
        ENDED[idx, j] = (k + 60) > segend
        rr = np.r_[np.nan, c[1:] / c[:-1] - 1]
        rr[np.r_[True, seg[1:] != seg[:-1]]] = np.nan
        RET[idx, j] = rr
    # acciones point-in-time (último filed ≤ fecha, ≤ 400 días)
    S = np.full((T, N), np.nan, np.float32)
    by = {c: g.sort_values("filed") for c, g in shr.groupby("cik")}
    gd = grid.values.astype("datetime64[D]")
    for j, p in enumerate(pairs):
        g = by.get(p[0])
        if g is None:
            continue
        fd = pd.to_datetime(g.filed).values.astype("datetime64[D]")
        i = np.searchsorted(fd, gd, side="right") - 1
        ok = i >= 0
        val = np.where(ok, g.shares.values[np.clip(i, 0, None)], np.nan)
        age = np.where(ok, (gd - fd[np.clip(i, 0, None)]).astype(int), 10 ** 6)
        S[:, j] = np.where(age <= 400, val, np.nan)
    # universo en la fecha t con datos hasta t-1 (como prepare(): último cierre antes de la entrada)
    Cp, ADVp, Sp = (np.vstack([np.full((1, N), np.nan, np.float32), M[:-1]]) for M in (C, ADV, S))
    MC = Cp * Sp
    U = (Cp >= 5) & (MC >= 3e8) & (MC <= 1e10) & (ADVp >= 1e6) & HIST & ~np.isnan(F[60]) & ~np.isnan(C)
    TER = np.full((T, N), -1, np.int8)
    for t in range(T):
        m = U[t]
        if m.sum() >= 3:
            q = np.nanquantile(MC[t, m], [1 / 3, 2 / 3])
            TER[t, m] = np.searchsorted(q, MC[t, m], side="right")
    DIV = np.array([p[4] for p in pairs])
    CIK = np.array([p[0] for p in pairs])
    col_of = defaultdict(list)
    for j, p in enumerate(pairs):
        col_of[(p[0], p[1])].append(j)

    # ---- eventos
    fuera = set(quitados) | set(malos)

    def events(hold, k, rf):
        n_col, v_col = ("n_no_rutinarios", "valor_no_rutinarios") if rf else ("n_directivos", "valor")
        s = sig[(sig[n_col] >= k) & (sig[v_col] >= 100000)].sort_values("filing_date")
        out, last_exit, motivos = [], {}, Counter()
        sig_dates = defaultdict(list)
        for r in s.itertuples():
            sig_dates[r.issuer_cik].append(pd.Timestamp(r.filing_date))
        for r in s.itertuples():
            cols = col_of.get((r.issuer_cik, r.ticker), [])
            if r.ticker and r.ticker in fuera:
                motivos["simbolo_quitado_por_filtro_o_rechazo"] += 1
                continue
            if not r.ticker or not cols:
                motivos["sin_simbolo_o_precios"] += 1
                continue
            j = cols[0]
            t = int(grid.searchsorted(pd.Timestamp(r.filing_date), side="right"))
            if t >= T:
                motivos["sin_barra_posterior"] += 1
                continue
            if r.issuer_cik in last_exit and t <= last_exit[r.issuer_cik]:
                motivos["evento_vivo_mismo_emisor"] += 1
                continue
            if not U[t, j]:
                motivos["fuera_de_universo_o_sin_datos"] += 1
                continue
            last_exit[r.issuer_cik] = t + hold
            fd = pd.Timestamp(r.filing_date)
            excl = {c for c, ds in sig_dates.items() if any(fd - pd.Timedelta(days=60) <= d < fd for d in ds)}
            out.append({"t": t, "j": j, "cik": r.issuer_cik, "sigue": int(r.sigue_cotizando), "excl": excl})
            motivos["ok"] += 1
        return out, motivos

    def reference(ev, live):
        t, j = ev["t"], ev["j"]
        bad = np.isin(CIK, list(ev["excl"] | live | {ev["cik"]}))
        base = U[t] & ~bad
        cell = base & (TER[t] == TER[t, j]) & (DIV == DIV[j]) & (DIV[j] != "")
        lvl = "sic_tercil"
        if cell.sum() < 10:
            cell, lvl = base & (TER[t] == TER[t, j]), "tercil"
        if cell.sum() < 10:
            cell, lvl = base, "universo"
        return cell, lvl

    res = {}
    for hold, k, rf in VARIANTS:
        evs, motivos = events(hold, k, rf)
        rows, levels, daily_ar = [], Counter(), []
        live_by_t = defaultdict(set)
        for ev in evs:
            for tt in range(ev["t"], min(ev["t"] + hold, T)):
                live_by_t[tt].add(ev["cik"])
        for ev in evs:
            t, j = ev["t"], ev["j"]
            cell, lvl = reference(ev, live_by_t[t] - {ev["cik"]})
            levels[lvl] += 1
            own, refm = float(F[hold][t, j]), float(np.nanmean(F[hold][t, cell]))
            iwm_col = None
            rows.append({"t": t, "fecha": grid[t], "own": own, "ref": refm, "ended": bool(ENDED[t, j]),
                         "sigue": ev["sigue"], "tercil": int(TER[t, j]), "cells": int(cell.sum())})
            if (hold, k, rf) == PRIMARY:
                h_end = min(t + hold, T - 1)
                o = RET[t + 1:h_end + 1, j].astype(float)
                rm = np.nanmean(RET[t + 1:h_end + 1][:, cell], axis=1)
                ar = np.where(np.isnan(o), 0.0, o) - np.where(np.isnan(rm), 0.0, rm)
                ar[np.isnan(o)] = 0.0
                daily_ar.append((t, h_end, ar))
        E = pd.DataFrame(rows)
        if E.empty:
            res[f"{hold}|{k}|{rf}"] = {"eventos": 0, "motivos": dict(motivos)}
            continue
        E["mes"] = E.fecha.dt.to_period("M").astype(str)
        E["anio"] = E.fecha.dt.year
        iwm = raw["IWM"]["c"].reindex(grid)
        iwm_f = (iwm.shift(-hold) / iwm - 1).values
        E["iwm"] = iwm_f[E.t.values]
        out = {"eventos": len(E), "motivos": dict(motivos), "niveles_referencia": dict(levels),
               "celda_mediana": float(E.cells.median())}
        for cn, cs in COST_SIDE.items():
            ar = E.own - 2 * cs - E.ref
            m, t_ev = cluster_t(ar, E.mes)
            out[cn] = {"media_ar": m, "t_mes_entrada": t_ev}
        ar20 = E.own - 2 * COST_SIDE["base_20bp"] - E.ref
        out["por_anio"] = {int(y): {"n": int(len(g)), "media_ar": float(g.mean())} for y, g in ar20.groupby(E.anio)}
        out["por_tercil"] = {int(y): {"n": int(len(g)), "media_ar": float(g.mean())} for y, g in ar20.groupby(E.tercil)}
        dl = ar20 - 0.30 * (E.ended & (E.sigue == 0))
        out["deslistadas_-30%"] = dict(zip(("media_ar", "t_mes_entrada"), cluster_t(dl, E.mes)))
        ai = E.own - 2 * COST_SIDE["base_20bp"] - E.iwm
        out["frente_a_IWM"] = dict(zip(("media_ar", "t_mes_entrada"), cluster_t(ai.dropna(), E.mes[ai.notna()])))
        if (hold, k, rf) == PRIMARY:
            months = pd.PeriodIndex(grid, freq="M")
            port = defaultdict(list)
            for (t0, t1, ar), cost_m in zip(daily_ar, [None] * len(daily_ar)):
                mm = months[t0 + 1:t1 + 1]
                s = pd.Series(ar, index=mm).groupby(level=0).sum()
                s.loc[months[t0]] = s.get(months[t0], 0.0) - COST_SIDE["base_20bp"]
                if t0 + hold < T:
                    s.loc[months[t1]] = s.get(months[t1], 0.0) - COST_SIDE["base_20bp"]
                for mo, v in s.items():
                    port[mo].append(v)
            ser = pd.Series({mo: np.mean(v) for mo, v in port.items()}).sort_index()
            m_c, t_c = nw_mean_t(ser.values, 3)
            out["calendario"] = {"meses": len(ser), "media_mensual_ar": m_c, "t_nw3": t_c}
            years_pos = sum(1 for v in out["por_anio"].values() if v["media_ar"] > 0)
            t_min = min(out["base_20bp"]["t_mes_entrada"], t_c)
            out["criterio"] = {"t_menor": float(t_min), "t>=2,24": bool(t_min >= T_MIN),
                               "media_30bp>0": bool(out["30bp"]["media_ar"] > 0),
                               "anios_positivos": int(years_pos), ">=4_de_7": bool(years_pos >= 4),
                               ">=300_eventos": bool(len(E) >= MIN_EVENTS)}
            out["criterio"]["APRUEBA"] = bool(all(v for kk, v in out["criterio"].items() if kk not in ("t_menor", "anios_positivos")))
        res[f"{hold}|{k}|{rf}"] = out

    # ---- secundario (a): cartera operable de 10 posiciones (código del IS sin cambios)
    daily = {s: df.assign(seg=segment(df)) for s, df in raw.items() if len(df)}
    cand, drop = prepare(sig[sig.ticker != ""], daily)
    days = grid[grid >= pd.Timestamp(SIG_START)]
    spy = raw["SPY"]["c"].pct_change().reindex(days).astype("float64")
    iwm = raw["IWM"]["c"].pct_change().reindex(days).astype("float64")
    bil = raw["BIL"]["c"].pct_change().reindex(days).fillna(0).astype("float64")
    cart = {}
    for cn in ("base_20bp", "30bp"):
        cs = COST_SIDE[cn]
        r, n = simulate(cand, daily, days, 60, 2, True, (cs, cs))
        eq = (1 + r).cumprod()
        yrs = len(r) / 252
        o = {"operaciones": n, "CAGR": float(eq.iloc[-1] ** (1 / yrs) - 1), "vol": float(r.std() * math.sqrt(252)),
             "max_DD": float((eq / eq.cummax() - 1).min())}
        for bn, b in (("SPY", spy), ("IWM", iwm)):
            df = pd.DataFrame({"s": r - bil, "m": b - bil}).dropna()
            beta, t = ols_nw(df.s.values, df.m.values)
            k_ = o["vol"] / (b.std() * math.sqrt(252))
            sc = (1 + k_ * b + (1 - k_) * bil).cumprod()
            o[f"alfa_{bn}"], o[f"t_{bn}"], o[f"beta_{bn}"] = float(beta[0] * 252), float(t[0]), float(beta[1])
            o[f"{bn}_escalado_CAGR"] = float(sc.iloc[-1] ** (1 / yrs) - 1)
        cart[cn] = o

    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    md, js = os.path.join(outdir, f"insiders_oos_{run}.md"), os.path.join(outdir, f"insiders_oos_{run}.json")
    if os.path.exists(md) or os.path.exists(js):
        sys.exit("ya existe: no se sobrescribe")
    P = res["60|2|True"]
    lines = ["# Compras de directivos: OOS 2020+ (único disparo, registro v4)", "",
             f"Código {sha()}, ejecución {run}. Pares (emisor, símbolo) con precios: {N}; símbolos reutilizados "
             f"descartados: {dropped}. Señales en la ventana: {len(sig)}.", ""]
    if "criterio" in P:
        c = P["criterio"]
        lines += [f"**Principal (60 sesiones, ≥2 no rutinarios):** {P['eventos']} eventos; AR medio con 20 bp "
                  f"{P['base_20bp']['media_ar'] * 100:.2f}% (t por mes {P['base_20bp']['t_mes_entrada']:.2f}); "
                  f"calendario {P['calendario']['media_mensual_ar'] * 100:.2f}%/mes (t NW3 {P['calendario']['t_nw3']:.2f}); "
                  f"30 bp {P['30bp']['media_ar'] * 100:.2f}%; años positivos {c['anios_positivos']}/7. "
                  f"**APRUEBA: {c['APRUEBA']}**", ""]
    lines += ["| variante | eventos | AR 20 bp | t | AR 30 bp | AR 10 bp | vs IWM |", "|---|---|---|---|---|---|---|"]
    for key, o in res.items():
        if not o.get("eventos"):
            lines.append(f"| {key} | 0 | | | | | |")
            continue
        lines.append(f"| {key}{' (principal)' if key == '60|2|True' else ''} | {o['eventos']} | "
                     f"{o['base_20bp']['media_ar'] * 100:.2f}% | {o['base_20bp']['t_mes_entrada']:.2f} | "
                     f"{o['30bp']['media_ar'] * 100:.2f}% | {o['10bp']['media_ar'] * 100:.2f}% | "
                     f"{o['frente_a_IWM']['media_ar'] * 100:.2f}% |")
    pm = res.get("60|2|True", {}).get("motivos", {})
    perd = pm.get("simbolo_quitado_por_filtro_o_rechazo", 0)
    tot = sum(pm.values()) if pm else 0
    lines += ["", f"Símbolos quitados por forma: {len(quitados)}; rechazados por Alpaca: {len(malos)}. "
              f"Señales de la variante principal perdidas por eso: {perd} de {tot} ({perd / tot * 100 if tot else 0:.2f}%)."
              + (" **MÁS DEL 2%: avisar al Validador antes de interpretar.**" if tot and perd / tot > 0.02 else "")]
    lines += ["", "Cartera de 10 posiciones (secundaria): " + json.dumps(cart, default=float)]
    open(md, "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"tipo": "OOS (único disparo)", "codigo_sha": sha(), "ejecucion": run,
               "script": "backtest/rev16_insiders_oos.py",
               "registro": "research/registro/alpaca-2026-12-07-compras-insiders-v4-oos.md (sha256 6f209727...)",
               "claves": "lab.yml solo ALPACA_DATA_* (confirmado por el Alpaca operator; lab.yml @6718182d)",
               "pares": N, "reutilizados_descartados": dropped,
               "simbolos_quitados_por_forma": quitados, "simbolos_rechazados_por_alpaca": malos,
               "senales_perdidas_por_simbolo_principal": {"perdidas": perd, "total": tot}, "resultados": res, "cartera_10": cart,
               "descartes_cartera": drop}, open(js, "w"), indent=2, default=str)
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
