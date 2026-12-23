from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from barras.dados import load_bars
from barras.motor import backtest


EXAMPLE = Path(__file__).resolve().parents[1] / "exemplo.csv"


def flat(day):
    return pd.Series(0, index=day.index)


def simulate(bars, strategy=flat, **kwargs):
    params = dict(asset="WIN", fee=0.5, slippage=1, flatten="09:30")
    return backtest(bars, strategy, **{**params, **kwargs})


def test_local_hive_layout_with_duplicated_source_index(tmp_path):
    rows = load_bars(EXAMPLE).reset_index()
    source = tmp_path / "WIN@N_t5.parquet"
    for i in [1, 2]:
        partition = source / f"anomesdia=2026090{i}"
        partition.mkdir(parents=True)
        part = rows.copy()
        part["time"] += pd.Timedelta(days=i - 1)
        part.index = [0] * len(part)
        part.to_parquet(partition / "part.parquet")
    day = date(2026, 9, 2)
    result = load_bars(source, day, day)
    assert len(result) == len(rows)
    assert result.index[0] == pd.Timestamp("2026-09-02 09:00")
    assert result.index[-1] == pd.Timestamp("2026-09-02 09:30")


def test_utc_to_local_before_date_filter(tmp_path):
    path = tmp_path / "utc.csv"
    path.write_text("time,open,high,low,close\n2026-09-02T01:00:00Z,5,5,5,5\n")
    day = date(2026, 9, 1)
    assert load_bars(path, day, day).index[0] == pd.Timestamp("2026-09-01 22:00")


@pytest.mark.parametrize("row", [0, 3, -1])
def test_incomplete_session_never_uses_last_available_close(row):
    bars = load_bars(EXAMPLE)
    broken = bars.drop(bars.index[row])
    days = pd.concat([broken, bars.shift(freq="1D")])
    with pytest.raises(ValueError, match="incompleta"):
        simulate(days)
    result = simulate(days, skip_incomplete=True)
    assert result.skipped == {"2026-09-01": 1}
    assert result.summary()["primeiro_dia"] == "2026-09-02"
    assert result.trades.empty
    assert result.summary()["liquido"] == result.summary()["drawdown_maximo"] == 0
    with pytest.raises(ValueError, match="incompleta"):
        simulate(broken, skip_incomplete=True)


def test_reject_duplicate_out_of_grid_and_empty():
    bars = load_bars(EXAMPLE)
    with pytest.raises(ValueError, match="duplicado"):
        simulate(pd.concat([bars, bars.iloc[-1:]]))
    with pytest.raises(ValueError, match="grade"):
        simulate(bars.shift(freq="1min"), skip_incomplete=True)
    with pytest.raises(ValueError, match="Sem barras"):
        simulate(bars.iloc[:0])


@pytest.mark.parametrize(
    "column,value",
    [
        ("high", 99995),
        ("low", 100005),
        ("close", np.nan),
        ("high", np.inf),
        ("low", 0),
        ("open", 100001),
    ],
)
def test_bad_price_is_never_silently_skipped(column, value):
    bars = load_bars(EXAMPLE).astype(float)
    bars.loc[bars.index[0], column] = value
    with pytest.raises(ValueError, match="OHLC|passo"):
        simulate(bars, skip_incomplete=True)


@pytest.mark.parametrize(
    "params",
    [
        {"contracts": 0},
        {"contracts": 1.5},
        {"slippage": -1},
        {"slippage": 0.5},
        {"fee": -1},
        {"fee": float("nan")},
        {"fee": 0.005},
        {"minutes": 0},
        {"flatten": "09:19"},
    ],
)
def test_invalid_parameters(params):
    with pytest.raises(ValueError):
        simulate(load_bars(EXAMPLE), **params)


def test_reject_misaligned_and_invalid_targets():
    bars = load_bars(EXAMPLE)
    with pytest.raises(ValueError, match="índice"):
        simulate(bars, lambda day: pd.Series(1, index=day.index[::-1]))
    with pytest.raises(ValueError, match="alvo"):
        simulate(bars, lambda day: pd.Series(0.5, index=day.index))
