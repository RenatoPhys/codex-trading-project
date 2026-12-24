import pandas as pd
import pytest

from barras.estrategias import reversao, rompimento


def _bars(prices):
    index = pd.date_range("2025-02-03 09:00", periods=len(prices), freq="5min")
    close = pd.Series(prices, index=index)
    return pd.DataFrame({"high": close + 1, "low": close - 1, "close": close})


def test_first_touch_only_and_direct_jump_to_opposite_band():
    # Em duas barras diferentes, cada preço dista exatamente um desvio da média.
    bars = _bars([10, 10, 8, 6, 10, 12, 14, 12, 12])
    targets = reversao(bars, 2, 1)
    assert targets.tolist() == [0, 0, 1, 0, -1, 0, 0, 1, 0]
    assert targets.index.equals(bars.index)
    assert str(targets.dtype) == "int8"


def test_return_inside_bands_rearms_without_crossing_mean():
    bars = _bars([12, 12, 6, 8, 4])
    # Na quarta barra, 8 está dentro das bandas e ainda abaixo da média.
    assert reversao(bars, 3, 1.2).tolist() == [0, 0, 1, 0, 1]
    assert reversao(_bars([8, 8, 14, 12, 16]), 3, 1.2).tolist() == [0, 0, -1, 0, -1]


def test_every_strict_breakout_without_holding_on_touch_or_inside_channel():
    bars = _bars([10, 11, 12, 14, 16, 15, 14, 12, 10, 10])
    signals = rompimento(bars, 2)
    assert signals.tolist() == [0, 0, 0, 1, 1, 0, 0, -1, -1, 0]
    assert signals.index.equals(bars.index)
    assert str(signals.dtype) == "int8"


def test_indicators_continue_across_sessions_and_have_no_time_filter():
    bars = _bars([10, 10, 7, 5])
    bars.index = pd.to_datetime(
        ["2025-02-03 17:55", "2025-02-03 18:00", "2025-02-04 09:00", "2025-02-04 09:05"]
    )
    assert rompimento(bars, 2).tolist() == [0, 0, -1, -1]
    assert reversao(bars, 2, 1).tolist() == [0, 0, 1, 0]


@pytest.mark.parametrize("strategy,params", [(reversao, (3, 1)), (rompimento, (3,))])
def test_no_signals_when_flat_or_warming_up_and_no_lookahead(strategy, params):
    bars = _bars([11, 11, 11, 9, 8, 11, 16, 10])
    targets = strategy(bars, *params)
    assert targets.iloc[:3].tolist() == [0, 0, 0]
    for end in range(len(bars) + 1):
        pd.testing.assert_series_equal(strategy(bars.iloc[:end], *params), targets.iloc[:end])


@pytest.mark.parametrize("window", [1, True, 2.5, "2"])
def test_invalid_window(window):
    with pytest.raises(ValueError, match="janela"):
        reversao(_bars([1, 2]), window, 1)
    with pytest.raises(ValueError, match="janela"):
        rompimento(_bars([1, 2]), window)


@pytest.mark.parametrize("z", [0, -1, True, "1", None, float("inf"), float("nan")])
def test_invalid_multiplier(z):
    with pytest.raises(ValueError, match="multiplicador z"):
        reversao(_bars([1, 2]), 2, z)
