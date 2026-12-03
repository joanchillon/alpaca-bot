"""
Lab 10: more day trading strategies on QQQ, SPY, IWM 5 minute bars (2019 on, cut 2023). Writes results/lab10.md.

Known:
 A. 5 minute opening range (Zarattini and Aziz 2023, "Can Day Trading Really Be Profitable?"): trade in the direction
    of the first 5 minute candle from the second bar's open; stop at the other end of that candle; out at the close.
 B. 30 minute opening range breakout: buy above / short below the 9:30 to 10:00 range, stop at the other side.
 C. VWAP trend (Zarattini and Aziz 2023, VWAP paper): long while price is above VWAP, short below, checked every 5 or 30 min.
Invented:
 E. Afternoon trend day: if by 13:00 the day is up 1%+ and above VWAP, hold to the close (and the mirror for down days).
Shorts are modelled as -return (inverse ETF in practice). Costs 0.005% a side plus 0.01% slippage on stop fills.
"""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import engine as E  # noqa: E402
import lab as L  # noqa: E402

C = 0.00005
SLIP = 0.0001


def days(df):
    for d, x in df.groupby(df.index.normalize()):
        if len(x) >= 70:
            yield d, x


def orb5(df, long_only=False):
    out = {}
    for d, x in days(df):
        f = x.iloc[0]
        r = 0.0
        if f["c"] != f["o"]:
            side = 1 if f["c"] > f["o"] else -1
            if side == 1 or not long_only:
                entry = x.iloc[1]["o"]
                stop = f["l"] if side == 1 else f["h"]
                ex = x.iloc[-1]["c"]
                for _, b in x.iloc[1:].iterrows():
                    if (side == 1 and b["l"] <= stop) or (side == -1 and b["h"] >= stop):
                        ex = stop * (1 - SLIP * side)
                        break
                r = side * (ex / entry - 1) - 2 * C
        out[d] = r
    return pd.Series(out)


def orb30(df):
    out = {}
    for d, x in days(df):
        t = x.index.hour * 60 + x.index.minute
        rng, rest = x[t < 600], x[t >= 600]
        hi, lo = rng["h"].max(), rng["l"].min()
        r, side, entry = 0.0, 0, None
        for _, b in rest.iterrows():
            if side == 0:
                if b["h"] > hi:
                    side, entry, stop = 1, max(hi, b["o"]), lo
                elif b["l"] < lo:
                    side, entry, stop = -1, min(lo, b["o"]), hi
                else:
                    continue
            if (side == 1 and b["l"] <= stop) or (side == -1 and b["h"] >= stop):
                r = side * (stop / entry - 1) - 2 * C - SLIP
                break
        else:
            if side:
                r = side * (rest.iloc[-1]["c"] / entry - 1) - 2 * C
        out[d] = r
    return pd.Series(out)


def vwap_trend(df, every=1, long_only=False):
    out = {}
    for d, x in days(df):
        tp = (x["h"] + x["l"] + x["c"]) / 3
        vw = (tp * x["v"]).cumsum() / x["v"].cumsum()
        pos, r, last = 0, 0.0, None
        closes = x["c"].values
        for i in range(len(x) - 1):
            if i % every == 0:
                want = 1 if closes[i] > vw.iloc[i] else (-1 if not long_only else 0)
                if want != pos:
                    r -= C * (abs(want - pos))
                    pos = want
            r += pos * (closes[i + 1] / closes[i] - 1)
        r -= C * abs(pos)
        out[d] = r
    return pd.Series(out)


def trend_day(df, thr=0.01):
    out = {}
    for d, x in days(df):
        t = x.index.hour * 60 + x.index.minute
        tp = (x["h"] + x["l"] + x["c"]) / 3
        vw = (tp * x["v"]).cumsum() / x["v"].cumsum()
        at = x[t == 775]                   # bar ending 13:00
        r = 0.0
        if len(at):
            p, v0, o = at["c"].iloc[0], vw[at.index[0]], x.iloc[0]["o"]
            side = 1 if (p / o - 1 > thr and p > v0) else (-1 if (p / o - 1 < -thr and p < v0) else 0)
            if side:
                r = side * (x.iloc[-1]["c"] / p - 1) - 2 * C
        out[d] = r
    return pd.Series(out)


def main():
    from data import Data
    D = Data()
    i5 = D.intraday(["QQQ", "SPY", "IWM"])
    md = ["# Lab 10: more day trading strategies (5 minute bars, 2019 on, cut 2023)", "",
          "| strategy | fund | CAGR | worst drop | Sharpe | before 2023 | 2023 on | trade days | win rate |",
          "|---|---|---|---|---|---|---|---|---|"]
    tests = {
        "A. 5 min opening range, long and short": lambda df: orb5(df),
        "A2. 5 min opening range, long only": lambda df: orb5(df, long_only=True),
        "B. 30 min opening range breakout": orb30,
        "C. VWAP trend, every 5 min": lambda df: vwap_trend(df, 1),
        "C2. VWAP trend, every 30 min": lambda df: vwap_trend(df, 6),
        "C3. VWAP trend, long only, every 30 min": lambda df: vwap_trend(df, 6, True),
        "E. afternoon trend day (1% and VWAP by 13:00)": trend_day,
        "E2. afternoon trend day (0.5%)": lambda df: trend_day(df, 0.005),
    }
    series = {}
    for name, fn in tests.items():
        for sym in ("QQQ", "SPY", "IWM"):
            r = fn(i5[sym]).sort_index()
            series[f"{name} | {sym}"] = r
            m, a, b = E.metrics(r), E.metrics(r[r.index < "2023-01-01"]), E.metrics(r[r.index >= "2023-01-01"])
            traded = (r != 0)
            md.append(f"| {name} | {sym} | {m['cagr']*100:.1f}% | {m['max_dd']*100:.1f}% | {m['sharpe']:.2f} | "
                      f"{a['cagr']*100:.1f}% | {b['cagr']*100:.1f}% | {traded.mean()*100:.0f}% | {(r[traded] > 0).mean()*100:.0f}% |")
            print(name, sym, f"{m['cagr']*100:.1f}%", flush=True)
    # correlation of the better ones with QQQ momentum, if available
    try:
        nm = pd.read_csv(os.path.join(L.OUT, "daily_intraday.csv"), index_col=0, parse_dates=True)["noise_qqq_longshort"]
        md += ["", "Correlation with QQQ momentum (live): " + ", ".join(
            f"{k}: {pd.concat([v, nm], axis=1).dropna().corr().iloc[0, 1]:.2f}" for k, v in series.items()
            if E.metrics(v)["sharpe"] > 0.5)]
    except Exception as e:
        print("corr", e)
    open(os.path.join(L.OUT, "lab10.md"), "w").write("\n".join(md) + "\n")
    pd.DataFrame(series).to_csv(os.path.join(L.OUT, "daily_lab10.csv"), float_format="%.6g")


if __name__ == "__main__":
    main()
