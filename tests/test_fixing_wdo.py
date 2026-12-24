import pandas as pd
import pytest

from barras.fixing_wdo import HORAS, classificacao
from barras.volume import calendario


def test_fechamento_mes_feriados_e_corte():
    x = classificacao(calendario(), arquivo=None)
    assert x.loc["2022-02-25", "fixing"]  # 28/02 e 01/03 sem sessão
    assert x.loc["2022-03-02", "vencimento"]
    assert x.loc["2024-03-28", "fixing"]  # sexta-feira santa no dia 29
    assert x.loc["2023-12-28", "data_fixing_mes"] == pd.Timestamp("2023-12-29")
    assert not x.loc["2023-12-28", "fixing"]
    assert x.loc["2023-12-28", "fixing_formacao"]
    assert x.loc["2023-12-28", "grupo_calendario"] == "ultimo_pregao_sem_fixing"
    assert not x.loc["2026-12-21", ["fixing", "rolagem_proxy", "fixing_formacao"]].any()
    assert x.loc["2022":, "fixing"].sum() == 55
    assert x.loc["2022":, "rolagem_proxy"].sum() == 59
    assert x.rolagem.isna().all()
    assert x.rolagem_fita.isna().all()


def test_independente_da_amostra():
    dias = pd.DatetimeIndex(["2023-09-15", "2023-09-28", "2023-10-03"])
    x = classificacao(dias, arquivo=None)
    assert not x[["fixing", "rolagem_proxy", "vencimento"]].any().any()
    with pytest.raises(ValueError):
        classificacao(dias.insert(0, dias[0]), arquivo=None)


def test_troca_exige_compatibilidade_e_adjacencia(tmp_path):
    f = tmp_path / "fita.csv"
    linhas = []
    for dia, contrato in [("2023-09-27", "WDOV23"), ("2023-09-28", "WDOV23"),
                          ("2023-09-29", "WDOX23"), ("2023-10-02", "WDOZ23"),
                          ("2023-10-04", "WDOZ23")]:
        for h in HORAS:
            ok = not (dia == "2023-10-02" and h == "13:55")
            linhas.append(dict(time=dia + " " + h, contrato=contrato, compativel=ok, fonte="B3"))
    pd.DataFrame(linhas).to_csv(f, index=False)
    x = classificacao(calendario(), arquivo=f)
    assert not x.loc["2023-09-28", "rolagem"]
    assert x.loc["2023-09-29", "rolagem"]
    assert x.loc["2023-10-02", "rolagem_fita"]
    assert pd.isna(x.loc["2023-10-02", "rolagem"])
    assert pd.isna(x.loc["2023-10-04", "rolagem_fita"])
    assert pd.isna(x.loc["2023-10-04", "rolagem"])
