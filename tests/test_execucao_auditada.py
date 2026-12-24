"""Regressões sintéticas da auditoria da execução na abertura M5."""

import pandas as pd
import pytest

from barras import lotes
from barras.estrategias import reversao


def _bars(n, price=100_000, start="2025-12-30 10:00"):
    return pd.DataFrame(
        float(price),
        index=pd.date_range(start, periods=n, freq="5min"),
        columns=["open", "high", "low", "close"],
    )


@pytest.mark.parametrize(
    "path,reasons,net",
    [
        (None, ["stop", "stop"], -172),
        ("estresse", ["stop", "stop"], -172),
        ("maxima", ["alvo", "stop"], -37),
        ("minima", ["stop", "alvo"], -37),
    ],
)
def test_opposite_lots_use_one_price_path(path, reasons, net):
    bars = _bars(12, 5000)
    bars.iloc[9] = 4999
    bars.iloc[10] = [5000, 5001, 5000, 5001]
    bars.iloc[11] = [5000, 5007.5, 4992.5, 5000]
    events = reversao(bars, window=10, z=1.5)
    assert events.iloc[-3:].tolist() == [1, -1, 0]
    engine = lotes.Lotes(bars, "WDO") if path is None else lotes.Lotes(bars, "WDO", trajectory=path)
    result = engine.run(events, 7.5, 6, limit=5)
    assert result.trades.preco_entrada.tolist() == [5000, 5000]
    assert result.trades.motivo.tolist() == reasons
    assert result.trades.ambigua.all()
    assert result.trades.liquido.sum() == result.curve.acumulado.iat[-1] == net
    assert result.curve.pico_barra.iat[-1] == 2


@pytest.mark.parametrize("path", ["expiracao", "maxima", "minima", "estresse"])
def test_expire_missing_open_instead_of_waiting_or_charging(path):
    bars = _bars(9, start="2025-12-30 17:45").iloc[[0, 7, 8]]
    events = pd.Series([1, -1, 0], index=bars.index)
    legacy = lotes.Lotes(bars).run(events, 20, 50, limit=1)
    assert legacy.trades.entrada.tolist() == [bars.index[1]]
    result = lotes.Lotes(bars, trajectory=path).run(events, 20, 50, limit=1)
    assert result.trades.entrada.tolist() == [bars.index[2]]
    assert result.curve.expirados.tolist() == [True, False, False]
    assert not result.curve.descartados.any()
    assert result.curve.acumulado.tolist() == [0, 0, -2]


def test_expiration_only_keeps_legacy_stop_priority_after_target_gap():
    bars = _bars(4)
    bars.iloc[2] = [100_060, 100_060, 99_940, 100_000]
    events = pd.Series([1, 0, 0, 0], index=bars.index)
    legacy = lotes.Lotes(bars).run(events, 20, 50)
    result = lotes.Lotes(bars, trajectory="expiracao").run(events, 20, 50)
    pd.testing.assert_frame_equal(result.trades, legacy.trades)
    assert result.trades.motivo.tolist() == ["stop"]


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("favorable", [False, True])
@pytest.mark.parametrize("path", ["minima", "maxima", "estresse"])
def test_gap_precedes_both_intrabar_extremes_without_recycling_slot(side, favorable, path):
    bars = _bars(4)
    bars.iloc[2] = [100_000 + side * (60 if favorable else -35), 100_060, 99_940, 100_000]
    events = pd.Series([side, -side, 0, 0], index=bars.index)
    result = lotes.Lotes(bars, trajectory=path).run(events, 20, 50, limit=1)
    assert result.curve.descartados.tolist() == [False, False, True, False]
    assert result.trades.motivo.tolist() == ["alvo" if favorable else "stop"]
    assert result.trades.preco_saida.tolist() == [100_000 + side * (50 if favorable else -35)]
    assert not result.trades.ambigua.any()


