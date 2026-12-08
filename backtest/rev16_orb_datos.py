"""
A-ORB, run 1 de 2 (DATOS): réplica fiel de la ORB de 5 min "stocks in play" (Zarattini, Barbon y Aziz 2024).
Registro: research/registro/alpaca-2026-12-07-orb-fiel.md (aceptado, 5d01bc32). Este archivo NO calcula rendimientos:
baja y guarda en la caché los datos, construye el universo diario, las vidas de cada ticker y la selección de las 20
acciones de cada día, y escribe solo recuentos (results/rev16/orb_datos_<run>.md/.json). rev16_orb.py importa de aquí
la selección (una sola implementación) y hace el cálculo.

Fases (cada una se reanuda desde la caché si un run se corta; presupuesto interno de tiempo para que la caché se guarde):
1. /v2/assets us_equity activas e inactivas (clave de solo datos, endpoint paper). Se excluyen ETF/ETN/fondos y
   warrants/units/derechos/preferentes por nombre y sufijo (heurística declarada; Alpaca no marca los ETF).
   Sin filtro de bolsa: el feed SIP solo trae operaciones de bolsas (NYSE, NASDAQ, AMEX, ARCA, BATS...), así que los
   periodos en OTC no tienen barras. (El registro decía "en NYSE, NASDAQ, AMEX y ARCA": la bolsa de /v2/assets es la
   de hoy, no la histórica; filtrar por ella metería sesgo de supervivencia.)
2. Barras diarias SIP 2015-01-01..2026-11-30 de todos los símbolos, dos veces: sin ajustar (raw) y ajustadas por splits.
   F(x) = apertura raw / apertura ajustada da el factor de split; las medias de 14 días se pasan a las unidades de hoy sin
   mirar al futuro (solo entran los splits entre el día pasado y hoy).
3. Vidas: un símbolo se parte en vidas en cada hueco de más de 30 sesiones; las medias no cruzan vidas. Dudosos:
   símbolo con más de un registro en /v2/assets (excluido); salto sin split > 3x entre el cierre anterior y la apertura
   tras un hueco de 6-30 sesiones (posible ticker reutilizado): empieza una vida nueva, así que sus 14 primeras sesiones
   quedan fuera (excluir la vida entera miraría al futuro). Se cuentan. /v2/assets no da el historial de nombres.
4. Universo del día t (todo con datos hasta t-1 salvo la apertura de hoy): apertura raw de hoy > 5 $, volumen medio
   de los 14 días anteriores de la misma vida > 1.000.000 acciones (unidades de hoy), ATR(14) de los días anteriores
   > 0,50 $ (unidades de hoy), al menos 14 barras previas en la vida.
5. Barra de 5 min de 9:30-9:35 (SIP, raw) de los símbolos del universo de t..t+20 sesiones (para tener sus 14 días
   previos). RV = volumen de hoy / media de los 14 días anteriores de la misma vida (mín. 10 de 14 presentes), en
   unidades de hoy. Se opera con RV > 1, las 20 de mayor RV; vela verde → largo, roja → corto, doji → nada.
6. Barras de 1 min (SIP, raw, 9:30-16:00) de las 20 elegidas de cada día y de la reserva del control al azar (§6 bis):
   por cada vida elegida alguna vez, 10 días al azar (semilla fija) de su universo en el ajuste y 10 en el OOS.
Raw prices never go into the repo (Alpaca's data terms); only counts do.
"""
import json
import os
import sys
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from alpaca_api import DATA, PAPER, iso  # noqa: E402
from data import HALF_DAYS  # noqa: E402
from rev16_momo import sha  # noqa: E402

CACHE = os.path.join(os.environ.get("BT_CACHE", os.path.expanduser("~/.btcache")), "orb")
ET = "America/New_York"
D0, D_FIT0, D_FIT1, D_OOS0, D_END = "2015-01-01", "2016-01-04", "2023-12-29", "2024-01-02", "2026-11-30"
MIN_PX, MIN_VOL, MIN_ATR, LOOK, TOP = 5.0, 1_000_000, 0.50, 14, 20
GAP_LIFE, POOL_K, SEED = 30, 10, 20261207
BUDGET_S = float(os.environ.get("ORB_BUDGET_MIN", "250")) * 60
T0 = time.time()
REGISTRO = "research/registro/alpaca-2026-12-07-orb-fiel.md (aceptado 5d01bc32)"

