import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from barras.fabrica import simulations, validate
from barras.lotes import Lotes
from barras.tempos import FLUXO, HORARIO, OHLC, RELATIVO, agregar


def plan():
    path = Path(__file__).resolve().parents[1] / "planos/wdo_tempos.json"
    return json.loads(path.read_text())


def sample(n=8, size=24, seed=42):
    rng = np.random.default_rng(seed)
    idx = pd.DatetimeIndex([t for d in pd.date_range("2021-02-08 09:00", periods=n)
                            for t in pd.date_range(d, periods=size, freq="5min")])
    opening = rng.integers(95, 105, len(idx))
    last = opening + rng.integers(-3, 4, len(idx))
    return pd.DataFrame({"open": opening, "high": np.maximum(opening, last)+1,
                         "low": np.minimum(opening, last)-1, "close": last}, index=idx)


@pytest.mark.parametrize("minutes", [10, 15, 30, 60, 120])
def test_full_blocks_anchored_at_nine(minutes):
    b = sample(2, 49)
    size = minutes // 5
    t = agregar(b.drop(b.index[1]), minutes)
    assert len(t) == 2 * (49 // size) - 1
    assert t.index[0] == b.index[2 * size - 1]
    block = b.iloc[size:2*size]
    assert t.iloc[0].tolist() == [block.open.iat[0], block.high.max(), block.low.min(),
                                 block.close.iat[-1]]
    for i in [1, size, 2 * size - 1, 49, 50, 51, len(b)-1]:
        short = agregar(b.iloc[:i], minutes)
        pd.testing.assert_frame_equal(short, agregar(b, minutes).loc[:b.index[i-1]])
    assert sum(validate(dict(plan(), minutos=minutes))[2].values()) == 324


@pytest.mark.parametrize("minutes", [0, -5, 2, 13, 485, True, 10.0])
def test_only_native_multiples(minutes):
    with pytest.raises(ValueError):
        validate(dict(plan(), minutos=minutes))


def test_reject_incompatible_clock():
    with pytest.raises(ValueError, match="M5"):
        validate(dict(plan(), estrategias={"faixa_abertura": {"window": [6]}}))


@pytest.mark.parametrize("name", [*FLUXO, *HORARIO, *RELATIVO])
def test_same_time_features_do_not_know_rest_of_day(name):
    wdo, win = sample(14, 33), sample(14, 33, seed=17)

    def events(b, other):
        blocks = agregar(b, 15)
        if name in RELATIVO:
            return RELATIVO[name](blocks, agregar(other, 15), 3)
        if name in HORARIO:
            return HORARIO[name](blocks, 3)
        return FLUXO[name](blocks, 3, minutes=15, daily=b.groupby(b.index.normalize()).agg(OHLC))

    full = events(wdo, win)
    assert full.isin([-1, 0, 1]).all()
    assert full.abs().groupby(full.index.normalize()).sum().max() <= 1
    assert not full.iloc[:33].any()
    for end in [106, 158, 243, 317, 408]:
        smaller = events(wdo.iloc[:end], win.iloc[:end])
        pd.testing.assert_series_equal(smaller, full.reindex(smaller.index))


def test_trade_on_next_m5_after_complete_signal_and_stop_inside_block():
    b = sample(1, 16)
    b.loc[:, :] = 100
    b.iloc[8, :] = [100, 102, 100, 102]
    b.iloc[9, :] = [103, 104, 84, 95]
    engine = Lotes(b, "WDO")
    p = dict(plan(), minutos=15, estrategias={"rompimento": {"window": [2]}})
    _, result = next(simulations(engine, p, "rompimento", 1))
    first = result.trades.iloc[0]
    assert first.entrada == first.saida == pd.Timestamp("2021-02-08 09:45")
    assert first.preco_entrada == 103 and first.liquido == -136 and first.motivo == "stop"


def test_same_hour_return_uses_only_previous_sessions():
    raw = sample(4, 6)
    raw.loc[:, :] = 100
    raw.iloc[[5, 11, 17], :] = 110
    raw.iloc[23, :] = 80
    b = agregar(raw, 15)
    daily = raw.groupby(raw.index.normalize()).agg(OHLC)
    assert FLUXO["segue_fluxo"](b, 3, daily=daily).tolist() == [0]*6 + [1, 0]
    assert FLUXO["contra_fluxo"](b, 3, daily=daily).tolist() == [0]*6 + [-1, 0]
