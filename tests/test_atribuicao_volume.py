import numpy as np
import pandas as pd
import pytest

from barras.atribuicao_volume import atribuir, classificar, cobertura, executar, fluxo_m5


def exemplo():
    dias = pd.bdate_range("2023-01-03", periods=65)
    indice = pd.DatetimeIndex([t for dia in dias for t in
                              pd.date_range(dia + pd.Timedelta(hours=9), periods=48, freq="5min")])
    v = pd.Series(np.tile([10]*24 + [50]*24, len(dias)), index=indice, dtype=float)
    return dias, v


def test_soma_antes_da_mediana_e_sem_vazamento():
    dias, v = exemplo()
    # Um pico móvel por dia. A soma das medianas seria 240, a mediana das somas é 264.
    for i in range(60):
        v.iloc[48*i + i % 24] += 24
    v.iloc[48*60] += 24
    c = cobertura(v, dias)
    assert c.iloc[59*4].estado == "aquecimento"
    atual = c.iloc[60*4]
    assert atual.sinal == dias[60] + pd.Timedelta(hours=10, minutes=55)
    assert atual.mediana == 264 and atual.razao == 1 and atual.referencias == 60
    assert c.iloc[60*4+1].mediana == 1200
    eventos = classificar(pd.DataFrame({"sinal": [atual.sinal, c.iloc[61*4].sinal]}), c)
    assert eventos.decisao.tolist() == ["conservar", "remover"]
    v.loc[v.index > atual.sinal] *= 3
    pd.testing.assert_frame_equal(c.iloc[:60*4+1], cobertura(v, dias).iloc[:60*4+1])


def test_faltas_nao_deslocam_historico_e_bloco_exige_24():
    dias, v = exemplo()
    v = v.drop(v.index[48:48*22])
    v.loc[dias[62] + pd.Timedelta(hours=11)] = 0
    c = cobertura(v, dias)
    assert c.iloc[60*4].referencias == 39
    assert c.iloc[61*4].estado == "historico_insuficiente"
    assert c.iloc[62*4].estado == "ok"
    assert c.iloc[62*4+1].estado == "bloco_incompleto"
    assert c.iloc[62*4+1].barras_validas == 23
    pd.testing.assert_series_equal(c.razao, cobertura(3*v, dias).razao)
    with pytest.raises(ValueError, match="duplicatas"):
        cobertura(pd.concat([v, v.iloc[-1:]]), dias)


def test_preserva_marcacao_e_atribuicao_com_indisponibilidade():
    dias = pd.bdate_range("2022-01-03", periods=4)
    indice = pd.DatetimeIndex([t for dia in dias[:3] for t in
                              pd.date_range(dia + pd.Timedelta(hours=11), periods=3, freq="5min")])
    precos = pd.DataFrame({"close": [4997., 5003., 5002.] * 3}, index=indice)
    livro = pd.DataFrame(dict(entrada=indice[[0, 2, 3]], saida=indice[[1, 2, 4]],
                              lado=[1, -1, 1], preco_entrada=[5000., 5003., 5000.],
                              preco_saida=[5003., 5002., 5003.], bruto=[30, 10, 30],
                              decisao=["conservar", "remover", "indisponivel"]))
    assert fluxo_m5(precos, livro, 2100).iloc[:3].tolist() == [-5100, 6000, -1100]
    diario, resumo = atribuir(precos, livro, dias, 2100)
    assert np.isnan(diario.iloc[1].P) and np.isnan(diario.iloc[1].B)
    assert np.isnan(diario.iloc[3].delta)
    assert diario.iloc[2].P == diario.iloc[2].B == 0
    total = resumo.iloc[0]
    assert total.P == 9 and total.B == -2 and total.delta == 11
    assert total.bruto_evitado == -10 and total.custo_poupado == 21
    assert total.dd_m5_P == 51 and total.dias_alterados == 1


@pytest.mark.parametrize("sufixo", ["", ".part"])
def test_recusa_destino_existente_antes_de_ler_fontes(tmp_path, sufixo):
    gravado = tmp_path / ("h24" + sufixo)
    gravado.mkdir()
    with pytest.raises(FileExistsError):
        executar(tmp_path / "h24")
    assert list(gravado.iterdir()) == []
