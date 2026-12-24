import numpy as np
import pandas as pd
import pytest

from barras.indicadores import cruzamento, impulso, pullback, rsi_retorno, sequencia


def _bars(prices):
    index = pd.date_range("2025-02-03 09:00", periods=len(prices), freq="5min")
    close = pd.Series(prices, index=index, dtype=float)
    return pd.DataFrame(dict(open=close, high=close+1, low=close-1, close=close))


def test_indicators_trigger_once_and_skip_warmup():
    crossing = _bars([10] * 6 + [11, 12, 2, 2])
    assert cruzamento(crossing, 2).tolist() == [0] * 6 + [1, 0, -1, 0]
    assert sequencia(_bars([5, 6, 7, 8, 9, 8, 7, 6]), 2).tolist() == [0, 0, -1, 0, 0, 0, 1, 0]
    assert rsi_retorno(_bars([10, 9, 8, 10, 15, 3]), 2).tolist() == [0, 0, 0, 1, 0, -1]
    assert not rsi_retorno(_bars([5, 6, 7, 8, 9]), 2).any()
    assert not rsi_retorno(_bars([5, 5, 5, 5, 9]), 2).any()
    trend = _bars([10, 11, 12, 13, 14, 15, 14, 16, 17])
    assert pullback(trend, 2).tolist() == [0]*7 + [1, 0]
    assert pullback(100 - trend, 2).tolist() == [0]*7 + [-1, 0]


def test_impulse_compares_body_with_previous_range_only():
    bars = _bars([10, 10, 14])
    bars.iloc[-1, :] = [10, 19, 5, 14]
    assert impulso(bars, 2).tolist() == [0, 0, 1]
    bars.iloc[-1, :] = [14, 19, 5, 10]
    assert impulso(bars, 2).tolist() == [0, 0, -1]


@pytest.mark.parametrize("signal", [cruzamento, pullback, impulso, rsi_retorno, sequencia])
def test_indicators_ignore_future(signal):
    bars = _bars(np.random.default_rng(42).integers(100, 200, 30))
    full = signal(bars, 4)
    assert full.dtype == np.int8
    for i in range(1, len(bars)):
        pd.testing.assert_series_equal(signal(bars.iloc[:i], 4), full.iloc[:i])
