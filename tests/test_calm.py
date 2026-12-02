import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "backtest"))

import strategies  # noqa: E402


def backtest_weights(c):
    r1 = c.pct_change()
    v20, v5 = r1.rolling(20).std(), r1.rolling(5).std()
    spike = (v20 > v20.rolling(252).quantile(0.8)).rolling(30).max() > 0
    sig = (spike & (v5 < 0.6 * v20)).astype(float)
    entries = sig.diff().clip(lower=0)
    return sum(entries.shift(i).fillna(0) for i in range(20)).clip(upper=1)


def test_live_rule_matches_backtest():
    rng = np.random.default_rng(3)
    vol = np.where((np.arange(900) // 120) % 2, 0.025, 0.007)       # calm and stormy stretches
    c = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, vol))))
    w = backtest_weights(c)
    checked = held = 0
    for t in range(400, 900):
        live = strategies.calm_should_hold(list(c.iloc[:t + 1]))
        assert live == bool(w.iloc[t] > 0), t
        checked += 1
        held += live
    assert 0 < held < checked
