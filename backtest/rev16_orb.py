"""
A-ORB, run 2 de 2 (CÁLCULO): réplica fiel de la ORB de 5 min "stocks in play" (Zarattini, Barbon y Aziz 2024).
Registro: research/registro/alpaca-2026-12-07-orb-fiel.md (aceptado, 5d01bc32). Datos y selección: rev16_orb_datos.py
(una sola implementación; si falta algo en la caché lo completa).

Regla principal: órdenes stop colocadas a las 9:36 en el máximo (vela verde) o el mínimo (roja) de 9:30-9:35 de las 20
de mayor RV (> 1); si la barra de 9:35 ya cruzó el nivel, se descarta. Entrada en max(nivel, apertura de la barra)
(largo) / min (corto). Stop a 0,1 ATR(14) desde la entrada; en la barra de entrada salta si el extremo lo toca
(conservador). Salida al cierre de la barra de 15:59. Tamaño: 1% de riesgo por posición (peso = 0,1 · entrada / ATR),
apalancamiento total del día ≤ 4x (se recorta todo en proporción). Coste por lado: 0,0035 $/acción + media horquilla 605
del símbolo (sin dato, p90 de la tabla) + 1 pb.

Ajuste 2016-01-04..2023-12-29; el run escribe primero orb_ajuste_<run>.json y SOLO calcula el OOS 2024-01-02..2026-11-30
si el ajuste pasa (alfa > 0, t ≥ 1,5, ≥ 500 operaciones, media diaria > 0 con 2 × coste). OOS: t ≥ T_OOS, > 0 con
2 × coste, alfa del mismo signo en 2 de 3 tramos y ninguno con t < −1,5, ningún símbolo > 25% del total.
Informativo (no decide): solo largo, solo corto, top 10, fill optimista, latencia 9:35, solo comisión, 1x, supuestos
del paper (solo comisión + fill optimista + 9:35 + 4x) frente a su Sharpe 2,81, % de cortos con la Rule 201 activa.
Control al azar (§6 bis): las mismas operaciones (dirección, minuto de entrada y de salida, peso) en días al azar del
mismo símbolo y periodo (reserva de 10 días por vida y periodo), 200 sorteos, sin coste; si la mediana de t ≥ 2 se para.
Antifuturo (v1.4): 20 días al azar del ajuste con h/l/c/v diarios y minutos ≥ 9:36 alterados; la selección y las
órdenes no pueden cambiar. Canario: una variante que usa el cierre de hoy SÍ debe cambiar (si no, el test no sirve).
Escribe results/rev16/orb_<run>.md/.json (+ orb_ajuste_<run>.json); no sobrescribe.
"""
import json
import math
import os
import sys
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import rev16_orb_datos as OD  # noqa: E402
import rev16_orb_cobertura as COB  # noqa: E402
from boot_risk import boot_sharpe_dd  # noqa: E402
from rev16_momo import sha  # noqa: E402
from rev16_var_faseA import alpha, nw_t  # noqa: E402

# Se fija ANTES del run y se apunta en research/registro/LOG.md: 1.645 si A-INV no abre su OOS (N = 1), 1.96 si lo abre.
T_OOS = 1.645  # A-INV no abre su OOS (ajuste no pasa, run 47939711245): N = 1
T_FIT, MIN_OPS, CAP, COMM, DERIVA, STOP_K = 1.5, 500, 4.0, 0.0035, 0.0001, 0.1
PAPER_SHARPE = 2.81
N_DRAWS, N_ANTI = 200, 20
ETIQUETA = "réplica de un paper publicado (ajuste = periodo del paper, ya visto por sus autores); OOS = 2024+"


def costes():
    t = pd.read_csv(os.path.join(HERE, "ref", "orb_605_media_horquilla.csv"), comment="#")
    return dict(zip(t.symbol, t.media_horquilla_pb / 1e4)), float(np.quantile(t.media_horquilla_pb, 0.9) / 1e4)


# ------------------------------------------------------------------ simulación de una orden
def order_alive(df, d, level, place):
    """¿La orden sigue viva al colocarla? (si la barra de 9:35 ya cruzó el nivel antes de las 9:36, se descarta)."""
    if place <= 575:
        return True
    pre = df[(df.index >= 575) & (df.index < place)]
    if not len(pre):
        return True
    return not ((pre["h"] > level).any() if d > 0 else (pre["l"] < level).any())


