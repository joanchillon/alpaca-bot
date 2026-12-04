"""
Monthly rotation engine shared by lab13 (sector momentum) and lab14 (multi asset trend). Research only.

Signals use closes up to the last trading day of the month. Trades happen at the NEXT day's open
(the bot could place market on open orders), so a signal never earns the move it was computed from.
Between rebalances weights drift with prices (no daily rebalancing). Cash earns T-bills.
"""

import io
import os
import time
import zipfile

import numpy as np
import pandas as pd
import requests

from research_common import long_daily

CACHE = os.path.expanduser("~/.btcache/long")


def panel(symbols, start=None):
    """Adjusted open and close panels from free daily data (Yahoo, Stooq fallback)."""
    o, c = {}, {}
    for s in symbols:
        try:
            df = long_daily(s)
        except Exception as e:
            print("no data", s, e, flush=True)
            continue
        if df is None or len(df) < 300:
            continue
        o[s], c[s] = df["o"], df["c"]
    O, C = pd.DataFrame(o).sort_index(), pd.DataFrame(c).sort_index()
    if start:
        O, C = O[O.index >= start], C[C.index >= start]
    # a missing open (some old Yahoo rows) falls back to the previous close: no gain is invented
    O = O.where(O > 0, C.shift(1))
    return O, C


def tbill_daily(index):
    """Daily T-bill return from the 13 week yield (^IRX, in percent), known the day before."""
    try:
        irx = long_daily("^IRX")["c"]
        r = (irx / 100 / 252).shift(1)
        return r.reindex(index).ffill().fillna(0).clip(lower=0)
    except Exception as e:
        print("IRX", e, flush=True)
        return pd.Series(0.0, index=index)


def month_ends(index):
    s = pd.Series(index, index=index)
    return set(s.groupby([index.year, index.month]).max())


def run(O, C, target_fn, cost, cash, rebalance="M", min_change=0.0):
    """target_fn(t_index) -> dict symbol -> weight (sum <= 1, may be negative for shorts), computed
    from data up to and including day t. Trades at the open of t+1. Returns (daily returns, weights
    held at each close, trades DataFrame with one row per holding period)."""
    idx = C.index
    ends = month_ends(idx) if rebalance == "M" else set(idx)
    o, c = O.to_numpy(), C.to_numpy()
    cols = {s: j for j, s in enumerate(C.columns)}
    n, m = c.shape
    w = np.zeros(m)                 # weights held at the previous close
    pending = None
    ret = np.zeros(n)
    W = np.zeros((n, m))
    open_px = {}                    # j -> (entry day, entry price, sign)
    trades = []
    for t in range(n):
        cash_w = 1 - w[w > 0].sum()
        if pending is not None:
            # overnight on old weights, then trade at the open to the new weights
            prev = c[t - 1]
            gap = np.where((o[t] > 0) & (prev > 0), o[t] / prev - 1, 0.0)
            day_r = (w * gap).sum()
            w_open = w * (1 + gap)
            tot = 1 + day_r
            w_open = w_open / tot if tot > 0 else w_open
            new = np.zeros(m)
            for s, x in pending.items():
                if s in cols and o[t, cols[s]] > 0:
                    new[cols[s]] = x
            if np.abs(new - w_open).sum() > min_change:
                turn = np.abs(new - w_open).sum()
                for j in range(m):
                    was, now = w_open[j], new[j]
                    if was != 0 and (now == 0 or np.sign(now) != np.sign(was)) and j in open_px:
                        e0, px0, sg = open_px.pop(j)
                        trades.append((C.columns[j], e0, t, sg * (o[t, j] / px0 - 1) - 2 * cost))
                    if now != 0 and j not in open_px:
                        open_px[j] = (t, o[t, j], np.sign(now))
                w_open = new
            else:
                turn = 0.0
            intr = np.where((o[t] > 0) & (c[t] > 0), c[t] / o[t] - 1, 0.0)
            r_in = (w_open * intr).sum()
            cash_w = 1 - w_open[w_open > 0].sum()
            ret[t] = (1 + day_r) * (1 + r_in) - 1 - turn * cost + cash_w * cash.iloc[t]
            w = w_open * (1 + intr)
            tot = 1 + r_in
            w = w / tot if tot > 0 else w
            pending = None
        elif t > 0:
            prev = c[t - 1]
            dr = np.where((c[t] > 0) & (prev > 0), c[t] / prev - 1, 0.0)
            r = (w * dr).sum()
            ret[t] = r + cash_w * cash.iloc[t]
            w = w * (1 + dr)
            tot = 1 + r
            w = w / tot if tot > 0 else w
        W[t] = w
        if idx[t] in ends and t + 1 < n:
            pending = target_fn(t)
    for j, (e0, px0, sg) in open_px.items():          # still open at the end: mark at the last close
        trades.append((C.columns[j], e0, n - 1, sg * (c[n - 1, j] / px0 - 1) - cost))
    r = pd.Series(ret, index=idx)
    return r, pd.DataFrame(W, index=idx, columns=C.columns), pd.DataFrame(trades, columns=["sym", "entry", "exit", "ret"])


# ------------------------------------------------------------------------- Ken French industry data

def french(name):
    """Daily value weighted industry returns (decimal) from Kenneth French's data library."""
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"french_{name}.pkl")
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < 30 * 86400:
        return pd.read_pickle(path)
    url = f"https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/{name}_CSV.zip"
    r = requests.get(url, timeout=120, headers={"User-Agent": "Mozilla/5.0"})
    z = zipfile.ZipFile(io.BytesIO(r.content))
    txt = z.read(z.namelist()[0]).decode("latin-1")
    lines = txt.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.strip().startswith(",") or ln.strip().lower().startswith("date,") or
                 (ln.count(",") > 3 and not ln.strip()[:1].isdigit()))
    body = [lines[start]]
    for ln in lines[start + 1:]:
        if not ln.strip() or not ln.strip()[:1].isdigit():
            break
        body.append(ln)
    df = pd.read_csv(io.StringIO("\n".join(body)), index_col=0)
    df.index = pd.to_datetime(df.index.astype(str).str.strip(), format="%Y%m%d")
    df.columns = [c.strip() for c in df.columns]
    df = df.apply(pd.to_numeric, errors="coerce")
    df = df.where(df > -99) / 100
    df.to_pickle(path)
    print("french", name, df.index[0].date(), df.shape, flush=True)
    return df
