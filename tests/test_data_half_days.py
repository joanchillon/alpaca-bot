import os
import sys

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backtest"))
from data import regular_session  # noqa: E402


def test_half_day_stops_at_13():
    idx = pd.DatetimeIndex(["2025-11-28 09:25", "2025-11-28 09:30", "2025-11-28 12:55", "2025-11-28 13:00",
                            "2025-11-28 15:45", "2025-12-01 13:00", "2025-12-01 15:55", "2025-12-01 16:00"])
    got = regular_session(pd.DataFrame({"c": range(len(idx))}, index=idx)).index
    assert list(got.strftime("%m-%d %H:%M")) == ["11-28 09:30", "11-28 12:55", "12-01 13:00", "12-01 15:55"]


def test_orb_cached_minutes_stop_at_13(tmp_path, monkeypatch):
    import numpy as np
    import rev16_orb_datos as OD
    monkeypatch.setattr(OD, "CACHE", str(tmp_path))
    os.makedirs(tmp_path / "min1")
    m = np.array([570, 779, 780, 959], dtype=np.int16)
    for d in (20251128, 20251201):
        np.savez_compressed(tmp_path / "min1" / f"{d}.npz", req=np.array([0]), sym=np.zeros(4, dtype=np.int32), m=m,
                            ohlcv=np.ones((4, 5)))
    assert list(OD.load_minutes(20251128)[0].index) == [570, 779]
    assert list(OD.load_minutes(20251201)[0].index) == [570, 779, 780, 959]


def test_day_scripts_use_the_calendar_cut():
    from types import SimpleNamespace
    import rev16_day_faseA as A
    import rev16_day_faseA_f12 as B
    import pandas as pd
    rows = [{"t": pd.Timestamp(f"2022-11-25T{h}:00Z"), "o": 1, "h": 1, "l": 1, "c": 1, "v": 1, "n": 1, "vw": 1}
            for h in ("14:30", "17:59", "18:00", "20:59")]      # 9:30, 12:59, 13:00, 15:59 ET
    D = SimpleNamespace(api=SimpleNamespace(stock_bars=lambda syms, *a: {s: rows for s in syms}))
    for f in (A.minutes, B.minute_bars):
        assert list(f(D, "2022-11-25", ["SPY"])["SPY"].index.strftime("%H:%M")) == ["09:30", "12:59"]