ETF_WORDS = ("ETF", "ETN", " FUND", "FUNDS", "ISHARES", "SPDR", "PROSHARES", "DIREXION", "VANECK", "VANGUARD",
             "INVESCO QQQ", "POWERSHARES", "WISDOMTREE", "GLOBAL X", "FIRST TRUST", "SCHWAB ", "ULTRAPRO",
             "ULTRASHORT", " 2X", " 3X", "-2X", "-3X", "LEVERAGED", "INVERSE", "INDEX", " PORTFOLIO", "GRAYSCALE",
             "MICROSECTORS", "TEUCRIUM", "UNITED STATES OIL", "UNITED STATES NATURAL GAS", "ISHARES", "BARCLAYS IPATH",
             "IPATH", "VELOCITYSHARES", "DEFIANCE", "ROUNDHILL", "AMPLIFY", "TIDAL", "XTRACKERS", "JPMORGAN BETAB",
             "GRANITESHARES", "T-REX", "TRADR", "ARK ", "KRANESHARES", "SPROTT PHYSICAL", "ABRDN", "CLOSED END")
BAD_WORDS = ("WARRANT", " UNIT", "UNITS", " RIGHT", "RIGHTS", "PREFERRED", "PFD", "DEPOSITARY SH", "NOTES DUE",
             "% NOTES", "DEBENTURE", "SUBORDINATED")


class OutOfTime(Exception):
    pass


def check_time():
    if time.time() - T0 > BUDGET_S:
        raise OutOfTime()


def path(*p):
    q = os.path.join(CACHE, *p)
    os.makedirs(os.path.dirname(q), exist_ok=True)
    return q


def api():
    from alpaca_api import Alpaca
    return Alpaca(feed="sip")


def ymd(ts):
    return int(pd.Timestamp(ts).strftime("%Y%m%d"))


# ------------------------------------------------------------------ 1. assets
def assets(A):
    p = path("assets.json")
    if os.path.exists(p):
        return json.load(open(p))
    rows = []
    for st in ("active", "inactive"):
        rows += A._req("GET", f"{PAPER}/v2/assets", params={"status": st, "asset_class": "us_equity"})
    keep = [{k: a.get(k) for k in ("symbol", "name", "exchange", "status", "id")} for a in rows]
    json.dump(keep, open(p, "w"))
    return keep


def classify(rows):
    """symbol -> motivo de exclusión ('' si entra). Heurística por nombre y sufijo, declarada en el manifiesto."""
    n = {}
    for a in rows:
        n[a["symbol"]] = n.get(a["symbol"], 0) + 1
    out = {}
    for a in rows:
        s, name = a["symbol"], (a.get("name") or "").upper()
        why = ""
        if n[s] > 1:
            why = "dudoso: más de un registro"
        elif any(w in name for w in ETF_WORDS):
            why = "etf/fondo"
        elif any(w in name for w in BAD_WORDS):
            why = "warrant/unit/derecho/preferente/deuda"
        elif not s.replace(".", "").isalpha() or ("." in s and len(s.split(".")[-1]) != 1) or "/" in s:
            why = "sufijo no ordinario"
        out[s] = why
    return out


# ------------------------------------------------------------------ 2. diarias
def _get_safe(A, syms, params, on_page):
    """Pide barras de un grupo de símbolos; si Alpaca rechaza el grupo (400/422, p. ej. un símbolo no válido),
    lo parte en dos hasta aislar el símbolo, que se queda sin datos (se cuenta en el manifiesto)."""
    from alpaca_api import AlpacaError
    try:
        _get_paged(A, {**params, "symbols": ",".join(syms)}, on_page)
    except AlpacaError as e:
        if e.status not in (400, 404, 422):
            raise
        if len(syms) == 1:
            RECHAZADOS.append(syms[0])
            return
        h = len(syms) // 2
        _get_safe(A, syms[:h], params, on_page)
        _get_safe(A, syms[h:], params, on_page)


RECHAZADOS = []


def _get_paged(A, params, on_page):
    token = None
    while True:
        p = dict(params)
        if token:
            p["page_token"] = token
        page = A._req("GET", f"{DATA}/v2/stocks/bars", params=p)
        on_page(page.get("bars") or {})
        token = page.get("next_page_token")
        if not token:
            return


