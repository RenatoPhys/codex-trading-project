"""Conciliação da H39 com a grade de uma vaga do WDO, usando dados artificiais."""
import csv

import pytest

from painel.fabrica import _impulso


def gravar(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def montar(tmp_path, erro=None):
    pasta = tmp_path / "resultados/concentracao/h39_001"
    pasta.mkdir(parents=True)
    datas = ["2020-01-02", "2021-01-04"]
    diario, resumo, custos = [], [], {}
    for custo in (11, 21):
        anos = []
        for i, d in enumerate(datas):
            ano = int(d[:4])
            linha = dict(data=d, custo=custo)
            for modo, bruto in [("sem_K", 50), ("K60", 35), ("K120", 40)]:
                liquido = bruto - custo
                linha[modo] = liquido
                resumo.append(dict(custo=custo, modo=modo, ano=ano, bruto=bruto, liquido=liquido,
                                   operacoes=1, dd=4, delta=bruto-50))
                if i == 1:
                    resumo.append(dict(custo=custo, modo=modo, ano="Total", bruto=2*bruto,
                                       liquido=2*liquido, operacoes=2, dd=4, delta=2*(bruto-50)))
            diario.append(linha)
            anos.append(dict(ano=ano, operacoes=1, dd=4, liquido=50-custo))
        custos[str(custo)] = dict(operacoes=2, dd=4, liquido=2*(50-custo), anual=anos)
    if erro == "calendario":
        diario.reverse()
    elif erro == "referencia":
        diario[0]["sem_K"] += 1
    elif erro == "saldo":
        diario[-1]["K120"] += 1
    elif erro == "delta":
        resumo[1]["delta"] = 0
    elif erro == "faltante":
        resumo.pop()
    elif erro == "duplicado":
        resumo.append(resumo[0])
    elif erro == "risco":
        custos["11"]["dd"] = 3
    gravar(pasta / "diario.csv", diario)
    gravar(pasta / "resumo.csv", resumo)
    original = dict(nome="impulso", limite="1", diario=[39, 39], contagem=[1, 1], custos=custos)
    return _impulso(tmp_path, datas, [dict(id="H24", base=11, estresse=21, cenarios=[original])])


def test_painel_sem_estudo_local(tmp_path):
    assert _impulso(tmp_path, [], []) is None


def test_dados_da_comparacao(tmp_path):
    dados = montar(tmp_path)
    estresse = dados["custos"][dados["estresse"]]
    assert estresse["series"] == [[29,29],[14,14],[19,19]]
    assert estresse["resumo"]["Total"][1]["delta"] == -30


@pytest.mark.parametrize("erro", ["calendario","referencia","saldo","delta","faltante","duplicado","risco"])
def test_divergencia_interrompe_geracao(tmp_path, erro):
    with pytest.raises(ValueError):
        montar(tmp_path, erro)
