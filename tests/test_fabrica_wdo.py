import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from barras.fabrica import main, validate
from barras.intermercado import INTERMERCADO
from barras.sessao import movimento_abertura, primeira_saida


def bars(values, day="2021-08-04"):
    index = pd.date_range(day + " 09:00", periods=len(values), freq="5min")
    return pd.DataFrame(dict.fromkeys(("open", "high", "low", "close"), values), index=index)


def test_opening_movement_does_not_use_later_bars_or_fill_missing_ones():
    b = pd.concat([bars([102, 100]), bars([110, 112, 115, 98, 99], "2021-08-05")])
    for inverse in [True, False]:
        f = lambda x: movimento_abertura(x, 3, inverse=inverse, with_gap=True)
        expected = [0, 0, 0, 0, -1 if inverse else 1, 0, 0]
        assert f(b).tolist() == expected
        assert not f(b.drop(b.index[3])).any()
        for i in range(1, len(b)):
            assert f(b.iloc[:i]).tolist() == expected[:i]
    no_gap = bars([110, 112, 115, 98])
    assert not movimento_abertura(no_gap, 3, with_gap=True).any()
    assert movimento_abertura(no_gap, 3).tolist() == [0, 0, 1, 0]


@pytest.mark.parametrize("side", [1, -1])
def test_only_first_range_break_or_return_is_allowed(side):
    b = bars([100, 102, 101, 103, 105, 101, 98, 101])
    if side == -1:
        b = 200 - b
    assert primeira_saida(b, 3).tolist() == [0, 0, 0, side, 0, 0, 0, 0]
    assert primeira_saida(b, 3, failure=True).tolist() == [0, 0, 0, 0, 0, -side, 0, 0]


def plan(name="wdo_m5"):
    return json.loads((Path(__file__).resolve().parents[1] / "planos" / (name + ".json")).read_text())


@pytest.mark.parametrize("name,count", [
    ("wdo_m5", 588), ("wdo_m5_curto", 882), ("wdo_m5_abertura", 216)
])
def test_wdo_grids(name, count):
    p = plan(name)
    assert p["ativo"] == "WDO" and sum(validate(p)[2].values()) == count
    for changes in [{"ativo":"WIN"}, {"stops":[0.25]}, {"ativo":"TESTE"}]:
        with pytest.raises(ValueError):
            validate({**p, **changes})


def test_wdo_uses_correct_source_prices_cost_and_stress(tmp_path, monkeypatch):
    p = plan()
    p.update(inicio="2021-01-01", fim="2022-12-31", min_operacoes=1, horas=[9], limites=[1],
             stops=[7.5], alvos=[25], estrategias={"rompimento":{"window":[2]}})
    def read(path, start, end):
        assert path.name == "WDO@N_t5.parquet"
        data = pd.concat([bars(np.array([100,101,102,102,102,106])+0.5, str(y)+"-02-01")
                          for y in [2021,2022]])
        data.loc[data.index[5], "low"] = 100.5
        return data
    monkeypatch.setattr("barras.fabrica.load_bars", read)
    src = tmp_path / "plano.json"
    src.write_text(json.dumps(p))
    out = tmp_path / "out"
    with pytest.raises(SystemExit):
        main([str(src), "--arquivo", "WIN@N_t5.parquet", "--salvar", str(out)])
    main([str(src), "--salvar", str(out)])
    totals = pd.read_csv(out/"resumo.csv")
    assert totals.custo_total.tolist() == [11,16,21,26]
    assert totals.liquido.tolist() == [29,24,19,14]
    assert json.loads((out/"origem.json").read_text())["serie"] == "WDO M5"
    ledger = pd.read_csv(out/"operacoes.csv")
    assert ledger.preco_entrada.item() == 102.5
    assert ledger.bruto.item() == 40
    assert ledger.taxas.item() == 1 and ledger.slippage.item() == 10


def test_day_with_late_open_does_not_supply_a_signal_but_supplies_a_close():
    data = pd.concat([bars([100, 101]), bars([103, 104], "2021-08-05").shift(freq="4h"),
                      bars([110, 112, 115, 118], "2021-08-06")])
    assert movimento_abertura(data, 3, with_gap=True).tolist() == [0]*6 + [1, 0]


def test_cross_market_checks_availability_and_prefixes():
    win = bars([100, 105, 110, 90])
    up = bars([100, 101, 102, 90])
    down = bars([100, 99, 98, 110])
    sides = {"lider_win": (-1, -1), "confirma_par": (0, -1), "reverte_par": (0, 1),
             "diverge_par": (-1, 0), "segue_par": (1, 0),
             "controle_compra": (1, 1), "controle_venda": (-1, -1)}
    for name, signal in INTERMERCADO.items():
        for b, expected in zip((up, down), sides[name]):
            assert signal(b, win, 3).tolist() == [0, 0, expected, 0]
            assert signal(b.iloc[:3], win.iloc[:3], 3).iat[-1] == expected
            assert not signal(b.drop(b.index[0]), win, 3).any()
            if not name.startswith("controle"):
                assert not signal(b, win.drop(win.index[1]), 3).any()
                assert not signal(b, bars([100, 110, 101, 110]), 3).any()
    p = plan("wdo_m5_intermercado")
    assert sum(validate(p)[2].values()) == 252
    with pytest.raises(ValueError):
        validate({**p, "ativo": "WIN"})