def daily_all(A, syms):
    """Guarda day/<adj>/<SYM>.npz con d (yyyymmdd), o h l c v. Se reanuda por símbolo."""
    for adj in ("raw", "split"):
        todo = [s for s in syms if not os.path.exists(path("day", adj, s + ".npz"))]
        print(f"diarias {adj}: {len(todo)} de {len(syms)} por bajar", flush=True)
        for i in range(0, len(todo), 100):
            check_time()
            chunk = todo[i:i + 100]
            acc = {s: [] for s in chunk}

            def on_page(bars):
                for s, b in bars.items():
                    acc.setdefault(s, []).extend(b)
            _get_safe(A, chunk, {"timeframe": "1Day", "start": D0, "end": D_END,
                                 "limit": 10000, "feed": "sip", "adjustment": adj}, on_page)
            for s in chunk:
                b = acc.get(s) or []
                d = np.array([int(x["t"][:10].replace("-", "")) for x in b], dtype=np.int32)
                arr = {k: np.array([x[k] for x in b], dtype=np.float32) for k in "ohlcv"}   # solo filtros y ATR
                np.savez_compressed(path("day", adj, s + ".npz"), d=d, **arr)
            if i % 2000 == 0:
                print(f"  {adj} {i + len(chunk)}/{len(todo)} ({(time.time() - T0) / 60:.0f} min)", flush=True)


def load_day(adj, s):
    z = np.load(path("day", adj, s + ".npz"))
    return {k: z[k] for k in z.files}


# ------------------------------------------------------------------ 3-4. panel, vidas y universo
def calendar():
    z = load_day("raw", "SPY") if os.path.exists(path("day", "raw", "SPY.npz")) else None
    if z is None:
        raise RuntimeError("falta SPY en la caché de diarias")
    return z["d"]


def build_panel(syms, cal, perturb=None):
    """Matrices [fecha x símbolo] en unidades de cada día + features de t con datos hasta t-1 (por vida).
    perturb: conjunto de fechas yyyymmdd cuyo h, l, c y v diarios se alteran al azar (test antifuturo: lo que se
    sabe después de las 9:36 de ese día no puede cambiar la selección de ese día)."""
    T, S = len(cal), len(syms)
    pos = {d: i for i, d in enumerate(cal)}
    M = {k: np.full((T, S), np.nan, dtype=np.float32) for k in ("o", "h", "l", "c", "v", "F", "atr", "avgv", "life")}
    M["nprev"] = np.zeros((T, S), dtype=np.int32)
    stats = {"vidas": 0, "simbolos_varias_vidas": 0, "vidas_dudosas_salto": 0, "simbolos_sin_datos": 0}
    for j, s in enumerate(syms):
        if not os.path.exists(path("day", "raw", s + ".npz")) or not os.path.exists(path("day", "split", s + ".npz")):
            stats["simbolos_sin_datos"] += 1
            continue
        r, a = load_day("raw", s), load_day("split", s)
        if perturb:
            rng = np.random.default_rng(j)
            r, a = ({k: v.copy() for k, v in r.items()}, {k: v.copy() for k, v in a.items()})
            for z in (r, a):
                m = np.isin(z["d"], list(perturb))
                if m.any():
                    f = rng.uniform(0.5, 2.0, size=(m.sum(), 4))
                    z["h"][m] = np.maximum(z["o"][m], z["h"][m] * f[:, 0] * 1.5)
                    z["l"][m] = np.minimum(z["o"][m], z["l"][m] * f[:, 1] * 0.5)
                    z["c"][m] = z["c"][m] * f[:, 2]
                    z["v"][m] = z["v"][m] * f[:, 3] * 3
        if not len(r["d"]):
            stats["simbolos_sin_datos"] += 1
            continue
        ra = pd.DataFrame({k: r[k] for k in "ohlcv"}, index=r["d"])
        aa = pd.DataFrame({k: a[k] for k in "ohlcv"}, index=a["d"])
        df = ra.join(aa, rsuffix="_a", how="inner")
        df = df[df.index.isin(cal)]
        if len(df) < LOOK + 1:
            continue
        idx = np.array([pos[d] for d in df.index])

        gaps = np.diff(idx)
        # salto sin split (apertura ajustada frente al cierre ajustado anterior, conocido en la apertura) > 3x tras un
        # hueco de 6-30 sesiones: posible ticker reutilizado -> empieza una vida nueva (causal: sin mirar al futuro)
        with np.errstate(divide="ignore", invalid="ignore"):
            jump = np.abs(np.log(df["o_a"].to_numpy()[1:] / df["c_a"].to_numpy()[:-1])) > np.log(3)
        dub = (gaps > 5) & (gaps <= GAP_LIFE) & jump
        stats["vidas_dudosas_salto"] += int(dub.sum())
        life = np.concatenate([[0], np.cumsum((gaps > GAP_LIFE) | dub)])
        nl = int(life.max()) + 1
        stats["vidas"] += nl
        stats["simbolos_varias_vidas"] += int(nl > 1)
        # adjusted series per life -> features for t (using bars strictly before t, same life)
        h_a, l_a, c_a, v_a = (df[k + "_a"].to_numpy() for k in "hlcv")
        prev_c = np.concatenate([[np.nan], c_a[:-1]])
        tr = np.maximum(h_a - l_a, np.maximum(np.abs(h_a - prev_c), np.abs(l_a - prev_c)))
        first = np.concatenate([[True], life[1:] != life[:-1]])
        tr[first] = np.nan                                           # TR needs the previous close of the same life
        g = pd.Series(life)
        atr_a = pd.Series(tr).groupby(g).transform(lambda x: x.rolling(LOOK, min_periods=LOOK).mean().shift(1))
        avv_a = pd.Series(v_a).groupby(g).transform(lambda x: x.rolling(LOOK, min_periods=LOOK).mean().shift(1))
        nprev = g.groupby(g).cumcount().to_numpy()
        # today's units: x_adj * F(t) for prices, / F(t) for volume (F(t) from today's open bar ratio: no look-ahead)
        with np.errstate(divide="ignore", invalid="ignore"):
            Ft = (df["o"] / df["o_a"]).to_numpy().copy()
        Ft[~np.isfinite(Ft)] = np.nan
        for k in "ohlcv":
            M[k][idx, j] = df[k].to_numpy()
        M["F"][idx, j] = Ft                                        # factor de split del día (conocido en la apertura)
        M["atr"][idx, j] = atr_a.to_numpy() * Ft
        M["avgv"][idx, j] = avv_a.to_numpy() / Ft
        M["nprev"][idx, j] = nprev
        M["life"][idx, j] = life
    return M, stats


