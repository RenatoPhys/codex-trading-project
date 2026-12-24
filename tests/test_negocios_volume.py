"""Casos artificiais da reconciliação de negócios, sem arquivos do acervo."""

import io
import zipfile

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from barras.negocios_volume import (
    agressao, agregar, b3, comparar, consolidado, rolamentos, sem_cancelados, vwap_win,
)

DIA = pd.Timestamp("2023-03-01")


def test_primeiro_estritamente_apos_e_agregacao_sem_deduplicacao_por_preco():
    ms = np.array([0, 0, 1, 299999, 300000], dtype=np.int64)
    barras = agregar(DIA, ms, np.array([10., 10., 15., 20., 5.]), np.array([1, 1, 5, 3, 2]))
    assert list(barras.negocios) == [4, 1]
    assert list(barras.quantidade) == [10, 2]
    assert barras.vwap[0] == 15.5
    assert barras.primeiro_apos[0] == 15 and pd.isna(barras.primeiro_apos[1])
    assert barras.hora_apos[0] == DIA + pd.Timedelta(milliseconds=1)
    with pytest.raises(ValueError, match="ordem temporal"):
        agregar(DIA, ms[::-1], np.ones(5), np.ones(5))


def test_cancelamento_por_id_e_quarentena():
    ids = np.array([10, 20, 40, 30, 20])
    assert sem_cancelados(ids, np.array([0, 0, 0, 0, 2])).tolist() == [
        True, False, True, True, False]
    for acoes in [[0]*5, [0, 0, 0, 0, 1], [0, 2, 0, 0, 2], [2, 0, 0, 0, 2]]:
        with pytest.raises(ValueError):
            sem_cancelados(ids, np.array(acoes))


def test_b3_usa_hora_em_ms_e_remove_cancelamento():
    f = io.BytesIO()
    with zipfile.ZipFile(f, mode="w") as z:
        z.writestr("fitateste.csv",
                   "DataReferencia;CodigoInstrumento;AcaoAtualizacao;PrecoNegocio;"
                   "QuantidadeNegociada;HoraFechamento;CodigoIdentificadorNegocio\n"
                   "2023-03-01;WDOJ23;0;5000,500;10;113000000;10\n"
                   "2023-03-01;WDOJ23;0;5001,500;12;113000001;20\n"
                   "2023-03-01;WDOJ23;0;5002,500;3;113000050;30\n"
                   "2023-03-01;WDOJ23;2;5001,500;12;113000080;20\n")
    with pytest.raises(ValueError, match="quarentena"):
        b3(f.getvalue(), DIA, {})
    x = b3(f.getvalue(), DIA, {}, corrigir=True)
    assert x.quantidade.iloc[0] == 13 and x.primeiro_apos.iloc[0] == 5002.5
    assert x.hora_apos.iloc[0] == pd.Timestamp("2023-03-01 11:30:00.050")
    assert pd.isna(x.compra.iloc[0])


def test_cotacao_e_flags_mt5_ambiguas():
    t = pa.table({"Ativo": ["WIN@N"]*4, "Preço": [15.]*4, "Quantidade": [10, 6, 3, 2],
                  "data_trade": [DIA]*4, "Tipo": [6, 312, 344, 376]})
    f = io.BytesIO()
    pq.write_table(t, f)
    info = {}
    x = consolidado(f.getvalue(), DIA, info)
    assert info["cotacoes"] == 1 and x.negocios.iloc[0] == 3
    assert x.quantidade.iloc[0] == 11
    assert x.compra.iloc[0] == 6 and x.venda.iloc[0] == 3


def test_compativel_exige_grade_completa_e_quantidade_identica():
    x = agregar(DIA, 36_000_000 + 300_000*np.arange(54), np.ones(54)*10, np.ones(54))
    x = x.set_index("time").assign(fonte="B3", contrato="WINJ23")
    m5 = x[["open", "high", "low", "close"]].assign(volume=1)
    junto = comparar(x, m5)
    assert vwap_win(junto).compativel.iloc[0]
    assert not vwap_win(junto.iloc[1:]).compativel.iloc[0]
    m5.iloc[0, -1] += 1
    assert not vwap_win(comparar(x, m5)).compativel.iloc[0]
    assert pd.isna(agressao(junto).fracao.iloc[0])
    dias = pd.date_range(DIA, periods=4)
    f = pd.concat([junto, junto.shift(1, freq="D").assign(contrato="WINM23"),
                   junto.shift(3, freq="D").assign(contrato="WINQ23")])
    r = rolamentos(f, dias)
    assert r.rolagem.iloc[1] == 1 and pd.isna(r.rolagem.iloc[-1])