def simulate(df, d, level, atr, place=576, conservative=True):
    """Una orden stop del día. Devuelve None si no se activa; si no, entrada, salida y minutos."""
    if df is None or not len(df) or not order_alive(df, d, level, place):
        return None
    m = df.index.to_numpy()
    o, h, l, c = (df[k].to_numpy() for k in "ohlc")
    live = np.nonzero((m >= place) & (m < 960))[0]
    hit = live[(h[live] > level) if d > 0 else (l[live] < level)]
    if not len(hit):
        return None
    j = hit[0]
    entry = max(level, o[j]) if d > 0 else min(level, o[j])
    stop = entry - d * STOP_K * atr
    ex, exm = None, None
    first = (l[j] <= stop if d > 0 else h[j] >= stop) if conservative else (c[j] <= stop if d > 0 else c[j] >= stop)
    if first:
        ex, exm = stop, m[j]
    else:
        for k in range(j + 1, len(m)):
            if m[k] >= 960:
                break
            if (l[k] <= stop) if d > 0 else (h[k] >= stop):
                ex = min(stop, o[k]) if d > 0 else max(stop, o[k])
                exm = m[k]
                break
    if ex is None:
        last = np.nonzero(m <= 959)[0][-1]
        ex, exm = c[last], m[last]
    return {"entry": float(entry), "exit": float(ex), "entry_m": int(m[j]), "exit_m": int(exm),
            "lo_before": float(np.min(l[:j + 1])), "hi_before": float(np.max(h[:j + 1]))}


def run_trades(sel, syms, M, variants):
    """Una pasada por días (minutos cargados día a día). variants: {nombre: (place, conservative)}."""
    out = {v: [] for v in variants}
    for d, g in sel.groupby("date"):
        mins = OD.load_minutes(int(d))
        for r in g.itertuples():
            df = mins.get(r.j)
            for v, (place, cons) in variants.items():
                x = simulate(df, r.dir, r.level, r.atr, place, cons)
                if x:
                    out[v].append({"date": int(d), "t": r.t, "j": r.j, "sym": syms[r.j], "dir": r.dir, "rank": r.rank,
                                   "atr": r.atr, **x})
    cols = ["date", "t", "j", "sym", "dir", "rank", "atr", "entry", "exit", "entry_m", "exit_m", "lo_before", "hi_before"]
    return {v: pd.DataFrame(x, columns=cols) for v, x in out.items()}


def add_ssr(t, M):
    """Rule 201 activa en un corto: hoy, antes de la entrada, mínimo ≤ 90% del cierre anterior, o ayer igual."""
    c, F, life = M["c"], M["F"], M["life"]
    flags = []
    for r in t.itertuples():
        col = np.nonzero(~np.isnan(c[:r.t, r.j]))[0]
        if len(col) < 2 or life[col[-1], r.j] != life[r.t, r.j]:
            flags.append(False)
            continue
        p1, p2 = col[-1], col[-2]
        prev_c = c[p1, r.j] * F[p1, r.j] / F[r.t, r.j]
        f = r.lo_before <= 0.9 * prev_c or (M["l"][p1, r.j] <= 0.9 * c[p2, r.j] * F[p2, r.j] / F[p1, r.j])
        flags.append(bool(f))
    t["ssr"] = flags
    return t


# ------------------------------------------------------------------ cartera y estadísticos
def net_returns(t, cmap, p90, mult=1.0, comm_only=False):
    def side(px):
        hs = 0.0 if comm_only else t["sym"].map(cmap).fillna(p90).to_numpy() + DERIVA
        return mult * (COMM / px + hs)
    e, x, d = t["entry"].to_numpy(), t["exit"].to_numpy(), t["dir"].to_numpy()
    return d * (x - e) / e - side(e) - side(x) * x / e


