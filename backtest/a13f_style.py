"""A-13F fase 2 (descriptivo, sin alfa, no suma a N): estilo de las acciones de 20 fondos a la fecha de cada 13F.

Entrada: backtest/ref/a13f_in.csv (posiciones largas y fundamentales EDGAR presentados antes del fin de periodo).
Salida: solo agregados por fondo en results/a13f_style.csv; ningun precio ni rendimiento de fondos.
Solo claves de datos; no hay ordenes. Precios SIP hasta 2018-10-31 como maximo.
"""

import hashlib
import json
import os
import sys
from datetime import datetime, timezone

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from alpaca_api import DATA, Alpaca, AlpacaError, iso  # noqa: E402
from data import with_backoff  # noqa: E402

START = datetime(2014, 10, 1, tzinfo=timezone.utc)
END = datetime(2018, 10, 31, 23, 0, tzinfo=timezone.utc)


def bars(api, symbols, adjustment):
    params = {"symbols": ",".join(symbols), "timeframe": "1Day", "start": iso(START), "end": iso(END),
              "limit": 10000, "feed": "sip", "adjustment": adjustment}
    return with_backoff(lambda: api._paged_bars(f"{DATA}/v2/stocks/bars", params))


def fetch(api, symbols, adjustment, bad):
    """Close series per symbol. A rejected batch is split until the bad symbol is alone."""
    out = {}
    stack = [symbols[i:i + 50] for i in range(0, len(symbols), 50)]
    while stack:
        chunk = stack.pop()
        try:
            raw = bars(api, chunk, adjustment)
        except AlpacaError as e:
            if e.status not in (400, 422):
                raise
            if len(chunk) == 1:
                bad.add(chunk[0])
            else:
                stack += [chunk[:len(chunk) // 2], chunk[len(chunk) // 2:]]
            continue
        for s, rows in raw.items():
            if rows:
                idx = pd.to_datetime([r["t"] for r in rows], utc=True).tz_convert("America/New_York")
                c = pd.Series([float(r["c"]) for r in rows], index=idx.normalize().tz_localize(None)).sort_index()
                assert c.index[-1] <= pd.Timestamp("2018-10-31"), "dato fuera del tramo"
                out[s] = c[~c.index.duplicated(keep="last")]
    return out


def close_at(series, day):
    """Last close on or before day, not older than 10 days."""
    s = series[:day]
    return s.iloc[-1] if len(s) and (day - s.index[-1]).days <= 10 else float("nan")


def features(pos, raw, adj):
    rows = []
    for (per, sym), g in pos.groupby(["per", "symbol"]):
        day = pd.Timestamp(per)
        r = g.iloc[0]
        price = close_at(raw[sym], day) if sym in raw else float("nan")
        mom = float("nan")
        if sym in adj:
            a, b = close_at(adj[sym], day - pd.DateOffset(months=12)), close_at(adj[sym], day - pd.DateOffset(months=1))
            mom = b / a - 1
        mcap = price * r.shares if r.shares > 0 else float("nan")
        rows.append({"per": per, "symbol": sym, "size": mcap, "momentum": mom,
                     "value": r.equity / mcap if r.equity > 0 else float("nan"),
                     "quality": r.netinc / r.equity if r.equity > 0 else float("nan")})
    return pd.DataFrame(rows)


def terciles(x):
    """1 low, 2 mid, 3 high; NaN where there is no data (a whole period can be empty: SIP starts in 2016)."""
    v = x.dropna()
    if len(v) < 3:
        return pd.Series(float("nan"), index=x.index)
    return (pd.qcut(v.rank(method="first"), 3, labels=False) + 1).reindex(x.index)


def main():
    path = os.path.join(HERE, "ref", "a13f_in.csv")
    pos = pd.read_csv(path)
    assert pos.per.max() <= "2018-09-30"
    api = Alpaca(feed="sip")
    symbols = sorted(pos.symbol.dropna().unique())
    bad = set()
    raw = fetch(api, symbols, "raw", bad)
    adj = fetch(api, symbols, "all", bad)
    print(f"symbols {len(symbols)} with raw bars {len(raw)} adjusted {len(adj)} rejected {len(bad)}", flush=True)

    feats = ["size", "value", "momentum", "quality"]
    f = features(pos.dropna(subset=["symbol"]), raw, adj)
    for k in feats:  # terciles across the covered universe of the 20 funds, per period: 1 low, 3 high
        f[k + "_t"] = f.groupby("per")[k].transform(terciles)
    d = pos.merge(f, on=["per", "symbol"], how="left")

    out = []
    for (fund, per), g in d.groupby(["fund", "per"]):
        row = {"fund": fund, "per": per}
        for k in feats:
            have = g[g[k].notna()]
            w = have.w.sum()
            row[k + "_cover"] = w if f.loc[f.per == per, k].notna().any() else float("nan")
            for t, name in ((1, "low"), (3, "high")):
                row[f"{k}_{name}"] = have.w[have[k + "_t"] == t].sum() / w if w > 0 else float("nan")
        out.append(row)
    table = pd.DataFrame(out).groupby("fund").mean(numeric_only=True).sort_index().round(3)

    res = os.path.join(os.path.dirname(HERE), "results")
    os.makedirs(res, exist_ok=True)
    table.to_csv(os.path.join(res, "a13f_style.csv"))
    manifest = {
        "type": "DESCRIPTIVE (no returns of funds, no alpha, not counted in N)",
        "sha": os.environ.get("GITHUB_SHA"), "run": os.environ.get("GITHUB_RUN_ID"),
        "input_sha256": hashlib.sha256(open(path, "rb").read()).hexdigest(),
        "prices": "Alpaca SIP daily, raw for market cap, adjustment=all for momentum 12-1",
        "range": [str(START.date()), str(END.date())],
        "symbols_requested": len(symbols), "symbols_with_bars": len(raw), "symbols_rejected": sorted(bad),
        "symbol_periods": len(f),
        "periods_with_data": {k: sorted(f.per[f[k].notna()].unique()) for k in feats},
        "coverage_symbol_periods": {k: round(float(f[k].notna().mean()), 3) for k in feats},
    }
    with open(os.path.join(res, "a13f_style_manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=1)
    print(table.to_string())
    print(json.dumps({k: v for k, v in manifest.items() if k != "symbols_rejected"}, indent=1))


if __name__ == "__main__":
    main()
