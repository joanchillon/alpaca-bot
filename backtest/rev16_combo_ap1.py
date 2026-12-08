"""COMBO ronda 1, pila A-P1: IBS en SPY con más tamaño cuando el VIX de t-1 está alto (Nagel 2012).

Registro: research/registro/alpaca-2026-12-08-combo-r1-AP1.md (v1, sha256 433215d162a1840f...), aceptado por el Validador.
Uso (una sola orden; la puerta solo se calcula si pasa el ajuste, y está cerrado aquí en el código):
    python -I rev16_combo_ap1.py <dir yahoo SPY/QQQ/IWM/DIA/BIL/^IRX> <dir yahoo ^VIX> <salida> <run>
Capas fijas: S = IBS viva (entra al cierre con IBS < 0,2, sale al cierre con IBS > 0,8; fuera = T-bills).
T = peso 1 si el cierre de ^VIX del día anterior a la entrada está en el tercio alto (percentil >= 2/3) de sus
252 sesiones (ventana = los 252 últimos cierres con fecha < fecha de entrada, incluido t-1); si no, 2/3. El peso
se fija al entrar y no cambia hasta la salida. 1 variante. Señal y fill al cierre. 5 pb por lado (puerta: 10 pb).
Ablación: d = (r_pila - rf) - k (r_S - rf), k = vol exceso pila / vol exceso S en el AJUSTE (congelado); t NW(5).
"""
import hashlib
import json
import math
import os
import sys
from statistics import NormalDist

import numpy as np
import pandas as pd

AJUSTE = ("1993-01-29", "2003-12-31")
PUERTA = ("2004-01-02", "2013-12-31")
ROBUSTEZ = ["QQQ", "IWM", "DIA"]
N_CTRL, N_BOOT, BLOQUE, SEED = 200, 1000, 20, 20261208
LAGS = 5
REGISTRO = "research/registro/alpaca-2026-12-08-combo-r1-AP1.md (v1, sha256 433215d162a1840f28f9e194e73eb67df3d622ce65599543a97a900e3023675c)"
W_ALTO, W_BAJO, PCT = 1.0, 2.0 / 3.0, 2.0 / 3.0


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def load(d, s, end):
    j = json.load(open(os.path.join(d, s + ".json")))["chart"]["result"][0]
    q = j["indicators"]["quote"][0]
    idx = pd.to_datetime(j["timestamp"], unit="s").normalize()
    df = pd.DataFrame({k: q[n] for k, n in zip("hlc", ["high", "low", "close"])}, index=idx)
    if "adjclose" in j["indicators"]:
        df = df.mul(pd.Series(j["indicators"]["adjclose"][0]["adjclose"], index=idx) / df["c"], axis=0)
    df = df[~df.index.duplicated(keep="last")].dropna()
    return df[df.index <= end]


def state(entry, exit_):
    e, x = np.asarray(entry, bool), np.asarray(exit_, bool)
    pos, out = 0, np.zeros(len(e))
    for i in range(len(e)):
        if pos == 0 and e[i]:
            pos = 1
        elif pos == 1 and x[i]:
            pos = 0
        out[i] = pos
    return out


def ibs_state(df):
    c = df["c"]
    ibs = ((c - df["l"]) / (df["h"] - df["l"]).replace(0, np.nan)).fillna(0.5)
    return pd.Series(state(ibs < 0.2, ibs > 0.8), index=c.index)


class FugaVIX(Exception):
    pass


def vix_weight(days, vix, lag=1):
    """Peso T para una entrada en cada fecha de `days`. lag=1: VIX con fecha < entrada (regla). lag=0: canario.
    Devuelve (pesos, fechas del VIX usadas). La comprobación de fechas está en check_dates()."""
    v = vix.dropna().sort_index()
    vd, vv = v.index.to_numpy(), v.to_numpy()
    w, used = np.full(len(days), np.nan), np.full(len(days), np.datetime64("NaT"), dtype="datetime64[ns]")
    for i, t in enumerate(days.to_numpy()):
        j = np.searchsorted(vd, t, side="left" if lag == 1 else "right") - 1   # último VIX con fecha < t (o <= t)
        if j < 251:
            continue
        win = vv[j - 251:j + 1]
        pct = float((win <= vv[j]).mean())
        w[i] = W_ALTO if pct >= PCT else W_BAJO
        used[i] = vd[j]
    return pd.Series(w, index=days), pd.Series(used, index=days)


