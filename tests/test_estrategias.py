import pandas as pd
import pytest

from barras.estrategias import donchian, rsi_trend


def _bars(prices):
    index = pd.date_range("2025-02-03 09:00", periods=len(prices), freq="5min")
    close = pd.Series(prices, index=index, dtype=float)
    return pd.DataFrame({"open": close, "high": close + 1, "low": close - 1, "close": close})


def test_donchian_uses_previous_extremes_and_holds_on_a_touch():
    bars = _bars([10, 11, 12, 14, 13, 12, 10, 10, 13])
    # 12 toca a máxima em t=2 e a mínima em t=5. Nenhum toque rompe o canal.
    assert donchian(bars, 2).tolist() == [0, 0, 0, 1, 1, 1, -1, -1, 1]


def test_rsi_wilder_seed_and_smoothing():
    bars = _bars([10, 13, 12, 14, 13, 11, 10, 9, 10, 11])
    # Médias iniciais de ganho 5/3 e perda 1/3. RSI de 83,33, 66,67 e 41,67.
    assert rsi_trend(bars, 3).tolist() == [0, 0, 0, 1, 1, 0, 0, -1, -1, 0]


def test_rsi_exits_at_50_and_can_reverse_directly():
    bars = _bars([100, 101, 102, 101, 99, 100, 110, 90, 120])
    assert rsi_trend(bars, 2).tolist() == [0, 0, 1, 0, -1, 0, 1, -1, 1]


def test_rsi_roundoff_at_exactly_30_does_not_open_a_short():
    assert rsi_trend(_bars([1000, 1075, 1075, 900]), 3).tolist() == [0, 0, 0, 0]


@pytest.mark.parametrize("prices", [[10, 7, 14], [10, 13, 6], [10, 19, 18], [10, 1, 2], [10] * 5])
def test_rsi_requires_strict_threshold_and_matching_direction(prices):
    assert rsi_trend(_bars(prices), 2).eq(0).all()


@pytest.mark.parametrize("strategy", [donchian, rsi_trend])
def test_closing_targets_are_independent_of_future_bars(strategy):
    bars = _bars([10, 13, 12, 16, 14, 7, 8, 20])
    targets = strategy(bars, 3)
    pd.testing.assert_index_equal(targets.index, bars.index)
    for end in range(len(bars) + 1):
        pd.testing.assert_series_equal(strategy(bars.iloc[:end], 3), targets.iloc[:end])


@pytest.mark.parametrize("strategy", [donchian, rsi_trend])
@pytest.mark.parametrize("window", [1, 2.5])
def test_invalid_window(strategy, window):
    with pytest.raises(ValueError, match="janela"):
        strategy(_bars([10, 11, 12]), window)