def test_open_at_target_still_needs_one_more_tick():
    bars = _bars(4, 5000)
    bars.iloc[2] = [5006, 5006, 4992.5, 5000]
    events = pd.Series([1, 0, 0, 0], index=bars.index)
    result = lotes.Lotes(bars, "WDO", trajectory="maxima").run(events, 7.5, 6)
    assert result.trades.motivo.tolist() == ["stop"]


def test_programmed_close_uses_its_bar_and_blocks_later_signals():
    bars = _bars(5)
    bars.iloc[2] = 100_010
    bars.iloc[3:] = 99_000
    events = pd.Series([1, 0, -1, -1, 0], index=bars.index)
    result = lotes.Lotes(bars, trajectory="minima", liquidation=[bars.index[2]]).run(events, 20, 50)
    assert result.trades.saida.tolist() == [bars.index[2]]
    assert result.trades.motivo.tolist() == ["fim_dia"]
    assert result.curve.acumulado.tolist() == [0, -2, 0, 0, 0]


@pytest.mark.parametrize("truncated", [True, False])
def test_missing_bar_with_open_lot_preserves_marked_prefix_across_years(truncated):
    today = _bars(5)
    today.iloc[2] = 100_005
    tomorrow = _bars(5, 120_000, start="2026-01-02 10:00")
    bars = pd.concat([today, tomorrow])
    events = pd.Series([1, 1, 0, 0, 0, -1, 0, 0, 0, 0], index=bars.index)
    options = dict(trajectory="maxima", liquidation=[today.index[-1], tomorrow.index[-1]])
    full = lotes.Lotes(bars, **options).run(events, 20, 50)
    cut = bars.iloc[:3] if truncated else bars.drop(today.index[3])
    with pytest.raises(lotes.ExecucaoIndeterminada) as caught:
        lotes.Lotes(cut, **options).run(events.loc[cut.index], 20, 50)
    error = caught.value
    assert error.expected == today.index[3]
    pd.testing.assert_frame_equal(error.partial.curve, full.curve.iloc[:3])
    assert error.partial.curve.acumulado.iat[-1] == -3
    assert error.partial.trades.empty
    assert error.positions.entrada.tolist() == [today.index[1], today.index[2]]
    assert error.positions.lado.tolist() == [1, 1]


def test_missing_liquidation_does_not_fabricate_trade_or_erase_closed_one():
    bars = _bars(4)
    bars.iloc[1] = [100_000, 100_055, 100_000, 100_000]
    events = pd.Series([1, 0, 1, 0], index=bars.index)
    with pytest.raises(lotes.ExecucaoIndeterminada) as caught:
        lotes.Lotes(bars.iloc[:-1], trajectory="minima", liquidation=[bars.index[-1]]).run(
            pd.Series([1, 1, 0], index=bars.index[:-1]), 20, 50
        )
    error = caught.value
    assert error.expected == bars.index[-1]
    assert error.partial.trades.liquido.tolist() == [8]
    assert error.partial.curve.acumulado.tolist() == [0, 8, 6]
    assert error.positions.entrada.tolist() == [bars.index[2]]
    # A mesma lacuna sem posição aberta só expira o sinal pendente.
    result = lotes.Lotes(bars.iloc[:-1], trajectory="minima", liquidation=[bars.index[-1]]).run(
        events.iloc[:-1], 20, 50
    )
    assert result.curve.expirados.tolist() == [False, False, True]
    assert result.trades.liquido.tolist() == [8]


@pytest.mark.parametrize("schedule", [[], ["2025-12-30 10:12"], ["2025-12-30 10:00"] * 2])
def test_reject_missing_misaligned_or_duplicate_schedule(schedule):
    with pytest.raises(ValueError, match="zeragem"):
        lotes.Lotes(_bars(4), trajectory="maxima", liquidation=schedule)


def test_reject_unknown_path_or_mixing_audit_with_close():
    bars = _bars(4)
    with pytest.raises(ValueError, match="trajetória"):
        lotes.Lotes(bars, trajectory="erro")
    with pytest.raises(ValueError, match="abertura"):
        lotes.Lotes(bars, trajectory="maxima").run(
            pd.Series([1, 0, 0, 0], index=bars.index), 20, 50, execution="fechamento"
        )
