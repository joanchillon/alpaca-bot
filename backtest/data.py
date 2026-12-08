"""
Historical data from Alpaca, cached on disk (GitHub Actions keeps the cache between runs).

Raw prices never go into the repo (Alpaca's data terms); only backtest results do.
"""

import os
import pickle
import sys
import time
from datetime import datetime, timedelta, timezone

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from alpaca_api import Alpaca, AlpacaError, iso  # noqa: E402

CACHE = os.environ.get("BT_CACHE", os.path.expanduser("~/.btcache"))
ET = "America/New_York"
# NYSE sessions that close at 13:00 ET. SIP bars include extended hours, so a 9:30-16:00 filter is not enough on these
# days (BUG-A3). Extend the list for new years.
HALF_DAYS = frozenset(pd.Timestamp(d) for d in (
    "2016-11-25", "2017-07-03", "2017-11-24", "2018-07-03", "2018-11-23", "2018-12-24", "2019-07-03", "2019-11-29",
    "2019-12-24", "2020-11-27", "2020-12-24", "2021-11-26", "2022-11-25", "2023-07-03", "2023-11-24", "2024-07-03",
    "2024-11-29", "2024-12-24", "2025-07-03", "2025-11-28", "2025-12-24", "2026-11-27", "2026-12-24"))


def regular_session(x):
    """Rows of a New York time indexed frame inside regular hours (9:30 to 16:00, or to 13:00 on half days)."""
    t = x.index.hour * 60 + x.index.minute
    end = x.index.normalize().isin(HALF_DAYS)
    return x[(t >= 570) & ((t < 780) | ((t < 960) & ~end))]
BACKOFF = (15, 30, 60, 60, 60)     # seconds; the data key's limit is per minute and two labs can share it


def with_backoff(call, sleep=time.sleep):
    """Run call(); on HTTP 429 (after alpaca_api's own short retries) wait longer and try again."""
    for wait in BACKOFF:
        try:
            return call()
        except AlpacaError as e:
            if e.status != 429:
                raise
            print(f"  rate limited, waiting {wait}s", flush=True)
            sleep(wait)
    return call()


def _path(kind, sym):
    return os.path.join(CACHE, kind, sym.replace("/", "_") + ".pkl")


def _load(kind, sym):
    p = _path(kind, sym)
    if os.path.exists(p):
        with open(p, "rb") as f:
            return pickle.load(f)
    return None


def _save(kind, sym, df):
    p = _path(kind, sym)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        pickle.dump(df, f)


def _frame(rows):
    if not rows:
        return pd.DataFrame(columns=["o", "h", "l", "c", "v"], dtype="float64")
    df = pd.DataFrame(rows).set_index("t").sort_index()
    df = df[~df.index.duplicated(keep="last")]
    return df[["o", "h", "l", "c", "v"]].astype("float64")


SIP_FLOOR = datetime(2016, 1, 1, tzinfo=timezone.utc)   # Alpaca's SIP history starts on 2016-01-04


class Data:
    def __init__(self, api=None):
        self.api = api or Alpaca(feed="sip")
        self.end = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)

    def _fetch(self, kind, symbols, timeframe, start, fetch):
        """Fetch only what's missing from the cache (new symbols in full, old ones from their last bar)."""
        out = {}
        todo = {}
        for s in symbols:
            df = _load(kind, s)
            if df is not None and len(df):
                df = df.astype("float64")      # heals frames saved as object by an empty backfill (BUG-A2 fix, 8 dec)
                out[s] = df
                first = df.index[0].to_pydatetime()
                last = df.index[-1].to_pydatetime()
                # The cache may have been filled by a script that asked for a later start: backfill [start, first).
                if first > max(start, SIP_FLOOR) + timedelta(days=7):
                    todo.setdefault((start, first - timedelta(minutes=1)), []).append(s)
                if last < self.end - timedelta(days=3):
                    todo.setdefault((last + timedelta(minutes=1), self.end), []).append(s)
            else:
                todo.setdefault((start, self.end), []).append(s)
        for (since, until), syms in todo.items():
            for i in range(0, len(syms), 20):
                chunk = syms[i:i + 20]
                t0 = time.time()
                raw = with_backoff(lambda: fetch(chunk, timeframe, since, until))
                for s in chunk:
                    new = _frame(raw.get(s, []))
                    if s in out and not len(new):
                        continue
                    df = pd.concat([out[s], new]).astype("float64") if s in out else new
                    df = df[~df.index.duplicated(keep="last")].sort_index()
                    out[s] = df
                    _save(kind, s, df)
                print(f"  {kind}: {len(chunk)} symbols from {since:%Y-%m-%d} in {time.time() - t0:.0f}s", flush=True)
        return out

    def daily(self, symbols, start=datetime(2015, 1, 1, tzinfo=timezone.utc)):
        def fetch(chunk, tf, since, end):
            return self.api.stock_bars(chunk, tf, since, end)
        d = self._fetch("day", symbols, "1Day", start, fetch)
        for s, df in d.items():
            if len(df):
                df.index = df.index.tz_convert(ET).normalize().tz_localize(None)
        return d

    def intraday(self, symbols, start=datetime(2019, 1, 1, tzinfo=timezone.utc)):
        """5 minute bars, regular session only, index in New York time."""
        def fetch(chunk, tf, since, end):
            return self.api.stock_bars(chunk, tf, since, end)
        d = self._fetch("5min", symbols, "5Min", start, fetch)
        out = {}
        for s, df in d.items():
            if not len(df):
                continue
            x = df.copy()
            x.index = x.index.tz_convert(ET).tz_localize(None)
            out[s] = regular_session(x)
        return out

    def crypto_hourly(self, symbols, start=datetime(2021, 1, 1, tzinfo=timezone.utc)):
        def fetch(chunk, tf, since, end):
            return self.api.crypto_bars(chunk, tf, since)
        d = self._fetch("crypto1h", symbols, "1Hour", start, fetch)
        for s, df in d.items():
            if len(df):
                df.index = df.index.tz_convert("UTC").tz_localize(None)
        return d


    def minute_days(self, day_symbols):
        """1 minute bars for chosen (day -> [symbols]) only, regular session, New York time."""
        out = {}
        for day, syms in sorted(day_symbols.items()):
            key = f"{day:%Y%m%d}_" + "_".join(sorted(syms)).replace("/", "")
            p = os.path.join(CACHE, "1min", key[:120] + ".pkl")
            if os.path.exists(p):
                with open(p, "rb") as f:
                    out[day] = pickle.load(f)
                continue
            start = pd.Timestamp(day).tz_localize(ET) + pd.Timedelta(minutes=570)
            end = start + pd.Timedelta(minutes=390)
            raw = with_backoff(lambda: self.api.stock_bars(sorted(syms), "1Min", start.to_pydatetime(), end.to_pydatetime()))
            frames = {}
            for s in syms:
                df = _frame(raw.get(s, []))
                if len(df):
                    df.index = df.index.tz_convert(ET).tz_localize(None)
                frames[s] = df
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                pickle.dump(frames, f)
            out[day] = frames
        return {d: {s: regular_session(f) if len(f) else f for s, f in v.items()} for d, v in out.items()}
