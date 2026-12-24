import pandas as pd
import pytest

from barras.lotes import LotesWIN
from barras.pattern_rsi import Params, PatternRSI, entry_signals


def _flat(n):
    index = pd.date_range("2025-02-03 10:00", periods=n, freq="5min")
    return pd.DataFrame(100_000, index=index, columns=["open", "high", "low", "close"])


def test_close_reproduces_pattern_rsi_trades_and_marks():
    prices = [*range(99_940, 100_005, 5), 100_100, 99_750, 99_695]
    bars = _flat(len(prices)).shift(freq="-1h")
    bars.loc[:, :] = [[p] * 4 for p in prices]
    params = Params()
    expected = PatternRSI(bars).run(params)
    signals = entry_signals(bars.close, params)
    result = LotesWIN(bars).run(signals, params.stop, params.target, execution="fechamento")

    assert result.trades.lado.tolist() == [1, 1, -1]
    assert result.trades.liquido.tolist() == [-63, -82, 9]
    pd.testing.assert_frame_equal(result.trades, expected.trades)
    pd.testing.assert_frame_equal(result.curve[expected.curve.columns], expected.curve)
    assert not result.curve.descartados.any()


def test_gross_limit_counts_both_sides_and_charges_only_accepted_orders():
    bars = _flat(5)
    signals = pd.Series([1, -1, 1, 0, 0], index=bars.index)
    result = LotesWIN(bars).run(signals, 20, 50, limit=2)
    curve = result.curve
    assert curve.abertas.tolist() == [0, 1, 2, 2, 0]
    assert curve.posicao.tolist() == [0, 1, 0, 0, 0]
    assert curve.descartados.tolist() == [False, False, False, True, False]
    assert curve.acumulado.tolist() == [0, -2, -4, -4, -4]
    assert result.trades.lado.tolist() == [1, -1]
    assert result.trades.taxas.sum() == 4


def test_open_cannot_use_slot_released_later_in_same_candle():
    bars = _flat(5)
    bars.loc[bars.index[2], "low"] = 99_975
    signals = pd.Series([1, -1, -1, 0, 0], index=bars.index)
    engine = LotesWIN(bars)
    result = engine.run(signals, 20, 50, limit=1)
    assert result.trades.entrada.tolist() == [bars.index[1], bars.index[3]]
    assert result.trades.saida.tolist() == [bars.index[2], bars.index[4]]
    assert result.curve.descartados.tolist() == [False, False, True, False, False]
    assert result.curve.pico_barra.tolist() == [0, 1, 1, 1, 1]

    # No fechamento, a saída intrabar já liberou a vaga.
    result = engine.run(signals, 20, 50, limit=1, execution="fechamento")
    assert result.trades.entrada.tolist() == [bars.index[0], bars.index[2]]
    assert result.curve.descartados.tolist() == [False, True, False, False, False]


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize(
    "adverse,favorable,reason,points,ambiguous",
    [(20, 0, "stop", -20, False), (20, 55, "stop", -20, True), (15, 55, "alvo", 50, False)],
)
def test_next_open_can_exit_on_entry_bar(side, adverse, favorable, reason, points, ambiguous):
    bars = _flat(3)
    bars.iloc[0] = 99_900  # O fechamento do sinal difere da abertura de entrada.
    bars.loc[bars.index[1], ["low", "high"]] = sorted(
        [100_000 - side * adverse, 100_000 + side * favorable]
    )
    result = LotesWIN(bars).run(pd.Series([side, 0, 0], index=bars.index), 20, 50)
    trade = result.trades.iloc[0]
    assert trade.entrada == trade.saida == bars.index[1]
    assert (trade.preco_entrada, trade.preco_saida) == (100_000, 100_000 + side * points)
    assert (trade.motivo, trade.ambigua) == (reason, ambiguous)
    assert trade.liquido == result.curve.acumulado.iat[-1] == points // 5 - 2
    assert result.curve.pico_barra.tolist() == [0, 1, 0]
    assert result.curve.abertas.tolist() == [0, 0, 0]


@pytest.mark.parametrize("side", [1, -1])
def test_gap_through_stop_fills_at_adverse_open(side):
    bars = _flat(4)
    bars.iloc[2] = 100_000 - side * 35
    result = LotesWIN(bars).run(pd.Series([side, 0, 0, 0], index=bars.index), 20, 50)
    trade = result.trades.iloc[0]
    assert (trade.saida, trade.motivo) == (bars.index[2], "stop")
    assert trade.preco_saida == bars.open.iat[2]
    assert trade.liquido == -9


def test_no_positions_or_pending_signals_cross_the_session_boundary():
    today = _flat(3)
    bars = pd.concat([today, today.shift(freq="1D") + 3_000])
    signals = pd.Series([1, -1, 1, 0, 0, -1], index=bars.index)
    result = LotesWIN(bars).run(signals, 20, 50)
    assert result.trades.entrada.tolist() == [today.index[1], today.index[2]]
    assert result.trades.saida.tolist() == [today.index[-1]] * 2
    assert result.trades.motivo.tolist() == ["fim_dia", "fim_dia"]
    assert result.curve.pico_barra.tolist() == [0, 1, 2, 0, 0, 0]
    assert result.curve.acumulado.tolist() == [0, -2, -4, -4, -4, -4]
