"""Lab 7: can swing (the weakest after the survivorship fix) be made sturdier? S&P 500 as it was, 2016 on."""
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import engine as E  # noqa: E402
import lab as L  # noqa: E402
from lab4 import SWING, sp500_members, stats, top_by_dollar_volume, bootstrap  # noqa: E402


def main():
    from data import Data
    D = Data()
    spy = D.daily(["SPY"])["SPY"]
    spy = spy[spy.index >= "2015-01-01"]
    member = sp500_members(spy.index)
    daily = D.daily(sorted(member.columns))
    have = [s for s in member.columns if s in daily and len(daily[s]) > 20]
    top = top_by_dollar_volume(daily, member[have], 100)
    uni = {s: daily[s] for s in have}
    md = ["# Lab 7: sturdier swing (S&P 500 as it was each day)", "",
          "| version | CAGR | worst drop | Sharpe | 2016 to 2022 | 2023 on | 2022 | bad luck 5% |", "|---|---|---|---|---|---|---|---|"]
    variants = {
        "live: 55/20, SPY filter on entries": {},
        "+ sell everything when SPY falls below its 200d avg": {"spy_exit": True},
        "+ stock's 50d avg above its 200d avg": {"trend": True},
        "+ both": {"spy_exit": True, "trend": True},
        "+ 3 ATR trailing stop": {"atr_stop": 3},
        "+ SPY exit and 3 ATR stop": {"spy_exit": True, "atr_stop": 3},
        "20 slots instead of 10": {"slots": 20},
        "20 slots + SPY exit": {"slots": 20, "spy_exit": True},
    }
    for name, extra in variants.items():
        r, t = E.daily_portfolio(uni, spy, {**SWING, **extra, "member": top})
        r = r[r.index >= "2016-01-01"]
        m, a, b, bs = stats(r), stats(r[r.index < "2023-01-01"]), stats(r[r.index >= "2023-01-01"]), bootstrap(r)
        y22 = (1 + r[r.index.year == 2022]).prod() - 1
        md.append(f"| {name} | {m['cagr']*100:.1f}% | {m['dd']*100:.1f}% | {m['sharpe']:.2f} | {a['cagr']*100:.1f}% | "
                  f"{b['cagr']*100:.1f}% | {y22*100:.1f}% | {bs['p5']*100:.1f}% |")
        print(name, flush=True)
    open(os.path.join(L.OUT, "lab7.md"), "w").write("\n".join(md) + "\n")


if __name__ == "__main__":
    main()
