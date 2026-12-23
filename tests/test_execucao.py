import pandas as pd
import pytest

from barras.motor import backtest


def _session(day, opens, closes):
    index = pd.date_range(f"{day} 09:00", periods=len(opens), freq="5min")
    bars = pd.DataFrame({"open": opens, "close": closes}, index=index)
    return bars.assign(high=bars.max(axis=1), low=bars.min(axis=1))


def test_next_open_reversal_and_mandatory_exit_with_costs():
    bars = _session("2025-02-03", [100, 125, 145, 180, 205], [105, 105, 120, 155, 200])

    def strategy(day):
        return (day.close < 110).astype(int) * 2 - 1

    result = backtest(
        bars, strategy, asset="WIN", fee=0.50, slippage=2, contracts=2, flatten="09:20"
    )
    trades = result.trades
    assert trades.entrada.tolist() == [bars.index[1], bars.index[3]]
    assert trades.saida.tolist() == [bars.index[3], bars.index[4]]
    assert trades.lado.tolist() == [1, -1]
    assert trades.contratos.tolist() == [2, 2]
    assert trades.abertura_entrada.tolist() == [125, 180]
    assert trades.abertura_saida.tolist() == [180, 205]

    # Dois contratos valem R$ 0,40 por ponto. Cada lado custa R$ 1 + R$ 4.
    assert trades.bruto.tolist() == pytest.approx([22, -10])
    assert trades.taxas.tolist() == pytest.approx([2, 2])
    assert trades.slippage.tolist() == pytest.approx([8, 8])
    assert trades.liquido.tolist() == pytest.approx([12, -20])

    curve = result.curve
    assert curve.index.equals(bars.index)
    assert curve.posicao.tolist() == [0, 2, 2, -2, 0]
    assert curve.acumulado.tolist() == pytest.approx([0, -5, 3, 7, -8])
    assert curve.drawdown.tolist() == pytest.approx([0, 5, 0, 0, 15])


def test_flat_signal_closes_short_before_session_end():
    bars = _session("2025-02-03", [5000, 5001, 4999, 5049], [5002, 5000, 4999, 5049])

    def strategy(day):
        return -(day.close > 5000).astype(int)

    result = backtest(bars, strategy, asset="WDO", fee=0, slippage=1, flatten="09:15")
    # Venda ganha 2 pontos de R$ 10 e paga meio ponto por lado.
    assert result.trades.liquido.tolist() == pytest.approx([10])
    assert result.curve.posicao.tolist() == [0, -1, 0, 0]
    assert result.curve.acumulado.tolist() == pytest.approx([0, -5, 10, 10])


def test_session_reset_and_bit_contract_change():
    bars = pd.concat(
        [
            _session("2025-06-13", [300000, 300000, 301000], [300000, 301000, 301000]),
            _session("2025-06-16", [310000, 310000, 311000], [310000, 311000, 311000]),
        ]
    )

    def first_bar_only(day):
        return pd.Series((day.index == day.index[0]).astype(int), index=day.index)

    result = backtest(bars, first_bar_only, asset="BIT", fee=1, slippage=1, flatten="09:10")
    # Mesmo movimento de 1.000 pontos e dois lados de 20 pontos em cada pregão.
    assert result.trades.bruto.tolist() == pytest.approx([100, 10])
    assert result.trades.slippage.tolist() == pytest.approx([4, 0.4])
    assert result.trades.liquido.tolist() == pytest.approx([94, 7.6])
    assert result.curve.posicao.tolist() == [0, 1, 0, 0, 1, 0]
    assert result.curve.acumulado.tolist() == pytest.approx([0, -3, 94, 94, 92.8, 101.6])
