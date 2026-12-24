import pandas as pd
import pytest

from barras.contexto import CONTEXTO


CASES = {
    "dia_estreito": [(100, 104, 99, 104), (104, 107, 103, 105), (105, 106, 94, 95)],
    "varre_canal": [(95, 97, 89, 89), (89, 93, 88, 91), (91, 99, 90, 96)],
    "gap_tendencia": [(98, 102, 98, 100), (100, 102, 99, 101), (101, 102, 99, 101)],
    "falha_trend": [(97, 100, 96, 100), (100, 102, 100, 102), (102, 106, 94, 95)],
    "reteste": [(109, 114, 109, 111), (111, 114, 110, 112), (112, 115, 109, 113)],
    "exaustao_dia": [(110, 110, 90, 90), (90, 97, 90, 95), (92, 97, 90, 94)],
}


def _example(rule, minutes=60):
    columns = ["open", "high", "low", "close"]
    daily = pd.DataFrame([
        (95 if rule == "gap_tendencia" else 101, 110, 90, 99),
        (99, 110, 90, 100),
        (100, 104, 96, 97),
        (97, 150, 40, 135),  # O fechamento do próprio pregão ainda é desconhecido.
    ], columns=columns, index=pd.bdate_range("2025-01-02", periods=4))
    start = daily.index[-1] + pd.Timedelta(minutes=540 + minutes - 5)
    index = pd.date_range(start, periods=3, freq=f"{minutes}min")
    return pd.DataFrame(CASES[rule], columns=columns, index=index), daily


def _mirror(frame):
    return (200 - frame).rename(columns={"high": "low", "low": "high"})


@pytest.mark.parametrize("rule", list(CASES))
@pytest.mark.parametrize("minutes", [15, 30, 60, 120])
def test_one_event_in_either_direction_after_exactly_n_sessions(rule, minutes):
    bars, daily = _example(rule, minutes)
    signal = CONTEXTO[rule]
    expected = [1, 0, 0] if rule == "gap_tendencia" else [0, 1, 0]
    result = signal(bars, 3, daily=daily, minutes=minutes)
    assert result.tolist() == expected
    assert result.index.equals(bars.index)
    assert str(result.dtype) == "int8"
    reflected = signal(_mirror(bars), 3, daily=_mirror(daily), minutes=minutes)
    pd.testing.assert_series_equal(reflected, -result)
    assert not signal(bars, 3, daily=daily.iloc[1:], minutes=minutes).any()


@pytest.mark.parametrize("rule", list(CASES))
def test_each_prefix_ignores_unseen_intraday_and_daily_prices(rule):
    bars, daily = _example(rule)
    signal = CONTEXTO[rule]
    full = signal(bars, 3, daily=daily, minutes=60)
    for end in range(len(bars) + 1):
        visible = bars.iloc[:end]
        prefix = daily.iloc[:-1].copy()
        if end:
            prefix.loc[daily.index[-1]] = [
                visible.open.iloc[0], visible.high.max(), visible.low.min(), visible.close.iloc[-1]
            ]
        result = signal(visible, 3, daily=prefix, minutes=60)
        pd.testing.assert_series_equal(result, full.iloc[:end])


def test_gap_requires_the_actual_open_and_previous_session_close():
    bars, daily = _example("gap_tendencia")
    signal = CONTEXTO["gap_tendencia"]
    assert not signal(bars.iloc[1:], 3, daily=daily, minutes=60).any()
    daily.loc[daily.index[-2], "close"] = bars.open.iloc[0]
    assert not signal(bars, 3, daily=daily, minutes=60).any()


def test_sweeping_both_extremes_invalidates_the_recapture():
    bars, daily = _example("varre_canal")
    bars.loc[bars.index[0], "high"] = 111
    assert not CONTEXTO["varre_canal"](bars, 3, daily=daily, minutes=60).any()


def test_retest_cannot_use_a_breakout_from_yesterday():
    bars, daily = _example("reteste")
    earlier = bars.iloc[[0]].copy()
    earlier.index -= pd.Timedelta(days=1)
    blocks = pd.concat([earlier, bars.iloc[[1]]])
    daily.loc[daily.index[-2]] = earlier.iloc[0]
    daily.loc[pd.Timestamp("2025-01-01")] = daily.iloc[0]
    daily = daily.sort_index()
    blocks.loc[bars.index[1]] = [112, 116, 110, 115]
    assert not CONTEXTO["reteste"](blocks, 3, daily=daily, minutes=60).any()


@pytest.mark.parametrize("rule", list(CASES))
def test_invalid_context_window(rule):
    bars, daily = _example(rule)
    with pytest.raises(ValueError):
        CONTEXTO[rule](bars, 1, daily=daily, minutes=60)
