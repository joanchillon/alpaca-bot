"""
Runs every strategy variant listed in backtest/request.json and writes results/ :

  results/summary.md                 one table per strategy, all variants, in and out of sample
  results/variants.csv               the same numbers, machine readable
  results/trades_<strategy>_<variant>.csv   trade by trade, with features for slicing
  results/daily_<strategy>.csv       daily returns of every variant (for combining strategies)

Usage: python backtest/run.py [request.json]
"""

import json
import os
import sys
import time
import traceback

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import engine as E  # noqa: E402
import universes as U  # noqa: E402

OUT = os.environ.get("BT_OUT", os.path.join(os.path.dirname(HERE), "results"))


def fmt(m, k, pct=True):
    v = m.get(k)
    if v is None:
        return ""
    if k in ("trades", "trades_per_year"):
        return f"{v:.0f}"
    if k in ("sharpe", "calmar", "profit_factor"):
        return f"{v:.2f}"
    return f"{v * 100:.1f}%" if pct else f"{v:.2f}"


def table(name, results):
    lines = [f"## {name}", "",
             "| variant | CAGR all | max DD | Sharpe | CAGR in | CAGR out | Sharpe out | DD out | trades/yr | win | avg trade | PF |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for v, m in results.items():
        a, i, o = m["all"], m["in"], m["out"]
        lines.append("| " + " | ".join([v, fmt(a, "cagr"), fmt(a, "max_dd"), fmt(a, "sharpe"), fmt(i, "cagr"),
                                          fmt(o, "cagr"), fmt(o, "sharpe"), fmt(o, "max_dd"), fmt(a, "trades_per_year"),
                                          fmt(a, "win_rate"), fmt(a, "avg_trade"), fmt(a, "profit_factor")]) + " |")
    return "\n".join(lines) + "\n"


def md_frame(df):
    cols = [str(c) for c in df.columns]
    out = ["| | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|"]
    for i, row in df.iterrows():
        out.append(f"| {i} | " + " | ".join("" if pd.isna(v) else f"{v:g}" for v in row) + " |")
    return "\n".join(out) + "\n"


def yearly(r):
    return (1 + r).groupby(r.index.year).prod() - 1


def main():
    req_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "request.json")
    req = json.load(open(req_path))
    os.makedirs(OUT, exist_ok=True)
    from data import Data
    D = Data()
    t0 = time.time()

    need_daily = set(U.SPY)
    if "daily" in req:
        need_daily |= set(U.ETFS) | set(U.LARGE)
    if "swing" in req:
        need_daily |= set(U.LARGE)
    if "intraday" in req:
        need_daily |= {"SPY", "QQQ"} | set(U.LARGE)
    if "orb" in req or "orb1m" in req:
        need_daily |= set(U.ORB)
    if "wheel" in req:
        need_daily |= set(U.WHEEL)
    print("daily data...", flush=True)
    daily = D.daily(sorted(need_daily))
    spy = daily["SPY"]
    spy = spy[spy.index >= "2016-01-01"]
    print(f"  done {time.time() - t0:.0f}s", flush=True)

    all_rows, md = [], ["# Backtest results", "",
                        f"Run {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC. In sample = before {E.SPLIT.date()}, "
                        "out of sample = after (rules are chosen on in sample only).", ""]
    bench = E.metrics(spy["c"].pct_change().dropna())
    md.append(f"Benchmark SPY buy and hold: CAGR {bench['cagr'] * 100:.1f}%, max DD {bench['max_dd'] * 100:.1f}%, "
              f"Sharpe {bench['sharpe']:.2f}\n")

    def record(strategy, variant, r, t, keep_trades):
        m = E.split_metrics(r, t)
        row = {"strategy": strategy, "variant": variant}
        for part in ("all", "in", "out"):
            for k, v in m[part].items():
                row[f"{part}_{k}"] = v
        all_rows.append(row)
        if keep_trades and len(t):
            t.to_csv(os.path.join(OUT, f"trades_{strategy}_{variant}.csv"), index=False, float_format="%.5g")
        return m

    for strategy in ("daily", "swing", "orb", "orb1m", "intraday", "crypto", "wheel"):
        if strategy not in req:
            continue
        print(f"{strategy}...", flush=True)
        results, dailies = {}, {}
        try:
            if strategy == "intraday":
                etf5 = D.intraday(["SPY", "QQQ"])
                need_eod = any(v.get("kind") == "eod_reversal" for v in req[strategy].values())
                large5 = D.intraday(U.LARGE) if need_eod else {}
            if strategy == "orb1m":
                intraday = D.intraday(U.ORB)
                prep = E.orb_prepare(intraday, daily)
                del intraday
                top = max(p.get("top_n", 10) for p in req[strategy].values())
                cand_all = E.orb_candidates(prep, {"top_n": top})
                want = {}
                for _, row in cand_all.iterrows():
                    want.setdefault(row["date"], []).append(row["symbol"])
                print(f"  1 min bars for {len(want)} days...", flush=True)
                minutes = D.minute_days(want)
            if strategy == "orb":
                intraday = D.intraday(U.ORB)
                prep = E.orb_prepare(intraday, daily)
                del intraday
            if strategy == "crypto":
                hourly = D.crypto_hourly(U.CRYPTO)
            for variant, p in req[strategy].items():
                t1 = time.time()
                if strategy == "daily":
                    uni = {s: daily[s] for s in (U.ETFS if p.get("universe", "etfs") == "etfs" else U.LARGE) if s in daily}
                    r, t = E.daily_portfolio(uni, spy, {**p, "kind": "rsi2"})
                elif strategy == "swing":
                    uni = {s: daily[s] for s in U.LARGE if s in daily}
                    r, t = E.daily_portfolio(uni, spy, p)
                elif strategy == "orb":
                    pp = dict(p)
                    if pp.get("universe") == "bot":
                        sub = {s: prep[s] for s in U.DAY_BOT if s in prep}
                    else:
                        sub = prep
                    r, t = E.orb(sub, spy, pp)
                elif strategy == "intraday":
                    sym = p.get("symbol", "SPY")
                    if p["kind"] == "noise":
                        r, t = E.noise_momentum(etf5[sym], daily[sym], p)
                    elif p["kind"] == "last_half":
                        r, t = E.last_half_hour(etf5[sym], daily[sym], p)
                    elif p["kind"] == "eod_reversal":
                        r, t = E.eod_reversal(large5, daily, spy, p)
                elif strategy == "orb1m":
                    cand = E.orb_candidates(prep, p)
                    r, t = E.orb_1min(cand, minutes, spy, p)
                elif strategy == "crypto":
                    r, t = E.crypto(hourly, p)
                elif strategy == "wheel":
                    uni = {s: daily[s][daily[s].index >= "2016-01-01"] for s in p.get("symbols", U.WHEEL) if s in daily}
                    r, t = E.wheel(uni, p)
                r = r[r.index >= "2016-01-01"]
                results[variant] = record(strategy, variant, r, t, p.get("keep_trades", False))
                dailies[variant] = r
                a = results[variant]["all"]
                print(f"  {variant}: CAGR {a.get('cagr', 0) * 100:.1f}% DD {a.get('max_dd', 0) * 100:.1f}% "
                      f"trades {a.get('trades', 0)} ({time.time() - t1:.0f}s)", flush=True)
            md.append(table(strategy, results))
            yr = pd.DataFrame({v: yearly(r) for v, r in dailies.items()})
            md.append("Per year (%):\n\n" + md_frame((yr * 100).round(1)) + "\n")
            pd.DataFrame(dailies).to_csv(os.path.join(OUT, f"daily_{strategy}.csv"), float_format="%.6g")
        except Exception as e:
            traceback.print_exc()
            md.append(f"## {strategy}\n\nFAILED: {e}\n")
    if req.get("ivcheck"):
        try:
            import iv_check
            iv_check.main()
        except Exception:
            traceback.print_exc()
    pd.DataFrame(all_rows).to_csv(os.path.join(OUT, "variants.csv"), index=False, float_format="%.5g")
    with open(os.path.join(OUT, "summary.md"), "w") as f:
        f.write("\n".join(md))
    print(f"total {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
