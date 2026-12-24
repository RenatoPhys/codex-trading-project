from datetime import date

import numpy as np
import pandas as pd
import pytest

from barras.pattern_rsi import Params, PatternRSI, reports
from barras.discovery import configurations
from barras.__main__ import main


@pytest.fixture
def bars():
    days = []
    for day, step in enumerate((25, -50, 15)):
        first = pd.Timestamp("2025-02-03 09:00") + pd.Timedelta(days=day)
        index = pd.date_range(first, periods=109, freq="5min")
        close = 100_000 + step * np.arange(len(index))
        prices = {"open": close, "high": close + 5, "low": close - 5, "close": close}
        days.append(pd.DataFrame(prices, index=index))
    data = pd.concat(days)
    data.loc["2025-02-03 10:10", ["high", "low"]] = [102_000, 99_000]
    return data


def full_summary(result):
    daily, _ = reports(result)
    return dict(
        result.summary(),
        drawdown_maximo_diario=daily.drawdown.max(),
        max_abertas=daily.max_abertas.max(),
        ambiguas=result.trades.ambigua.sum(),
        capital_final=daily.capital.iat[-1],
    )


def test_reused_engine_matches_fresh_runs_when_parameters_change(bars):
    engine = PatternRSI(bars)
    original = engine.metrics()
    assert original["ambiguas"] == 2
    assert original["max_abertas"] > 1
    for params in (
        Params(target=100, stop=50),
        Params(window=14, lower=30, upper=70, hours=(11, 16)),
        Params(window=14, hours=(10,)),
        Params(),
    ):
        assert engine.metrics(params) == full_summary(PatternRSI(bars).run(params))
    assert engine.metrics() == original


def test_start_warms_up_without_counting_previous_trades(bars):
    start = date(2025, 2, 4)
    engine = PatternRSI(bars, start=start)
    full = PatternRSI(bars).run().trades
    expected = full.loc[full.entrada >= pd.Timestamp(start)]
    metrics = engine.metrics()
    assert metrics == full_summary(engine.run())
    assert metrics["sessoes"] == 2
    assert metrics["operacoes"] == len(expected)
    assert metrics["liquido"] == expected.liquido.sum()
    assert metrics["ambiguas"] == 0


def test_fast_path_needs_no_dataframe_even_without_trades(bars, monkeypatch):
    engine = PatternRSI(bars)
    empty = PatternRSI(bars.between_time("09:00", "09:55"))
    expected = full_summary(empty.run())

    def reject_frame(*args, **kwargs):
        pytest.fail("O modo rápido não deve construir DataFrames.")

    monkeypatch.setattr(pd.DataFrame, "__init__", reject_frame)
    assert engine.metrics()["operacoes"] > 0
    assert empty.metrics() == expected
    assert expected["operacoes"] == expected["liquido"] == 0


def test_grid_reuses_one_read_and_exports_the_reference(bars, monkeypatch, tmp_path):
    calls = []

    def load(*args):
        calls.append(args)
        return bars

    monkeypatch.setattr("barras.__main__.load_bars", load)
    path = tmp_path / "grade.json"
    path.write_text('{"target": [1500, 100], "window": [9, 14]}')
    output = tmp_path / "resultados"
    main(["WIN", "--estrategia", "pattern_rsi", "--grade", str(path), "--salvar", str(output)])
    assert len(calls) == 1
    rows = pd.read_csv(output / "discovery.csv")
    assert rows.window.tolist() == [9, 9, 14, 14]
    assert rows.target.tolist() == [1500, 100, 1500, 100]
    for row in rows.itertuples():
        expected = full_summary(PatternRSI(bars).run(Params(window=row.window, target=row.target)))
        assert row.liquido == expected["liquido"]
        assert row.operacoes == expected["operacoes"]
        assert row.drawdown_maximo == expected["drawdown_maximo"]
    assert not (output / "curva.csv").exists()


def test_failed_grid_does_not_publish_a_partial_csv(bars, monkeypatch, tmp_path):
    monkeypatch.setattr("barras.__main__.load_bars", lambda *args: bars)
    path = tmp_path / "grade.json"
    path.write_text('{"stop": [400, 403]}')
    output = tmp_path / "resultados"
    with pytest.raises(SystemExit, match="2"):
        main(["WIN", "--estrategia", "pattern_rsi", "--grade", str(path), "--salvar", str(output)])
    assert not (output / "discovery.csv").exists()


@pytest.mark.parametrize(
    "grid",
    [
        {},
        {"unknown": [9]},
        {"window": [0]},
        {"hours": [10]},
        {"hours": [[]]},
        {"stop": [403]},
        {"target": [-5]},
        {"lower": [90]},
        {"upper": []},
    ],
)
def test_invalid_grid(grid):
    with pytest.raises(ValueError):
        list(configurations(grid))