def check_dates(entry_days, used):
    u = used.reindex(entry_days)
    bad = (u.isna()) | (u >= entry_days.to_series())
    if bad.any():
        raise FugaVIX(f"{int(bad.sum())} entradas usan un VIX con fecha >= la entrada (o sin VIX)")


def pile_weights(S, wT):
    """Peso fijado en el día de entrada (cierre) y mantenido hasta la salida."""
    s, w, out, cur = S.to_numpy(), wT.reindex(S.index).to_numpy(), np.zeros(len(S)), 0.0
    for i in range(len(s)):
        if s[i] == 0:
            cur = 0.0
        elif cur == 0.0:
            cur = w[i] if not np.isnan(w[i]) else np.nan
        out[i] = cur
    return pd.Series(out, index=S.index)


def entry_days(S):
    return S.index[(S > 0) & (S.shift().fillna(0) == 0)]


def returns(w, ret, rf, cost):
    w = w.fillna(0.0)
    held = w.shift().fillna(0.0)
    return held * ret + (1 - held) * rf - w.diff().abs().fillna(0.0) * cost


def nw_t(x, lags=LAGS):
    x = np.asarray(x, float)
    x = x[~np.isnan(x)]
    n, e = len(x), x - x.mean()
    v = e @ e / n
    for L in range(1, lags + 1):
        v += 2 * (1 - L / (lags + 1)) * (e[L:] @ e[:-L]) / n
    return float(x.mean() / math.sqrt(v / n)) if v > 0 else float("nan")


def stats(r, rf):
    ex = r - rf
    eq = (1 + r).cumprod()
    return {"exceso_anual": float(ex.mean() * 252), "sharpe": float(ex.mean() / ex.std() * math.sqrt(252)),
            "cagr": float(eq.iloc[-1] ** (252 / len(r)) - 1), "vol": float(r.std() * math.sqrt(252)),
            "caida_max": float((eq / eq.cummax() - 1).min())}


def alpha_spy(r, spy, rf):
    ex, sx = r - rf, spy - rf
    k = ex.std() / sx.std()
    d = ex - k * sx
    return {"alfa_spy_anual": float(d.mean() * 252), "t_spy_nw5": nw_t(d.values), "k_spy": float(k)}


def ablation(rp, rs, rf, k):
    d = (rp - rf) - k * (rs - rf)
    return d, {"mejora_anual": float(d.mean() * 252), "t_nw5": nw_t(d.values), "k": float(k)}


def trade_share(d, w):
    """Mayor contribución de una operación a la mejora total (fracción). Día de salida incluido en la operación."""
    held = w.fillna(0).shift().fillna(0) > 0
    tid = ((w.fillna(0) > 0) & (w.fillna(0).shift().fillna(0) == 0)).cumsum()
    tid = tid.shift().fillna(0).where(held)
    by = d.groupby(tid.reindex(d.index)).sum()
    tot = float(d.sum())
    return float(by.max() / tot) if tot > 0 and len(by) else float("nan")


def psr(r, rf, n_trials=1):
    """Sharpe deflactado (Bailey-López de Prado) con n_trials; con 1 prueba = PSR frente a 0. Diario."""
    ex = (r - rf).dropna().to_numpy()
    T, sr = len(ex), ex.mean() / ex.std()
    g3 = float(pd.Series(ex).skew())
    g4 = float(pd.Series(ex).kurt()) + 3
    nd = NormalDist()
    sr0 = 0.0
    if n_trials > 1:
        em = 0.5772156649
        sr0 = math.sqrt(1.0 / T) * ((1 - em) * nd.inv_cdf(1 - 1 / n_trials) + em * nd.inv_cdf(1 - 1 / (n_trials * math.e)))
    z = (sr - sr0) * math.sqrt(T - 1) / math.sqrt(1 - g3 * sr + (g4 - 1) / 4 * sr ** 2)
    return float(nd.cdf(z))


def boot_sharpe(r, rf, rng):
    ex = (r - rf).dropna().to_numpy()
    n, out = len(ex), []
    nb = int(math.ceil(n / BLOQUE))
    for _ in range(N_BOOT):
        st = rng.integers(0, n - BLOQUE + 1, nb)
        x = np.concatenate([ex[s:s + BLOQUE] for s in st])[:n]
        out.append(x.mean() / x.std() * math.sqrt(252))
    return [float(np.percentile(out, 2.5)), float(np.percentile(out, 97.5))]