def universe(M, excl_mask):
    """Booleano [T x S]: universo del día t (datos hasta t-1 salvo la apertura raw de hoy)."""
    u = (M["o"] > MIN_PX) & (M["avgv"] > MIN_VOL) & (M["atr"] > MIN_ATR) & (M["nprev"] >= LOOK) & ~np.isnan(M["life"])
    return u & ~excl_mask[None, :]


# ------------------------------------------------------------------ 5. barra de apertura
def et_bounds(d, m0, m1):
    day = pd.Timestamp(str(d)).tz_localize(ET)
    return (day + pd.Timedelta(minutes=m0)).to_pydatetime(), (day + pd.Timedelta(minutes=m1)).to_pydatetime()


def open_bars(A, cal, syms, U, t_from):
    """open5/<d>.npz con sym (índices), o h l c v de la barra 9:30-9:35. Se piden los del universo de t..t+20."""
    T = len(cal)
    sidx = {s: j for j, s in enumerate(syms)}
    need = np.zeros_like(U)
    for k in range(0, 21):
        need[:T - k] |= U[k:]
    for t in range(t_from, T):
        p = path("open5", f"{cal[t]}.npz")
        if os.path.exists(p):
            continue
        check_time()
        cols = np.nonzero(need[t])[0]
        s0, s1 = et_bounds(cal[t], 570, 574)
        got = {}
        for i in range(0, len(cols), 400):
            chunk = [syms[j] for j in cols[i:i + 400]]

            def on_page(bars):
                for s, b in bars.items():
                    for x in b:                                  # the 9:30-9:34 window only holds the 9:30 bar
                        got[s] = (x["o"], x["h"], x["l"], x["c"], x["v"])
            _get_safe(A, chunk, {"timeframe": "5Min", "start": iso(s0), "end": iso(s1),
                                 "limit": 10000, "feed": "sip", "adjustment": "raw"}, on_page)
        keys = sorted(got)
        arr = np.array([got[s] for s in keys], dtype=np.float64).reshape(-1, 5)
        np.savez_compressed(p, sym=np.array([sidx[s] for s in keys], dtype=np.int32), ohlcv=arr)
        if t % 100 == 0:
            print(f"  open5 {cal[t]} ({len(cols)} símbolos, {(time.time() - T0) / 60:.0f} min)", flush=True)