def weights(t, cap):
    """Tope de `cap` x en orden de activación (punto 7 del Validador, sin futuro): cada operación recibe como mucho
    la capacidad que queda en el día; los empates del mismo minuto se reparten en proporción. La capacidad usada no
    se libera al salir (conservador)."""
    w0 = 0.01 / STOP_K * t["entry"].to_numpy() / t["atr"].to_numpy()     # 1% de riesgo / (0,1 ATR), en nocional
    w = w0.copy()
    if not len(t):
        return w, {"dias_con_recorte_frac": 0.0, "ops_a_cero": 0, "ops_recortadas": 0, "factor_medio": 1.0}
    dates, mins = t["date"].to_numpy(), t["entry_m"].to_numpy()
    order = np.lexsort((mins, dates))
    days_cut, n_days = 0, 0
    i, n = 0, len(order)
    while i < n:
        d = dates[order[i]]
        j = i
        while j < n and dates[order[j]] == d:
            j += 1
        n_days += 1
        used, cut = 0.0, False
        k = i
        while k < j:
            m = mins[order[k]]
            q = k
            while q < j and mins[order[q]] == m:
                q += 1
            idx = order[k:q]
            g = w0[idx].sum()
            room = max(cap - used, 0.0)
            if g > room:
                w[idx] = w0[idx] * (room / g if g > 0 else 0.0)
                cut = True
            used += w[idx].sum()
            k = q
        days_cut += cut
        i = j
    f = np.divide(w, w0, out=np.ones_like(w), where=w0 > 0)
    return w, {"dias_con_recorte_frac": days_cut / n_days, "ops_a_cero": int((w <= 0).sum()),
               "ops_recortadas": int((f < 1 - 1e-12).sum()), "factor_medio": float(f.mean())}


def portfolio(t, ret, dates, cap):
    w, rec = weights(t, cap)
    r = pd.Series(w * ret).groupby(t["date"].to_numpy()).sum()
    r.index = pd.to_datetime(r.index.astype(str))
    return r.reindex(dates).fillna(0.0), w, rec


def stats(t, ret, dates, spy_r, rf, cap):
    if not len(t):
        return {"operaciones": 0}
    r, w, rec = portfolio(t, ret, dates, cap)
    a = alpha(r, spy_r, rf, 5)
    s = spy_r.reindex(r.index).fillna(0)
    f = rf.reindex(r.index).fillna(0)
    diff = (r - (a["k"] * s + (1 - a["k"]) * f)).to_numpy()
    contrib = pd.Series(w * ret).groupby(t["sym"].to_numpy()).sum()
    tot = contrib.sum()
    return {**a, "operaciones": int(len(t)), "media_diaria_pb": float(r.mean() * 1e4),
            "Sharpe": float(r.mean() / r.std() * math.sqrt(252)) if r.std() > 0 else 0.0,
            "acierto": float((ret > 0).mean()), "ret_medio_op_pb": float(np.mean(ret) * 1e4),
            "tramos_t_alfa": [nw_t(x, 5) for x in np.array_split(diff, 3)],
            "simbolo_max_frac": float(contrib.max() / tot) if tot > 0 else None,
            "simbolo_max": str(contrib.idxmax()) if tot > 0 else None,
            "recorte_4x": rec, "bootstrap": boot_sharpe_dd(r.values, 1)}


def block(T, dates, spy_r, rf, cmap, p90):
    """T: {variante: trades}. Principal + 2x coste + informativos."""
    tp = T["principal"]
    out = {"principal": stats(tp, net_returns(tp, cmap, p90), dates, spy_r, rf, CAP),
           "coste_2x": stats(tp, net_returns(tp, cmap, p90, 2.0), dates, spy_r, rf, CAP)}
    inf = {}
    if len(tp):
        for nm, mask in (("solo_largo", tp["dir"] > 0), ("solo_corto", tp["dir"] < 0), ("top_10", tp["rank"] < 10)):
            x = tp[mask.to_numpy()].reset_index(drop=True)
            inf[nm] = stats(x, net_returns(x, cmap, p90), dates, spy_r, rf, CAP)
        inf["solo_comision"] = stats(tp, net_returns(tp, cmap, p90, comm_only=True), dates, spy_r, rf, CAP)
        inf["sin_coste"] = stats(tp, net_returns(tp, cmap, p90, 0.0), dates, spy_r, rf, CAP)
        inf["1x"] = stats(tp, net_returns(tp, cmap, p90), dates, spy_r, rf, 1.0)
        inf["cortos_con_rule201_frac"] = float(tp.loc[tp["dir"] < 0, "ssr"].mean()) if (tp["dir"] < 0).any() else None
    for v in ("fill_optimista", "latencia_935"):
        x = T[v]
        inf[v] = stats(x, net_returns(x, cmap, p90), dates, spy_r, rf, CAP)
    x = T["paper"]
    inf["supuestos_paper"] = stats(x, net_returns(x, cmap, p90, comm_only=True), dates, spy_r, rf, CAP)
    inf["supuestos_paper"]["sharpe_paper"] = PAPER_SHARPE
    out["informativo"] = inf
    return out


