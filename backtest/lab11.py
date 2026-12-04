"""Lab 11: dips and swing decided and filled at the 15:25 price (what the live bot sees) instead of the close.
Same stocks (today's 100 biggest, 2019 on, 5 minute data), same rules. Writes results/lab11.md."""
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import engine as E  # noqa: E402
import lab as L  # noqa: E402
import universes as U  # noqa: E402
from lab4 import DIPS, SWING  # noqa: E402


def at_1525(daily, i5):
    """Daily bars whose 'close' is the price at 15:25 (close of the 15:20 bar)."""
    out = {}
    for s, df in daily.items():
        x = i5.get(s)
        if x is None or not len(x):
            continue
        t = x.index.hour * 60 + x.index.minute
        p = x[t == 920]["c"]
        p.index = p.index.normalize()
        d = df[df.index >= "2019-01-01"].copy()
        d["c"] = p.reindex(d.index)
        out[s] = d.dropna(subset=["c"])
    return out


def main():
    from data import Data
    D = Data()
    syms = sorted(set(U.LARGE) | {"SPY"})
    daily = D.daily(syms)
    i5 = D.intraday(syms)
    late = at_1525(daily, i5)
    spy_c, spy_l = daily["SPY"][daily["SPY"].index >= "2019-01-01"], late["SPY"]
    md = ["# Lab 11: deciding at 15:25 instead of the close (2019 on)", "",
          "| strategy | version | CAGR | worst drop | Sharpe | trades |", "|---|---|---|---|---|---|"]
    for name, p in (("Daily dips", DIPS), ("Swing (live rules)", {**SWING, "trend": True, "spy_exit": True})):
        for label, data, spy in (("signal and fill at the close (backtests)", {s: daily[s][daily[s].index >= "2019-01-01"] for s in U.LARGE if s in daily}, spy_c),
                                 ("signal and fill at 15:25 (live)", {s: late[s] for s in U.LARGE if s in late}, spy_l)):
            r, t = E.daily_portfolio(data, spy, p)
            m = E.metrics(r[r.index >= "2020-01-01"])
            md.append(f"| {name} | {label} | {m['cagr']*100:.1f}% | {m['max_dd']*100:.1f}% | {m['sharpe']:.2f} | {len(t)} |")
            print(name, label, flush=True)
    open(os.path.join(L.OUT, "lab11.md"), "w").write("\n".join(md) + "\n")


if __name__ == "__main__":
    main()
