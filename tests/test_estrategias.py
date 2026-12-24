import pandas as pd
import pytest

from barras.estrategias import donchian


def _bars(prices):
    index = pd.date_range("2025-02-03 09:00", periods=len(prices), freq="5min")
    close = pd.Series(prices, index=index, dtype=float)
    return pd.DataFrame({"open": close, "high": close + 1, "low": close - 1, "close": close})


def test_donchian_uses_previous_extremes_and_holds_on_a_touch():
    bars = _bars([10, 11, 12, 14, 13, 12, 10, 10, 13])
    # 12 toca a máxima em t=2 e a mínima em t=5. Nenhum toque rompe o canal.
    assert donchian(bars, 2).tolist() == [0, 0, 0, 1, 1, 1, -1, -1, 1]


def test_closing_targets_are_independent_of_future_bars():
    bars = _bars([10, 13, 12, 16, 14, 7, 8, 20])
    targets = donchian(bars, 3)
    pd.testing.assert_index_equal(targets.index, bars.index)
    for end in range(len(bars) + 1):
        pd.testing.assert_series_equal(donchian(bars.iloc[:end], 3), targets.iloc[:end])


@pytest.mark.parametrize("window", [1, 2.5])
def test_invalid_window(window):
    with pytest.raises(ValueError, match="janela"):
        donchian(_bars([10, 11, 12]), window)