VARIANTS = {"principal": (576, True), "fill_optimista": (576, False), "latencia_935": (575, True),
            "paper": (575, False)}


# ------------------------------------------------------------------ control al azar
def random_control(tp, pool, periodo, dates, seed):
    """Mismas operaciones (dirección, minutos de entrada y salida, peso) en días al azar del mismo símbolo y periodo."""
    if not len(tp):
        return {"sorteos": 0}
    w, _ = weights(tp, CAP)
    tp = tp.assign(w=w)
    P = pool[pool["periodo"] == periodo]
    days_by_j = {j: g["date"].to_numpy() for j, g in P.groupby("j")}
    # candidates: pool days + other selected days of the same symbol in the period
    for j, g in tp.groupby("j"):
        days_by_j[j] = np.unique(np.concatenate([days_by_j.get(j, np.array([], int)), g["date"].to_numpy()]))
    need = {}
    cand = []
    for i, r in enumerate(tp.itertuples()):
        ds = days_by_j.get(r.j, np.array([], int))
        ds = ds[ds != r.date]
        cand.append(ds)
        for d in ds:
            need.setdefault(int(d), []).append((i, r.j))
    R = [dict() for _ in range(len(tp))]
    em, xm, dr = tp["entry_m"].to_numpy(), tp["exit_m"].to_numpy(), tp["dir"].to_numpy()
    for d, lst in need.items():
        mins = OD.load_minutes(d)
        for i, j in lst:
            df = mins.get(j)
            if df is None or not len(df):
                continue
            m = df.index.to_numpy()
            a = np.searchsorted(m, em[i])
            b = np.searchsorted(m, xm[i], side="right") - 1
            if a >= len(m) or b < a:
                continue
            e, x = df["o"].to_numpy()[a], df["c"].to_numpy()[b]
            R[i][d] = dr[i] * (x - e) / e
    rng = np.random.default_rng(seed)
    ts, usable = [], np.array([len(x) > 0 for x in R])
    dts = tp["date"].to_numpy()
    for _ in range(N_DRAWS):
        ret = np.zeros(len(tp))
        for i in np.nonzero(usable)[0]:
            ks = list(R[i])
            ret[i] = R[i][ks[rng.integers(len(ks))]]
        r = pd.Series(tp["w"].to_numpy() * ret)[usable].groupby(dts[usable]).sum()
        r.index = pd.to_datetime(r.index.astype(str))
        ts.append(nw_t(r.reindex(dates).fillna(0.0).values, 5))
    med = float(np.nanmedian(ts))
    return {"sorteos": N_DRAWS, "ops_con_dia_al_azar_frac": float(usable.mean()), "t_mediana_bruta": med,
            "t_p95": float(np.nanquantile(ts, 0.95)), "parar": bool(med >= 2)}