def open_panel(cal, S, t_from):
    """[T x S] volumen raw de la barra de 9:30-9:35 (float32, NaN si falta)."""
    V = np.full((len(cal), S), np.nan, dtype=np.float32)
    for t in range(t_from, len(cal)):
        p = path("open5", f"{cal[t]}.npz")
        if os.path.exists(p):
            z = np.load(p)
            if len(z["sym"]):
                V[t, z["sym"]] = z["ohlcv"][:, 4]
    return V


def open_day(d):
    """{j: (o, h, l, c, v)} de la barra de 9:30 del día d."""
    p = path("open5", f"{d}.npz")
    if not os.path.exists(p):
        return {}
    z = np.load(p)
    return {int(j): row for j, row in zip(z["sym"], z["ohlcv"])}


def rel_volume(M, U, V):
    """RV[t, j] = volumen de 9:30-9:35 de hoy / media de las 14 barras anteriores de la misma vida (mín. 10 con dato),
    todo en unidades ajustadas por split (v * F), así que no mira splits futuros."""
    T, S = U.shape
    RV = np.full((T, S), np.nan, dtype=np.float32)
    for j in np.nonzero(U.any(axis=0))[0]:
        idx = np.nonzero(~np.isnan(M["c"][:, j]))[0]
        va = pd.Series(V[idx, j].astype(np.float64) * M["F"][idx, j])
        g = pd.Series(M["life"][idx, j]).fillna(-1).to_numpy()
        mean = va.groupby(g).transform(lambda x: x.rolling(LOOK, min_periods=10).mean().shift(1)).to_numpy()
        with np.errstate(invalid="ignore", divide="ignore"):
            RV[idx, j] = np.where(mean > 0, va.to_numpy() / mean, np.nan)
    return RV


def select(M, U, RV, cal, t_from, top=TOP, opens=None, t_to=None):
    """Órdenes del día: t, date, j, rv, dir (+1/-1), level, atr, rank. Solo usa features de t (hasta t-1), la apertura
    raw de hoy y la barra de 9:30-9:35. opens: {date: {j: ohlcv}} para el test antifuturo (si no, de la caché)."""
    T, S = U.shape
    rows = []
    for t in range(max(t_from, LOOK + 1), T if t_to is None else t_to):
        ok = U[t] & ~np.isnan(RV[t]) & (RV[t] > 1)
        cols = np.nonzero(ok)[0]
        if not len(cols):
            continue
        rv = RV[t, cols]
        order = np.argsort(-rv, kind="stable")[:top]
        od = opens[int(cal[t])] if opens is not None else open_day(int(cal[t]))
        for rank, n in enumerate(order):
            j = int(cols[n])
            o, h, l, c = od[j][:4]
            if c > o:
                d, lvl = 1, h
            elif c < o:
                d, lvl = -1, l
            else:
                continue                                             # doji: nada
            rows.append({"t": t, "date": int(cal[t]), "j": j, "rv": float(rv[n]), "dir": d, "level": float(lvl),
                         "atr": float(M["atr"][t, j]), "rank": rank, "o5": float(o), "c5": float(c)})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ 6. minutos
def control_pool(sel, U, cal, syms):
    """Por vida elegida alguna vez: 10 días al azar de su universo en el ajuste y 10 en el OOS (semilla fija)."""
    rng = np.random.default_rng(SEED)
    fit = (cal >= ymd(D_FIT0)) & (cal <= ymd(D_FIT1))
    oos = (cal >= ymd(D_OOS0)) & (cal <= ymd(D_END))
    pool = []
    for j in sorted(set(sel["j"])):
        for per, mask in (("ajuste", fit), ("oos", oos)):
            ts = np.nonzero(U[:, j] & mask)[0]
            if len(ts):
                for t in rng.choice(ts, size=min(POOL_K, len(ts)), replace=False):
                    pool.append({"t": int(t), "date": int(cal[t]), "j": int(j), "periodo": per})
    return pd.DataFrame(pool)


