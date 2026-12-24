import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from barras.fabrica import main, validate
from planos.triagem import screen


@pytest.fixture
def plan():
    example = Path(__file__).resolve().parents[1] / "planos/win_m5.json"
    plan = json.loads(example.read_text(encoding="utf-8"))
    plan.update(
        inicio="2021-01-01",
        fim="2023-12-31",
        min_operacoes=1,
        limites=[1, None],
        extras=[2.35],
        stops=[200],
        alvos=[1100],
        horas=[10],
    )
    plan["estrategias"] = {
        "pattern_rsi": {"window": [9], "lower": [40], "upper": [65]},
        "rompimento": {"window": [5, 10]},
        "reversao": {"window": [10], "z": [1.5]},
    }
    return plan


def _bars():
    sessions = []
    for year in (2021, 2022, 2023):
        index = pd.date_range(f"{year}-01-04 09:00", periods=36, freq="5min")
        close = 100_000 + np.arange(len(index)) * 25
        sessions.append(
            pd.DataFrame(dict(open=close, high=close + 5, low=close - 5, close=close), index=index)
        )
    return pd.concat(sessions)


def test_factory_publishes_one_reconciled_run_per_plan(tmp_path, plan, monkeypatch, capsys):
    source = tmp_path / "plano.json"
    source.write_text(json.dumps(plan))
    output = tmp_path / "rodada"
    calls = []

    def read(*args):
        calls.append(args)
        return _bars()

    monkeypatch.setattr("barras.fabrica.load_bars", read)
    args = [str(source), "--salvar", str(output)]
    main(args + ["--listar"])
    assert "8 simulações" in capsys.readouterr().out
    assert not calls and not output.exists()

    main(args)
    assert len(calls) == 1
    assert not (tmp_path / "rodada.part").exists()
    assert json.loads((output / "plano.json").read_text()) == plan
    assert json.loads((output / "origem.json").read_text())["pregoes"] == 3
    train = pd.read_csv(output / "treino.csv")
    assert len(train) == 8 * 2
    assert (pd.to_datetime(train.fim).dt.year < train.ano_teste).all()
    summary = pd.read_csv(output / "resumo.csv")
    daily = pd.read_csv(output / "diario.csv")
    ledger = pd.read_csv(output / "operacoes.csv", parse_dates=["entrada"])
    assert len(summary) == 3 * 2 * 2
    comparison = screen(output, 4.35)
    assert len(comparison) == 6
    assert set(comparison.loc[comparison.triagem == "passou", "estrategia"]) == {
        "pattern_rsi", "rompimento"
    }
    assert (comparison.loc[comparison.estrategia == "reversao", "triagem"] == "sem seleção").all()
    with pytest.raises(ValueError):
        screen(output, 6)
    assert not ledger.empty and ledger.entrada.dt.year.min() == 2022
    assert not (ledger.estrategia == "reversao").any()  # treino sem lucro
    assert set(ledger.entrada.dt.hour) == {10, 11}  # inclui 10:55 executado às 11:00
    for row in summary.itertuples():
        trades = ledger[(ledger.estrategia == row.estrategia) & (ledger.limite == row.limite)]
        days = daily[
            (daily.estrategia == row.estrategia)
            & (daily.limite == row.limite)
            & (daily.extra == row.extra)
        ]
        assert row.operacoes == len(trades) == days.operacoes.sum()
        assert row.liquido == pytest.approx(trades.liquido.sum() - row.extra * len(trades))
        assert row.liquido == pytest.approx(days.liquido.sum())
        assert row.custo_total == pytest.approx(2 + row.extra)
        if row.estrategia == "rompimento":
            assert row.pico_contratos == (1 if row.limite == "1" else 12)
            assert row.descartados == (22 if row.limite == "1" else 0)

    with pytest.raises(SystemExit):
        main(args)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"primeiro_teste": 2021},
        {"limites": [0]},
        {"limites": [True]},
        {"extras": [0]},
        {"horas": [18]},
        {"stops": [303]},
        {"alvos": []},
        {"min_operacoes": 0},
        {"extras": [0.001]},
        {"estrategias": {"desconhecida": {}}},
        {"estrategias": {"rompimento": {"window": [1]}}},
        {"estrategias": {"reversao": {"window": [8], "z": [1, 1]}}},
        {"typo": True},
    ],
)
def test_rejects_invalid_plan(plan, change):
    with pytest.raises(ValueError):
        validate({**plan, **change})


@pytest.mark.parametrize("filename,count", [("win_m5.json", 588), ("win_m5_curto.json", 882)])
def test_published_plans(filename, count):
    path = Path(__file__).resolve().parents[1] / "planos" / filename
    _, _, sizes = validate(json.loads(path.read_text(encoding="utf-8-sig")))
    assert len(sizes) == 15
    assert sum(sizes.values()) == count
