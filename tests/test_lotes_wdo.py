import pandas as pd
import pytest

from barras.lotes import COSTS, Lotes, validate_distance


def _bars():
    index = pd.date_range("2025-02-03 10:00", periods=4, freq="5min")
    return pd.DataFrame(5100.5, index=index, columns=["open", "high", "low", "close"])


@pytest.mark.parametrize("side", [1, -1])
def test_fractional_target_requires_one_extra_tick_and_cost_is_charged_at_entry(side):
    bars = _bars()
    bars.iloc[0] = 5100
    extreme = "high" if side == 1 else "low"
    bars.loc[bars.index[1], extreme] = 5100.5 + side * 1.5
    bars.loc[bars.index[1], "close"] = 5100.5 + side * 0.5
    bars.loc[bars.index[2], extreme] = 5100.5 + side * 2
    engine = Lotes(bars, asset="WDO")
    assert engine.asset == "WDO" and engine.cost == COSTS["WDO"] == 11
    pd.testing.assert_frame_equal(engine.bars, bars)
    result = engine.run(pd.Series([side, 0, 0, 0], index=bars.index), 0.5, 1.5)
    trade = result.trades.iloc[0]
    assert (trade.entrada, trade.saida) == (bars.index[1], bars.index[2])
    assert (trade.preco_entrada, trade.preco_saida) == (5100.5, 5100.5 + side * 1.5)
    assert (trade.motivo, trade.bruto, trade.taxas, trade.slippage, trade.liquido) == (
        "alvo", 15, 1, 10, 4
    )
    assert result.curve.fechamento.tolist() == bars.close.tolist()
    assert result.curve.acumulado.tolist() == [0, -6, 4, 4]
    assert result.curve.drawdown.tolist() == [0, 6, 0, 0]


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("gap", [False, True])
def test_stop_on_touch_or_worse_open_preserves_half_points(side, gap):
    bars = _bars()
    if gap:
        bars.iloc[2] = 5100.5 - side * 2
    else:
        bars.loc[bars.index[2], "low" if side == 1 else "high"] = 5100.5 - side * 1.5
    result = Lotes(bars, "WDO").run(pd.Series([side, 0, 0, 0], index=bars.index), 1.5, 5)
    trade = result.trades.iloc[0]
    assert trade.motivo == "stop" and trade.saida == bars.index[2]
    assert trade.preco_saida == 5100.5 - side * (2 if gap else 1.5)
    assert trade.bruto == (-20 if gap else -15)
    assert trade.liquido == result.curve.acumulado.iat[-1] == trade.bruto - 11


def test_close_with_limit_charges_only_accepted_trade_and_marks_in_reais():
    bars = _bars()
    bars.iloc[1] = 5100  # Toque exato sem saída no modo de fechamento.
    bars.iloc[2] = 5101
    bars.iloc[3] = 5101.5
    result = Lotes(bars, "WDO").run(
        pd.Series([1, -1, 0, 0], index=bars.index), 0.5, 2.5, limit=1, execution="fechamento"
    )
    assert result.curve.descartados.tolist() == [False, True, False, False]
    assert result.curve.acumulado.tolist() == [-11, -16, -6, -1]
    assert result.trades.motivo.tolist() == ["fim_dia"]
    assert result.trades.preco_saida.tolist() == [5101.5]
    assert result.summary()["liquido"] == -1


@pytest.mark.parametrize("value", [0, -1, 0.25, 1.01, True, "1", float("nan"), float("inf")])
def test_invalid_wdo_distance(value):
    with pytest.raises(ValueError):
        validate_distance(value, "WDO")


def test_off_tick_price_is_rejected_before_conversion():
    bars = _bars()
    bars.iloc[1] = 5100.25
    with pytest.raises(ValueError, match="passo"):
        Lotes(bars, "WDO")
