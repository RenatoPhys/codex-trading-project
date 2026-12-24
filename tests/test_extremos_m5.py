"""Extremos até a decisão em blocos completos do WDO."""

import pandas as pd
import pytest

from barras.contexto import CONTEXTO
from barras.lotes import Lotes
from barras.tempos import OHLC, agregar


def _bars():
    # Três sessões de referência com canal de 4.990 a 5.010.
    index = pd.DatetimeIndex([
        t for day in ["2025-12-26", "2025-12-29", "2025-12-30", "2026-01-02"]
        for t in pd.date_range(day + " 09:00", periods=13, freq="5min")
    ])
    bars = pd.DataFrame(5000.0, index=index, columns=list(OHLC))
    bars.iloc[:-13] = [5000, 5010, 4990, 5000]
    bars.loc["2026-01-02 09:25"] = [5000, 5011, 5000, 5011]
    bars.loc["2026-01-02 09:30"] = [5000, 5000, 4989, 5000]
    bars.loc["2026-01-02 10:00"] = [5000, 5025.5, 5000, 5025]
    return bars


def _events(bars, rule, minutes=30, **options):
    blocks = agregar(bars, minutes, **options)
    daily = bars.groupby(bars.index.normalize()).agg(OHLC)
    signals = CONTEXTO[rule](blocks, 3, daily=daily, minutes=minutes)
    return signals.reindex(bars.index, fill_value=0)


def test_gap_cannot_create_channel_trade_by_hiding_an_observed_high():
    bars = _bars()
    assert not _events(bars, "varre_canal").any()
    broken = bars.drop(pd.Timestamp("2026-01-02 09:05"))
    engine = Lotes(broken, "WDO")
    legacy = engine.run(_events(broken, "varre_canal"), 12.5, 25, 1)
    assert legacy.trades.entrada.tolist() == [pd.Timestamp("2026-01-02 10:00")]
    assert legacy.trades.liquido.tolist() == [239]
    blocks = agregar(broken, 30, auditar_extremos=True)
    last = blocks.iloc[-1]
    assert (last.high_m5, last.low_m5) == (5011, 4989)
    assert not last.completo_m5
    corrected = _events(broken, "varre_canal", auditar_extremos=True)
    assert engine.run(corrected, 12.5, 25, 1).trades.empty


@pytest.mark.parametrize("rule", ["varre_canal", "exaustao_dia"])
@pytest.mark.parametrize("missing", ["09:00", "09:05"])
def test_missing_history_invalidates_the_event_even_if_visible_extremes_agree(rule, missing):
    bars = _bars()
    bars.loc["2026-01-02 09:25"] = 5000
    bars.loc["2026-01-02 09:30"] = [4991, 5009, 4989, 4991]
    bars.loc["2026-01-02 09:55"] = [5000, 5000, 4993, 4993]
    expected = _events(bars, rule)
    assert expected.loc["2026-01-02 09:55"] == 1
    complete = _events(bars, rule, auditar_extremos=True)
    pd.testing.assert_series_equal(complete, expected)
    broken = bars.drop(pd.Timestamp("2026-01-02 " + missing))
    assert _events(broken, rule).any()
    assert not _events(broken, rule, auditar_extremos=True).any()


@pytest.mark.parametrize("minutes", [5, 10, 15, 30, 60])
def test_integrity_is_known_at_the_decision_and_resets_next_session(minutes):
    bars = _bars().drop(pd.Timestamp("2025-12-30 09:05"))
    full = agregar(bars, minutes, auditar_extremos=True)
    assert not full.loc["2025-12-30 09:10":"2025-12-30 10:00", "completo_m5"].any()
    assert full.loc["2026-01-02", "completo_m5"].all()
    for end in [27, 37, 40, 50]:
        prefix = agregar(bars.iloc[:end], minutes, auditar_extremos=True)
        pd.testing.assert_frame_equal(prefix, full.loc[:bars.index[end - 1]])
    assert list(bars.columns) == list(OHLC)


def test_context_cannot_create_a_block_before_the_first_decision():
    bars = _bars().iloc[:5]
    assert agregar(bars, 30, auditar_extremos=True).empty