def ctrl_T_random(S, wT, ent, ret, rf, rs, k, days, cost, rng):
    """(a) Tercio 'alto' al azar con la misma fracción de entradas a peso 1."""
    w_ent = wT.reindex(ent).to_numpy()
    n_hi = int((w_ent == W_ALTO).sum())
    ts = []
    for _ in range(N_CTRL):
        fake = np.full(len(ent), W_BAJO)
        fake[rng.choice(len(ent), n_hi, replace=False)] = W_ALTO
        wf = pd.Series(np.nan, index=S.index)
        wf.loc[ent] = fake
        rp = returns(pile_weights(S, wf), ret, rf, cost).reindex(days)
        ts.append(ablation(rp, rs, rf.reindex(days), k)[1]["t_nw5"])
    ts = np.array(ts)
    return {"sorteos": N_CTRL, "t_mediana": float(np.median(ts)), "frac_t_ge_2": float((ts >= 2).mean()),
            "para": bool(np.median(ts) >= 2)}


def ctrl_S_random(wp, ret, rf, rs, k, cost, rng):
    """(b) Entradas de S al azar con la misma exposición: mismas duraciones y mismos pesos que las operaciones reales."""
    on = (wp.fillna(0) > 0).astype(int).to_numpy()
    starts = np.nonzero(np.diff(np.r_[0, on]) == 1)[0]
    ends = np.nonzero(np.diff(np.r_[on, 0]) == -1)[0]
    durs = ends - starts + 1
    vals = wp.fillna(0).to_numpy()
    n, ts = len(on), []
    for _ in range(N_CTRL):
        x = np.zeros(n)
        order = rng.permutation(len(durs))
        free = n - durs.sum()
        gaps = np.sort(rng.integers(0, free + 1, len(durs)))
        pos = 0
        for g, i in zip(np.diff(np.r_[0, gaps]), order):
            pos += g
            x[pos:pos + durs[i]] = vals[starts[i]:starts[i] + durs[i]]
            pos += durs[i]
        rp = returns(pd.Series(x, index=wp.index), ret, rf, cost)
        ts.append(ablation(rp, rs, rf, k)[1]["t_nw5"])
    ts = np.array(ts)
    return {"sorteos": N_CTRL, "t_mediana": float(np.median(ts)), "frac_t_ge_2": float((ts >= 2).mean()),
            "para": bool(np.median(ts) >= 2)}


def rf_series(ydir, idx, fin):
    bil = load(ydir, "BIL", fin)["c"].pct_change()
    irx = load(ydir, "^IRX", fin)["c"].reindex(idx).ffill().shift() / 100 / 252
    if len(bil.dropna()):
        first = bil.dropna().index[0]
        rf = bil.reindex(idx).where(idx >= first).fillna(irx)
    else:
        first, rf = None, irx
    return rf, first


def build(df, vix, rf_full, cost):
    """Pila y S sobre toda la historia hasta `fin` (ya recortada). Devuelve dict con pesos y rendimientos."""
    S = ibs_state(df)
    wT, used = vix_weight(df.index, vix, lag=1)
    ent = entry_days(S)
    ent_ok = ent[~wT.reindex(ent).isna()]
    wp = pile_weights(S, wT)
    ret = df["c"].pct_change()
    rf = rf_full.reindex(df.index).fillna(0.0)
    return {"S": S, "wT": wT, "used": used, "ent": ent_ok, "wp": wp, "ret": ret, "rf": rf,
            "rp": returns(wp, ret, rf, cost), "rs": returns(S, ret, rf, cost)}


def canary_and_antifuture(df, vix, ent, days):
    out = {}
    _, used0 = vix_weight(df.index, vix, lag=0)
    try:
        check_dates(ent, used0)
        out["canario_rechazado"] = False
    except FugaVIX as e:
        out["canario_rechazado"] = True
        out["canario_motivo"] = str(e)
    w_base, _ = vix_weight(df.index, vix, lag=1)
    cand = [t for t in ent if t in days]
    pick, last = [], None
    for t in cand:
        if last is None or df.index.get_loc(t) - df.index.get_loc(last) > 30:
            pick.append(t)
            last = t
        if len(pick) == 20:
            break
    ch = 0
    for t in pick:                                   # cada día por separado: si no, el VIX alterado de un día
        v2, d2 = vix.copy(), df.copy()               # entra (como pasado legítimo) en la ventana de los siguientes
        i = df.index.get_loc(t)
        for tt in df.index[i:i + 2]:
            if tt in v2.index:
                v2.loc[tt] = v2.loc[tt] * 3 + 50
            d2.loc[tt, ["h", "l", "c"]] = d2.loc[tt, ["h", "l", "c"]] * 1.2
        w_alt, _ = vix_weight(pd.DatetimeIndex([t]), v2, lag=1)
        ch += int(w_base.loc[t] != w_alt.loc[t])
    out["antifuturo"] = {"dias_alterados": len(pick), "pesos_cambiados": ch, "ok": bool(ch == 0 and len(pick) == 20)}
    return out