# ------------------------------------------------------------------ antifuturo + canario
def anti_future(ctx):
    cal, t_from = ctx["cal"], ctx["t_from"]
    fit_t = np.nonzero((cal >= OD.ymd(OD.D_FIT0)) & (cal <= OD.ymd(OD.D_FIT1)))[0]
    fit_t = fit_t[fit_t > t_from + 20]
    rng = np.random.default_rng(OD.SEED + 1)
    pick = []                                                    # separados > 30 sesiones: alterar un día cambia,
    for t in rng.permutation(fit_t):                             # con razón, las medias de los 14 días siguientes
        if all(abs(int(t) - q) > 30 for q in pick):
            pick.append(int(t))
        if len(pick) == N_ANTI:
            break
    days = sorted(int(cal[t]) for t in pick)
    M2, _ = OD.build_panel(ctx["syms"], cal, perturb=set(days))
    U2 = OD.universe(M2, ctx["excl"])
    RV2 = OD.rel_volume(M2, U2, ctx["V"])
    sel, M = ctx["sel"], ctx["M"]
    cambios, canario, ordenes = 0, 0, 0
    for d in days:
        t = int(np.searchsorted(cal, d))
        s1 = sel[sel["date"] == d][["j", "dir", "level"]].reset_index(drop=True)
        s2 = OD.select(M2, U2, RV2, cal, t, t_to=t + 1)
        s2 = s2[s2["date"] == d][["j", "dir", "level"]].reset_index(drop=True)
        cambios += int(not s1.equals(s2))
        # canario: dirección por el cierre diario de hoy (futuro) -> debe cambiar al alterar el cierre
        j = s1["j"].to_numpy()
        can1 = np.sign(M["c"][t, j] - M["o"][t, j])
        can2 = np.sign(M2["c"][t, j] - M2["o"][t, j])
        canario += int(not np.array_equal(can1, can2))
        # órdenes: minutos ≥ 9:36 alterados no cambian si la orden sigue viva a las 9:36
        mins = OD.load_minutes(d)
        for r in sel[sel["date"] == d].itertuples():
            df = mins.get(r.j)
            if df is None or not len(df):
                continue
            df2 = df.copy()
            late = df2.index >= 576
            df2.loc[late, ["o", "h", "l", "c"]] *= rng.uniform(0.5, 1.5, size=(late.sum(), 1))
            ordenes += int(order_alive(df, r.dir, r.level, 576) != order_alive(df2, r.dir, r.level, 576))
    del M2, U2, RV2
    return {"dias": days, "dias_con_seleccion_cambiada": cambios, "ordenes_cambiadas": ordenes,
            "canario_detectado_dias": canario, "pasa": bool(cambios == 0 and ordenes == 0 and canario > 0)}