def minute_bars(A, want, syms):
    """min1/<d>.npz: sym, m (minuto del día ET), o h l c v. want: {date: set(j)}."""
    for d in sorted(want):
        p = path("min1", f"{d}.npz")
        if os.path.exists(p):
            z = np.load(p)
            if set(want[d]) <= set(z["req"].tolist()):
                continue
        check_time()
        cols = sorted(want[d])
        s0, s1 = et_bounds(d, 570, 960)
        rec, tt = [], []

        def on_page(bars):
            for s, b in bars.items():
                for x in b:
                    tt.append(x["t"])
                    rec.append((sidx[s], 0, x["o"], x["h"], x["l"], x["c"], x["v"]))
        sidx = {syms[j]: j for j in cols}
        for i in range(0, len(cols), 50):
            chunk = [syms[j] for j in cols[i:i + 50]]
            _get_safe(A, chunk, {"timeframe": "1Min", "start": iso(s0), "end": iso(s1),
                                 "limit": 10000, "feed": "sip", "adjustment": "raw"}, on_page)
        a = np.array(rec, dtype=np.float64).reshape(-1, 7)
        if len(tt):
            ts = pd.to_datetime(pd.Series(tt), utc=True).dt.tz_convert(ET)
            a[:, 1] = (ts.dt.hour * 60 + ts.dt.minute).to_numpy()
            a = a[(a[:, 1] >= 570) & (a[:, 1] < 960)]
        np.savez_compressed(p, req=np.array(cols, dtype=np.int32), sym=a[:, 0].astype(np.int32),
                            m=a[:, 1].astype(np.int16), ohlcv=a[:, 2:])


def load_minutes(d):
    """{j: DataFrame(o,h,l,c,v) indexado por minuto del día} del día d."""
    p = path("min1", f"{d}.npz")
    if not os.path.exists(p):
        return {}
    z = np.load(p)
    out = {}
    if not len(z["sym"]):
        return out
    df = pd.DataFrame(z["ohlcv"], columns=list("ohlcv"))
    df["j"], df["m"] = z["sym"], z["m"]
    if pd.Timestamp(str(d)) in HALF_DAYS:                 # BUG-A3: la caché guarda horas extendidas de 13:00 a 16:00
        df = df[df["m"] < 780]
    for j, g in df.groupby("j"):
        out[int(j)] = g.set_index("m")[list("ohlcv")].sort_index()
    return out


# ------------------------------------------------------------------ orquestación
def prepare(A=None, fetch=True):
    """Devuelve el contexto completo (bajando lo que falte si fetch). Lanza OutOfTime si se acaba el presupuesto."""
    A = A or api()
    rows = assets(A)
    why = classify(rows)
    syms = sorted({a["symbol"] for a in rows if not why.get(a["symbol"])} | {"SPY"})
    if fetch:
        daily_all(A, syms)
    cal = calendar()
    cal = cal[cal <= ymd(D_END)]
    M, st = build_panel(syms, cal)
    excl = np.array([s == "SPY" for s in syms])
    U = universe(M, excl)
    t_from = int(np.searchsorted(cal, ymd(D_FIT0)))
    if fetch:
        open_bars(A, cal, syms, U, t_from)
    V = open_panel(cal, len(syms), t_from)
    RV = rel_volume(M, U, V)
    sel = select(M, U, RV, cal, t_from)
    pool = control_pool(sel, U, cal, syms)
    if fetch:
        want = {}
        for d, j in zip(sel["date"], sel["j"]):
            want.setdefault(int(d), set()).add(int(j))
        for d, j in zip(pool["date"], pool["j"]):
            want.setdefault(int(d), set()).add(int(j))
        minute_bars(A, want, syms)
    return {"A": A, "assets": rows, "why": why, "syms": syms, "cal": cal, "M": M, "st": st, "excl": excl, "U": U,
            "t_from": t_from, "V": V, "RV": RV, "sel": sel, "pool": pool}


