import numpy as np
import pandas as pd

from barras.fabrica import evaluate
from barras.lotes import Lotes
from barras.reexecucao import replay, changes


def test_replay_repete_selecao_e_identifica_sinal_expirado():
    idx = pd.DatetimeIndex([t for year in [2022, 2023, 2024] for t in
                            pd.date_range(f"{year}-01-03 10:00", periods=6, freq="5min")])
    close = np.tile([100000,100000,100010,100015,100055,100055], 3)
    close += np.repeat([0,55,110], 6)  # sem rompimento de baixa na virada
    bars = pd.DataFrame({k: close for k in ["open","high","low","close"]}, index=idx)
    bars.loc[idx[10], "high"] = 100160
    bars = bars.drop(idx[9])
    plan = dict(inicio="2022-01-01", fim="2024-12-31", primeiro_teste=2023, horas=[10],
                min_operacoes=1, execucao="abertura", limites=[1], extras=[2.15,4,6],
                stops=[20], alvos=[20,35], estrategias={"rompimento":{"window":[2]}})
    saved = evaluate(Lotes(bars), plan, [2023,2024])
    for df in saved.values():
        df["limite"] = df.limite.astype(str)
    archive = tuple(saved[k] for k in ("anual", "operacoes", "treino", "resumo"))
    results = list(replay("teste", plan, {"WIN": bars}, archive))
    assert len(results) == 1
    ident, rows, daily = results[0]
    assert ident == "teste/rompimento/1"
    df = pd.DataFrame(rows)
    get = df.query("ano == 2023 and custo_total == 6 and selecao == 'congelada'").set_index("versao")
    assert get.loc["expiracao", "expirados"] == 1
    assert get.loc["expiracao", "eliminadas"] == 1
    assert get.loc["expiracao", "delta_liquido"] < 0
    for (version, selection), series in daily.items():
        total = df[(df.versao == version) & (df.selecao == selection) &
                   (df.ano == 'Total') & (df.custo_total == 6)]
        assert series.sum() == total.liquido.item()

    # O primeiro ano fica em caixa e é inserido depois do vencedor de 2024.
    plan["min_operacoes"] = 3
    saved = evaluate(Lotes(bars), plan, [2023,2024])
    for table in saved.values():
        table["limite"] = table.limite.astype(str)
    archive = tuple(saved[k] for k in ("anual", "operacoes", "treino", "resumo"))
    _, _, paths = next(replay("teste", plan, {"WIN": bars}, archive))
    expected = saved["diario"].query("extra == 4").liquido
    assert expected.iloc[0] == 0 and expected.iloc[1] != 0
    np.testing.assert_array_equal(paths["legado", "refeita"], expected)


def test_alteradas_considera_execucao_e_ignora_flag_de_ambiguidade():
    old = np.array([[1,2,1,50,0,1,10], [2,4,-1,5,1,0,20], [3,3,1,4,1,0,-5]])
    new = np.array([[1,2,1,50,0,0,10], [2,5,-1,5,1,0,20], [4,4,1,4,1,0,-5]])
    assert changes(old, new) == (1,1,1)