# ------------------------------------------------------------------ main
def main():
    if T_OOS is None:
        sys.exit("T_OOS sin fijar: se fija tras A-INV y se apunta en LOG antes del run")
    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    md, js, ja = (os.path.join(outdir, f"{p}_{run}.{e}") for p, e in (("orb", "md"), ("orb", "json"), ("orb_ajuste", "json")))
    if any(os.path.exists(x) for x in (md, js, ja)):
        sys.exit("ya existe: no se sobrescribe")
    try:
        ctx = OD.prepare()
    except OD.OutOfTime:
        sys.exit("datos incompletos: se acabó el presupuesto de tiempo bajando datos (nada calculado)")
    rec = OD.recuentos(ctx)
    print(f"datos listos en {(time.time() - OD.T0) / 60:.0f} min", flush=True)
    try:                                                          # puerta de supervivencia ANTES de calcular nada
        cob = COB.cobertura()
    except OD.OutOfTime:
        sys.exit("datos incompletos: se acabó el presupuesto de tiempo midiendo la cobertura (nada calculado)")
    print(f"COBERTURA: {json.dumps({k: v for k, v in cob.items() if k != 'no_cubiertas'}, default=str)}", flush=True)
    superv = "cobertura de bajas >= 90%" if cob.get("pasa_puerta") else "con sesgo de supervivencia (como mucho informativo)"
    from data import Data
    ref = Data().daily(["SPY", "BIL"])
    spy_r = ref["SPY"]["c"].pct_change().dropna()
    rf = ref["BIL"]["c"].pct_change().reindex(spy_r.index).fillna(0)
    cmap, p90 = costes()
    syms, M, sel, pool = ctx["syms"], ctx["M"], ctx["sel"], ctx["pool"]

    anti = anti_future(ctx)
    print(f"antifuturo: {anti}", flush=True)

    def period(d0, d1, per, seed):
        s = sel[(sel["date"] >= OD.ymd(d0)) & (sel["date"] <= OD.ymd(d1))]
        T = run_trades(s, syms, M, VARIANTS)
        T["principal"] = add_ssr(T["principal"], M)
        dates = spy_r.index[(spy_r.index >= pd.Timestamp(d0)) & (spy_r.index <= pd.Timestamp(d1))]
        res = block(T, dates, spy_r, rf, cmap, p90)
        res["control_al_azar"] = random_control(T["principal"], pool, per, dates, seed)
        res["ordenes_seleccionadas"] = int(len(s))
        return res

    fit = period(OD.D_FIT0, OD.D_FIT1, "ajuste", 1)
    p, p2 = fit["principal"], fit["coste_2x"]
    pasa = bool(p.get("alfa_anual", -1) > 0 and p.get("t_nw", 0) >= T_FIT and p.get("operaciones", 0) >= MIN_OPS
                and p2.get("media_diaria_pb", -1) > 0 and anti["pasa"] and not fit["control_al_azar"].get("parar"))
    head = {"tipo": "A-ORB", "etiqueta": ETIQUETA, "codigo_sha": sha(), "ejecucion": run, "registro": OD.REGISTRO,
            "t_oos": T_OOS, "supervivencia": superv, "cobertura_bajas_sp": cob,
            "supervivencia_recuentos_run1": rec["etiqueta_supervivencia"], "recuentos": rec, "antifuturo": anti}
    json.dump({**head, "ajuste": fit, "pasa_ajuste": pasa}, open(ja, "w"), indent=1, default=str)
    print(f"AJUSTE ESCRITO ANTES DEL OOS: {os.path.basename(ja)} pasa={pasa}", flush=True)
    res = {"ajuste_2016_2023": fit, "pasa_ajuste": pasa, "supervivencia": superv}
    if pasa and not cob.get("pasa_puerta"):
        res["oos_2024"] = "no calculado: la puerta de supervivencia no pasa (ajuste solo informativo)"
    elif pasa:                                                     # una sola mirada al OOS, solo si el ajuste pasa
        oos = period(OD.D_OOS0, OD.D_END, "oos", 2)
        o, o2 = oos["principal"], oos["coste_2x"]
        tr = o.get("tramos_t_alfa", [])
        res["oos_2024"] = oos
        res["aprueba_oos"] = bool(o.get("t_nw", 0) >= T_OOS and o2.get("media_diaria_pb", -1) > 0
                                  and sum(x > 0 for x in tr) >= 2 and min(tr) > -1.5
                                  and (o.get("simbolo_max_frac") or 1) <= 0.25
                                  and not oos["control_al_azar"].get("parar"))
    else:
        res["oos_2024"] = "no calculado: el ajuste no pasa"
    json.dump({**head, "resultados": res}, open(js, "w"), indent=1, default=str)

    L = [f"# A-ORB: réplica fiel de la ORB 5 min (Zarattini-Barbon-Aziz), código {sha()}, ejecución {run}", "",
         f"Etiqueta: {ETIQUETA}. Supervivencia: {superv} (bajas del S&P 500/400/600 cubiertas: "
         f"{cob.get('cubiertas')} de {cob.get('cuentan')} = {cob.get('cobertura', 0):.0%}; puerta {COB.PUERTA:.0%}). "
         f"T_OOS = {T_OOS}.", "",
         f"Cobertura por año: {json.dumps(cob.get('por_anio'), ensure_ascii=False)}", "",
         f"Cobertura por motivo: {json.dumps(cob.get('por_motivo'), ensure_ascii=False)}", "",
         f"Antifuturo: {json.dumps({k: v for k, v in anti.items() if k != 'dias'})}", "",
         "| periodo | caso | operaciones | media diaria (pb) | alfa anual | t NW5 | Sharpe | CAGR | caída máx. |",
         "|---|---|---|---|---|---|---|---|---|"]

    def row(per, nm, s):
        if s.get("operaciones"):
            L.append(f"| {per} | {nm} | {s['operaciones']} | {s['media_diaria_pb']:.2f} | {s['alfa_anual']:.1%} | "
                     f"{s['t_nw']:.2f} | {s['Sharpe']:.2f} | {s['cagr']:.1%} | {s['max_dd']:.1%} |")
    for per in ("ajuste_2016_2023", "oos_2024"):
        if isinstance(res.get(per), dict):
            b = res[per]
            row(per, "principal", b["principal"])
            row(per, "coste 2x", b["coste_2x"])
            for k, s in b["informativo"].items():
                if isinstance(s, dict):
                    row(per, f"(inf.) {k}", s)
            L.append(f"| {per} | control al azar | {json.dumps(b['control_al_azar'])} |")
            L.append(f"| {per} | tope 4x (principal) | {json.dumps(b['principal'].get('recorte_4x'))} |")
    L += ["", f"Pasa el ajuste: {pasa}. OOS: {res.get('aprueba_oos', res['oos_2024'])}"]
    open(md, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