def recuentos(ctx):
    rows, why, syms, cal, U, sel = ctx["assets"], ctx["why"], ctx["syms"], ctx["cal"], ctx["U"], ctx["sel"]
    inact = [a["symbol"] for a in rows if a["status"] == "inactive" and not why.get(a["symbol"])]
    with_data = sum(1 for s in inact if os.path.exists(path("day", "raw", s + ".npz"))
                    and len(np.load(path("day", "raw", s + ".npz"))["d"]) > 0)
    years = cal // 10000
    t_from = ctx["t_from"]
    por_anio = {}
    for y in sorted(set(years[t_from:])):
        m = years == y
        anyday = U[m].any(axis=0)
        has = ~np.isnan(ctx["M"]["c"][m]).all(axis=0)
        por_anio[int(y)] = {"simbolos_con_datos": int(has.sum()), "simbolos_en_universo_algun_dia": int(anyday.sum()),
                            "universo_medio_diario": float(U[m].sum(axis=1).mean()),
                            "elegidas_medias_dia": float(sel[sel["date"] // 10000 == y].groupby("date").size().mean())
                            if (sel["date"] // 10000 == y).any() else 0.0}
    excl_count = {}
    for s in {a["symbol"] for a in rows}:
        w = why.get(s, "")
        if w:
            excl_count[w] = excl_count.get(w, 0) + 1
    cov = with_data / len(inact) if inact else 0.0
    return {"assets_total": len(rows), "activas": sum(a["status"] == "active" for a in rows),
            "inactivas": sum(a["status"] == "inactive" for a in rows), "excluidos_por_motivo": excl_count,
            "inactivas_ordinarias": len(inact), "inactivas_con_diarias": with_data,
            "cobertura_deslistadas": cov,
            "etiqueta_supervivencia": "con sesgo de supervivencia" if cov < 0.8 else "cobertura de deslistadas >= 80%",
            "vidas": ctx["st"], "por_anio": por_anio,
            "operaciones_ordenadas": int(len(sel)), "dias_con_ordenes": int(sel["date"].nunique()) if len(sel) else 0,
            "vidas_elegidas": int(sel["j"].nunique()) if len(sel) else 0, "reserva_control": int(len(ctx["pool"])),
            "ordenes_en_segunda_vida_o_posterior": int((ctx["M"]["life"][sel["t"].to_numpy(), sel["j"].to_numpy()] > 0).sum())
            if len(sel) else 0}


def main():
    run = os.environ.get("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    outdir = os.path.join(os.path.dirname(HERE), "results", "rev16")
    os.makedirs(outdir, exist_ok=True)
    md, js = os.path.join(outdir, f"orb_datos_{run}.md"), os.path.join(outdir, f"orb_datos_{run}.json")
    if os.path.exists(md) or os.path.exists(js):
        sys.exit("ya existe: no se sobrescribe")
    try:
        ctx = prepare()
        estado, rec = "completo", recuentos(ctx)
    except OutOfTime:
        estado, rec = "INCOMPLETO (presupuesto de tiempo agotado; el run 2 completa desde la caché)", {}
    out = {"tipo": "A-ORB datos", "codigo_sha": sha(), "ejecucion": run, "registro": REGISTRO, "estado": estado,
           "minutos": (time.time() - T0) / 60, "recuentos": rec}
    json.dump(out, open(js, "w"), indent=1, default=str)
    L = [f"# A-ORB datos (run 1 de 2), código {sha()}, ejecución {run}", "", f"Estado: {estado}.",
         f"Minutos: {out['minutos']:.0f}. Solo recuentos; ningún rendimiento calculado.", ""]
    if rec:
        L += [f"- Assets: {rec['assets_total']} ({rec['activas']} activas, {rec['inactivas']} inactivas).",
              f"- Excluidos por motivo: {json.dumps(rec['excluidos_por_motivo'], ensure_ascii=False)}.",
              f"- Deslistadas ordinarias con diarias: {rec['inactivas_con_diarias']} de {rec['inactivas_ordinarias']}"
              f" ({rec['cobertura_deslistadas']:.0%}) → {rec['etiqueta_supervivencia']}.",
              f"- Vidas: {json.dumps(rec['vidas'])}.",
              f"- Órdenes: {rec['operaciones_ordenadas']} en {rec['dias_con_ordenes']} días; vidas elegidas "
              f"{rec['vidas_elegidas']}; reserva del control {rec['reserva_control']}.", "",
              "| año | símbolos con datos | en universo algún día | universo medio diario | elegidas/día |",
              "|---|---|---|---|---|"]
        for y, r in rec["por_anio"].items():
            L.append(f"| {y} | {r['simbolos_con_datos']} | {r['simbolos_en_universo_algun_dia']} | "
                     f"{r['universo_medio_diario']:.0f} | {r['elegidas_medias_dia']:.1f} |")
    open(md, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
