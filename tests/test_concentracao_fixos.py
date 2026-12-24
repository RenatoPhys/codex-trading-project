import pandas as pd
import pytest

from barras.concentracao_fixos import _livro


def _ordens():
    return pd.DataFrame({
        "livro": ["P", "B"], "status": ["encerrada", "encerrada"], "lado": [1, -1],
        "disponivel_em": pd.to_datetime(["2024-06-04 13:10", "2024-06-04 14:10"]),
        "entrada": pd.to_datetime(["2024-06-04 13:15", "2024-06-04 14:15"]),
        "saida": pd.to_datetime(["2024-06-04 13:45", "2024-06-04 14:45"]),
        "preco_entrada": [5100, 5110], "preco_saida": [5103.5, 5111],
        "bruto_centavos": [3500, -1000],
    }, index=pd.DatetimeIndex(["2024-06-04"] * 2))


def test_fim_da_formacao_na_r2_antes_da_espera():
    p = _livro(_ordens(), "P").iloc[0]
    b = _livro(_ordens(), "B").iloc[0]
    assert p.sinal == pd.Timestamp("2024-06-04 13:05")
    assert b.sinal == pd.Timestamp("2024-06-04 14:05")
    assert p.bruto == 35 and b.bruto == -10
    assert p.entrada - p.sinal == b.entrada - b.sinal == pd.Timedelta("10min")


def test_recusa_segunda_entrada_no_mesmo_livro():
    with pytest.raises(ValueError, match="repetida"):
        _livro(pd.concat([_ordens()] * 2), "P")
