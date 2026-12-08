import pytest

from alpaca_api import AlpacaError
from backtest import data as D


def test_429_waits_longer_each_time_then_succeeds():
    calls, slept = [], []

    def call():
        calls.append(1)
        if len(calls) < 3:
            raise AlpacaError(429, "too many requests")
        return {"SPY": []}

    assert D.with_backoff(call, sleep=slept.append) == {"SPY": []}
    assert slept == [15, 30]


def test_other_errors_are_not_retried():
    slept = []

    def call():
        raise AlpacaError(403, "forbidden")

    with pytest.raises(AlpacaError):
        D.with_backoff(call, sleep=slept.append)
    assert slept == []


def test_gives_up_after_the_last_wait():
    slept = []

    def call():
        raise AlpacaError(429, "too many requests")

    with pytest.raises(AlpacaError):
        D.with_backoff(call, sleep=slept.append)
    assert slept == list(D.BACKOFF)
