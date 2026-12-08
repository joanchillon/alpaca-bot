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