def tramos(d):
    x = d.dropna().to_numpy()
    return [nw_t(p) for p in np.array_split(x, 3)]


def main():
    ydir, vdir, out, run = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    os.makedirs(out, exist_ok=True)
    me = os.path.abspath(__file__)
    rng = np.random.default_rng(SEED)
    man = {"tipo": "COMBO r1 A-P1 (Alpaca), backtest: AJUSTE y, si pasa, PUERTA (no decide; decide el forward en sombra)",
           "registro": REGISTRO, "run": run, "script_sha256": sha(me),
           "datos_sha256": {s: sha(os.path.join(ydir, s + ".json")) for s in ["SPY", "BIL", "^IRX"] + ROBUSTEZ},
           "vix_sha256": sha(os.path.join(vdir, "^VIX.json")),
           "semantica": "señal y fill al cierre; peso T fijado al entrar con ^VIX de fecha < entrada; 5 pb por lado",
           "supuestos": ["VXO->VIX 2003: se usa el ^VIX recalculado hacia atrás por CBOE (no el publicado entonces)",
                         "percentil del VIX: fracción de los 252 últimos cierres con fecha < entrada que son <= el de t-1",
                         "'pila > 0 con 10 pb' = exceso anual sobre T-bills > 0 con 10 pb por lado",
                         "DSR con n=1 (variantes de A-P1); se recalcula con las de la ronda al cerrarla"]}

    # ---------- AJUSTE ----------
    ini, fin = AJUSTE
    spy = load(ydir, "SPY", fin)
    vix = load(vdir, "^VIX", fin)["c"]
    days = spy.index[spy.index >= ini]
    rf_full, first_bil = rf_series(ydir, spy.index, fin)
    cob = {"pedido": [ini, fin], "cargado_SPY": [str(days[0].date()), str(days[-1].date())], "dias_SPY": len(days),
           "huecos_rf": int(rf_full.reindex(days).isna().sum()), "primer_BIL": str(first_bil)}
    B = build(spy, vix, rf_full, 0.0005)
    cob["dias_SPY_sin_peso_T_en_ajuste"] = int(B["wT"].reindex(days).isna().sum())
    cob["dias_SPY_cuyo_VIX_previo_no_es_la_sesion_anterior"] = int(
        (B["used"].reindex(days) != spy.index.to_series().shift().reindex(days)).sum())
    B10 = build(spy, vix, rf_full, 0.0010)
    ent_aj = B["ent"][B["ent"] >= ini]
    cob["entradas_sin_peso_T"] = int(len(entry_days(B["S"])[entry_days(B["S"]) >= ini]) - len(ent_aj))
    check_dates(ent_aj, B["used"])                        # la regla tiene que pasar la comprobación de fechas
    seg = canary_and_antifuture(spy, vix, ent_aj, days)
    rf = B["rf"].reindex(days)
    rp, rs = B["rp"].reindex(days), B["rs"].reindex(days)
    k = float((rp - rf).std() / (rs - rf).std())
    d, ab = ablation(rp, rs, rf, k)
    rp10 = B10["rp"].reindex(days)
    spyr = spy["c"].pct_change().reindex(days).fillna(0.0)
    wpd = B["wp"].reindex(days)
    res_a = {"ablacion": ab, "mejora_anual_10pb": ablation(rp10, B10["rs"].reindex(days), rf, k)[1]["mejora_anual"],
             "pila": stats(rp, rf), "S": stats(rs, rf), "pila_10pb": stats(rp10, rf),
             "operaciones": int(len(ent_aj)),
             "frac_entradas_peso1": float((B["wT"].reindex(ent_aj) == W_ALTO).mean()),
             "alfa_pila_vs_spy": alpha_spy(rp, spyr, rf), "alfa_S_vs_spy": alpha_spy(rs, spyr, rf),
             "max_aporte_operacion": trade_share(d, wpd),
             "dsr_n1": psr(rp, rf, 1), "ic95_sharpe_boot20": boot_sharpe(rp, rf, rng),
             "control_a_T_azar": ctrl_T_random(B["S"], B["wT"], ent_aj, B["ret"], B["rf"], rs, k, days, 0.0005, rng),
             "control_b_S_azar": ctrl_S_random(wpd, B["ret"].reindex(days).fillna(0.0), rf, rs, k, 0.0005, rng),
             **seg}
    pasa_a = {"t_ge_1.5_y_positiva": ab["t_nw5"] >= 1.5 and ab["mejora_anual"] > 0,
              "pila_gt_0_con_10pb": res_a["pila_10pb"]["exceso_anual"] > 0,
              "operaciones_ge_50": res_a["operaciones"] >= 50,
              "control_a_no_para": not res_a["control_a_T_azar"]["para"],
              "control_b_no_para": not res_a["control_b_S_azar"]["para"],
              "canario_rechazado": seg["canario_rechazado"], "antifuturo_ok": seg["antifuturo"]["ok"]}
    res_a["criterios"] = pasa_a
    res_a["PASA"] = bool(all(pasa_a.values()))
    man.update({"k_congelado": k, "cobertura_ajuste": cob, "AJUSTE": res_a})
    json.dump(man, open(os.path.join(out, f"combo_ap1_ajuste_{run}.json"), "w"), indent=1, default=str)

    # ---------- PUERTA (solo si pasa el ajuste) ----------
    if not res_a["PASA"]:
        man["PUERTA"] = "no calculada: el ajuste no pasa (la pila muere; S sola ya es la regla viva)"
    else:
        ini, fin = PUERTA
        spy = load(ydir, "SPY", fin)
        vix = load(vdir, "^VIX", fin)["c"]
        days = spy.index[spy.index >= ini]
        rf_full, _ = rf_series(ydir, spy.index, fin)
        B = build(spy, vix, rf_full, 0.0005)
        B10 = build(spy, vix, rf_full, 0.0010)
        ent_p = B["ent"][B["ent"] >= ini]
        check_dates(ent_p, B["used"])
        rf = B["rf"].reindex(days)
        rp, rs = B["rp"].reindex(days), B["rs"].reindex(days)
        d, ab = ablation(rp, rs, rf, k)
        rp10 = B10["rp"].reindex(days)
        spyr = spy["c"].pct_change().reindex(days).fillna(0.0)
        tr = tramos(d)
        rob = {}
        for s in ROBUSTEZ:
            f = load(ydir, s, fin)
            Bf = build(f, vix, rf_full, 0.0005)
            dd = f.index[f.index >= ini]
            ent_f = Bf["ent"][Bf["ent"] >= ini]
            check_dates(ent_f, Bf["used"])
            rff = Bf["rf"].reindex(dd)
            rob[s] = ablation(Bf["rp"].reindex(dd), Bf["rs"].reindex(dd), rff, k)[1]
        signo = int(sum(v["mejora_anual"] > 0 for v in rob.values()))
        res_p = {"ablacion_k_congelado": ab, "pila": stats(rp, rf), "S": stats(rs, rf), "pila_10pb": stats(rp10, rf),
                 "operaciones": int(len(ent_p)), "tramos_t": tr, "max_aporte_operacion": trade_share(d, B["wp"].reindex(days)),
                 "alfa_pila_vs_spy": alpha_spy(rp, spyr, rf), "robustez": rob, "robustez_positivas": int(signo)}
        crit = {"t_ge_1.645_y_positiva": ab["t_nw5"] >= 1.645 and ab["mejora_anual"] > 0,
                "pila_gt_0_con_10pb": res_p["pila_10pb"]["exceso_anual"] > 0,
                "tramos_mismo_signo_ge_2_y_ninguno_lt_-1.5": sum(t > 0 for t in tr) >= 2 and min(tr) >= -1.5,
                "ninguna_operacion_gt_25pct": res_p["max_aporte_operacion"] <= 0.25,
                "robustez_ge_2_de_3": signo >= 2}
        res_p["criterios"] = crit
        res_p["PASA"] = bool(all(crit.values()))
        res_p["siguiente"] = ("registro diario en sombra en forward/ (solo señales y pesos), script aparte con hash al LOG"
                              if res_p["PASA"] else "la pila muere en la puerta")
        man["PUERTA"] = res_p
    json.dump(man, open(os.path.join(out, f"combo_ap1_{run}.json"), "w"), indent=1, default=str)
    print(json.dumps(man, indent=1, default=str))


if __name__ == "__main__":
    main()
