import csv
import json
from pathlib import Path

import pandas as pd
import pytest

from barras.avaliacao import walk_forward
from barras.motor import Result
from barras.pattern_rsi import pattern_rsi, reports
from painel.fabrica import _rodada
from planos.triagem import screen


def test_study_supports_https_and_relative_links(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "painel"))
    import gerar

    monkeypatch.setattr(gerar, "ROOT", tmp_path)
    (tmp_path / "tabela.csv").write_text("liquido", encoding="utf-8")
    page = tmp_path / "estudo.md"
    page.write_text("# Estudo\n[B3](https://www.b3.com.br/a?x=1&y=2) "
                    "[Tabela](tabela.csv) [Outro](javascript:alert)", encoding="utf-8")
    html = gerar.ficha(page, "H28")
    assert 'href="https://www.b3.com.br/a?x=1&amp;y=2"' in html
    assert 'href="tabela.csv"' in html
    assert "javascript:" not in html


def test_annual_dd_includes_first_m5_cost_even_after_year_boundary():
    times = pd.date_range("2025-12-30 10:00", periods=3, freq="5min").append(
        pd.date_range("2026-01-02 10:00", periods=3, freq="5min")
    )
    bars = pd.DataFrame(100_000, index=times, columns=["open", "high", "low", "close"])
    result = pattern_rsi(bars)
    assert result.curve.acumulado.tolist() == [-2, -4, -4, -6, -8, -8]
    _, annual = reports(result)
    assert annual.dd_5min.tolist() == [4, 4]
    assert result.curve.drawdown.max() == 8


def _run(root, *, last_year_traded=True, minimum=1):
    # Treino com queda inicial e lucro. No teste, quatro anos de R$ 100 e um de R$ 1.700.
    index = pd.DatetimeIndex([
        t for y in range(2021, 2027)
        for t in pd.date_range(f"{y}-01-05 09:00", periods=100, freq="5min")
    ])
    pnl = [-1] + [1] * 99 + [1] * 400
    if last_year_traded:
        pnl += [1] * 14 + [19] * 85 + [71]
    trades = pd.DataFrame(dict(entrada=index[:len(pnl)], liquido=pnl))
    balance = trades.liquido.cumsum().reindex(range(len(index))).ffill()
    curve = pd.DataFrame(dict(acumulado=balance.to_numpy(), abertas=1), index=index)
    result = Result(trades, curve, {})
    plan = dict(primeiro_teste=2022, fim="2026-12-21", extras=[2, 4, 6])
    tables = walk_forward([({"window": 9}, result)], list(range(2022, 2027)), minimum, plan["extras"])
    folder = root / "resultados" / "fabrica" / "h14_teste"
    folder.mkdir(parents=True)
    (folder / "plano.json").write_text(json.dumps(plan))
    (folder / "origem.json").write_text(json.dumps(dict(serie="WIN M5", custo_base=2)))
    for name, table in tables.items():
        if "extra" in table:
            table["custo_total"] = 2 + table.extra
        table.assign(estrategia="pattern_rsi", limite="1").to_csv(folder / f"{name}.csv", index=False)
    return folder


def test_exploratory_pass_shows_stress_fragility(tmp_path):
    row = screen(_run(tmp_path), 6).iloc[0]
    assert row.triagem == "passou"
    assert row.liquido_estresse == 100
    assert row.drawdown_estresse == 1242
    assert row.custo_equilibrio == pytest.approx(6.2)
    assert row.folga_estresse == pytest.approx(0.2)
    assert row.sem_melhor_ano_estresse == -1200
    assert row.custo_maximo == 8
    assert row.liquido_custo_maximo == -900


def test_no_trades_no_break_even(tmp_path):
    row = screen(_run(tmp_path, minimum=1000), 6).iloc[0]
    assert row.triagem == "sem seleção"
    assert pd.isna(row.custo_equilibrio) and pd.isna(row.folga_estresse)


def test_panel_distinguishes_selection_from_actual_trading(tmp_path):
    folder = _run(tmp_path, last_year_traded=False)
    table = screen(folder, 6)
    rows = list(csv.DictReader(table.to_csv(index=False).splitlines()))
    data = _rodada(tmp_path, folder.name, rows, [])
    for metrics in data["cenarios"][0]["custos"].values():
        assert metrics["ativos"] == 5
        assert metrics["operados"] == 4
    assert table.anos_operados.item() == 4


def test_missing_stress_year_invalidates_diagnostic(tmp_path):
    folder = _run(tmp_path)
    annual = pd.read_csv(folder / "anual.csv")
    annual.drop(annual.index[annual.custo_total == 6][0]).to_csv(folder / "anual.csv", index=False)
    with pytest.raises(ValueError):
        screen(folder, 6)
