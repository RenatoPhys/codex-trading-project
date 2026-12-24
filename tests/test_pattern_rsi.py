import pandas as pd
import pytest

from barras.pattern_rsi import entry_signals, pattern_rsi, reports, wilder_rsi


def _session(*following_closes, side=1):
    # A sequência de alta ou queda gera a primeira entrada às 10h a 100.000.
    prices = [100_000 - side * i for i in range(60, -1, -5)] + list(following_closes)
    index = pd.date_range("2025-02-03 09:00", periods=len(prices), freq="5min")
    bars = pd.DataFrame({"open": prices[:1] + prices[:-1], "close": prices}, index=index)
    return bars.assign(high=bars.max(axis=1), low=bars.min(axis=1))


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize(
    "adverse,favorable,reason,points,ambiguous",
    [
        (400, 1500, "fim_dia", 0, False),
        (400, 1505, "alvo", 1500, False),
        (405, 1500, "stop", -400, False),
        (405, 1505, "stop", -400, True),
    ],
)
def test_exit_thresholds_and_stop_priority(side, adverse, favorable, reason, points, ambiguous):
    bars = _session(100_000, side=side)
    # A máxima e a mínima da barra de entrada ocorreram antes da posição existir.
    bars.loc[bars.index[-2], ["low", "high"]] = [98_000, 102_000]
    bars.loc[bars.index[-1], ["low", "high"]] = sorted(
        [100_000 - side * adverse, 100_000 + side * favorable]
    )
    result = pattern_rsi(bars)
    assert len(result.trades) == 1
    trade = result.trades.iloc[0]
    assert (trade.entrada, trade.saida) == (bars.index[-2], bars.index[-1])
    assert (trade.lado, trade.motivo, trade.ambigua) == (side, reason, ambiguous)
    assert trade.preco_saida == 100_000 + side * points
    assert trade.bruto == points * 0.20
    assert trade.taxas == 2
    assert trade.liquido == result.curve.acumulado.iat[-1] == trade.bruto - 2


def test_independent_positions_with_opposite_sides_and_no_overnight():
    bars = _session(100_100, 99_750, 99_695)
    tomorrow = bars.iloc[:2].shift(freq="1D") + 3_000
    result = pattern_rsi(pd.concat([bars, tomorrow]))
    trades = result.trades.sort_values("entrada")
    assert trades.preco_entrada.tolist() == [100_000, 100_100, 99_750]
    assert trades.lado.tolist() == [1, 1, -1]
    # Só o segundo lote comprado atravessa seu stop na última barra.
    assert trades.motivo.tolist() == ["fim_dia", "stop", "fim_dia"]
    assert trades.saida.eq(bars.index[-1]).all()
    assert trades.liquido.tolist() == [-63, -82, 9]
    curve = result.curve.tail(6)
    assert curve.abertas.tolist() == [1, 2, 3, 0, 0, 0]
    assert curve.posicao.tolist() == [1, 2, 1, 0, 0, 0]
    assert curve.acumulado.tolist() == [-2, 16, -126, -136, -136, -136]


@pytest.mark.parametrize(
    "changes,cutoff,side",
    [([-35] + [0] * 7 + [65], 65, 1), ([40] + [0] * 7 + [-60], 40, -1)],
)
def test_wilder_inclusive_threshold_after_overnight(changes, cutoff, side):
    # O último fechamento anterior entra no cálculo do RSI contínuo.
    index = pd.date_range("2025-02-03 17:10", periods=9, freq="5min")
    index = index.append(pd.date_range("2025-02-04 10:00", periods=2, freq="5min"))
    close = pd.Series([100_000, *changes, 0], index=index).cumsum()
    assert wilder_rsi(close).iat[-2] == pytest.approx(cutoff)
    signals = entry_signals(close)
    assert signals.iloc[-2:].tolist() == [side, -1 if side == -1 else 0]
    pd.testing.assert_series_equal(signals.iloc[:-1], entry_signals(close.iloc[:-1]))
    bars = pd.DataFrame({col: close for col in ("open", "high", "low", "close")})
    selected = pattern_rsi(bars, start=index[-1].date())
    assert selected.trades.lado.tolist() == [side]
    assert len(selected.curve) == 2


def test_signal_hours_and_cutoff():
    index = pd.date_range("2025-02-03 09:00", "2025-02-03 18:30", freq="5min")
    signals = entry_signals(pd.Series(range(len(index)), index=index))
    expected = index[
        ((index.hour >= 10) & (index.hour < 12))
        | ((index.hour >= 16) & (index <= pd.Timestamp("2025-02-03 17:45")))
    ]
    assert signals[signals == 1].index.equals(expected)
    assert len(expected) == 46


def test_year_boundary_and_daily_vs_intraday_drawdown():
    # O primeiro ano cai R$ 82. No segundo, a perda flutuante de R$ 82
    # se recupera no último candle, mas continua valendo para o DD intradiário.
    a = _session(99_595)
    b = _session(99_600, 100_100).shift(freq="365D") + 2_000
    # A entrada ocorre às 11:55. A partir de 12h não há novas entradas.
    b.index = b.index[:-3].append(pd.date_range("2026-02-03 11:55", periods=3, freq="5min"))
    result = pattern_rsi(pd.concat([a, b]))
    daily, annual = reports(result)
    assert annual.loc[2025, "liquido"] == -82
    assert annual.loc[2026, "liquido"] == 18
    assert annual.loc[2026, "dd_diario"] == 0
    assert annual.loc[2026, "dd_5min"] == 82
    assert daily.capital.iat[-1] == 5_000 - 82 + 18
    assert result.curve.drawdown.max() == 164


def test_no_entries_keeps_initial_capital():
    result = pattern_rsi(_session().iloc[:5])
    daily, annual = reports(result)
    assert result.trades.empty
    assert result.summary()["operacoes"] == 0
    assert daily.capital.iat[0] == 5_000
    assert annual.dd_diario.iat[0] == annual.dd_5min.iat[0] == 0
