import pandas as pd
import pytest

from barras.sessao import canal_diario, faixa_abertura, gap


def _bars(day, prices):
    index = pd.date_range(f"2025-02-{day:02} 09:00", periods=len(prices), freq="5min")
    return pd.DataFrame({col: prices for col in ("open", "high", "low", "close")}, index=index)


def test_opening_range_requires_strict_crossing_and_rearms_after_return():
    bars = _bars(3, [100] * 6 + [110, 115, 120, 110, 115, 90, 85])
    bars.loc[bars.index[2], "high"] = 110
    bars.loc[bars.index[4], "low"] = 90
    assert faixa_abertura(bars, 6).tolist() == [0] * 6 + [0, 1, 0, 0, 1, 0, -1]


@pytest.mark.parametrize("window", [6, 12, 24])
@pytest.mark.parametrize("missing", [0, 3])
def test_missing_open_or_hole_in_range_disables_only_that_day(window, missing):
    first = _bars(3, [100] * window + [120])
    other = _bars(4, [100] * window + [95])
    bars = pd.concat([first.drop(first.index[missing]), other])
    assert faixa_abertura(bars, window).tolist() == [0] * (2 * window) + [-1]


def test_daily_channel_uses_whole_previous_sessions_and_ignores_current_extremes():
    first = _bars(7, [100, 100])
    first.loc[first.index[0], ["high", "low"]] = [130, 70]
    middle = _bars(10, [110, 90])
    last = _bars(11, [110, 115, 135, 140, 90, 85, 65])
    bars = pd.concat([first, middle, last])
    assert canal_diario(bars, 1).tolist() == [0] * 4 + [0, 1, 0, 0, 0, -1, 0]
    assert canal_diario(bars, 2).tolist() == [0] * 4 + [0, 0, 1, 0, 0, 0, -1]
    assert not canal_diario(bars, 5).any()


def _gap_day(side):
    previous = _bars(3, [99_500, 100_000])
    today = _bars(4, [100_000 - side * 200] * 12 + [100_000 - side * 50] * 3)
    return pd.concat([previous, today])


@pytest.mark.parametrize("side", [1, -1])
def test_gap_uses_original_size_and_signals_once_at_ten(side):
    bars = _gap_day(side)
    assert gap(bars, 200).tolist() == [0] * 14 + [side, 0, 0]
    assert not gap(bars, 400).any()
    assert not gap(bars.drop(bars.index[2]), 100).any()
    assert not gap(bars.drop(bars.index[8]), 100).any()
    assert not gap(bars.drop(bars.index[14]), 100).any()


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("minute", [0, 30, 60])
def test_gap_is_filled_by_intrabar_touch_even_if_close_moves_away(side, minute):
    bars = _gap_day(side)
    bars.loc[bars.index[2 + minute // 5], "high" if side == 1 else "low"] = 100_000
    assert not gap(bars, 100).any()


@pytest.mark.parametrize("signal,parameter", [(faixa_abertura, 6), (canal_diario, 1), (gap, 100)])
def test_signals_are_unchanged_by_future_bars(signal, parameter):
    bars = _gap_day(-1)
    expected = signal(bars, parameter)
    assert expected.index.equals(bars.index)
    assert str(expected.dtype) == "int8"
    assert expected.abs().sum() > 0
    for end in range(len(bars) + 1):
        pd.testing.assert_series_equal(signal(bars.iloc[:end], parameter), expected.iloc[:end])


@pytest.mark.parametrize("signal", [faixa_abertura, canal_diario, gap])
@pytest.mark.parametrize("parameter", [0, -1, True, 1.25])
def test_invalid_parameter(signal, parameter):
    with pytest.raises(ValueError):
        signal(_gap_day(1), parameter)
