from datetime import date
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from barras.acoes import HIST, SERVIDOR, processar, tratar, verificar
from barras.coletar_acoes import acao, consultar
from barras.dados import load_bars, validate_index
from barras.extrair_acoes import TIPO
from barras.particoes_acoes import exportar


def linhas(*datas):
    return np.array([(d, 10., 12., 9., 11., 5, -1, 800) for d in datas], dtype=TIPO)


def rico(r):
    tipo = [("time", "i8"), *TIPO.descr[1:-1], ("real_volume", "u8")]
    a = np.zeros(len(r), dtype=tipo)
    for k in TIPO.names[1:-1]:
        a[k] = r[k]
    a["time"] = r["time"].astype("datetime64[s]").astype(np.int64)
    a["real_volume"] = r["volume"]
    return a


def test_qualidade_antes_de_converter_tipos():
    a = linhas("2025-01-06 10:10:00", "2025-01-06 10:05:00", "2025-01-06 10:05:00",
               "2025-01-06 10:11:00", "2025-01-06 10:15:00", "2025-01-06 10:20:00")
    a["close"][2], a["volume"][4], a["low"][5] = 12, -3, np.nan
    col, stats = tratar(a, 5)
    assert stats["invalidas"] == 3
    assert stats["repetidas"] == stats["repetidas_diferentes"] == 1
    assert stats["spreads_negativos"] == 2
    assert col["close"].tolist() == [12, 11]
    assert col["anomesdia"].tolist() == [20250106, 20250106]


def test_publicar_validar_e_exportar(tmp_path):
    sql = linhas("2020-01-02 10:00:00", "2021-12-30 10:00:00")
    mt = rico(linhas("2021-12-30 10:00:00", "2022-01-03 10:05:00"))
    mt["close"][0] = 10.2
    fontes = {SERVIDOR: {"5": mt}, "SQLite": {"5": sql}}
    r = processar("ABC3", fontes, tmp_path)
    assert r["comparacoes"][0]["ohlc_diferente"] == 1
    assert r["comparacoes"][0]["anteriores"] == 1
    verificar(tmp_path, r["catalogo"])
    serie = tmp_path / "ABC3_t5.parquet"
    assert load_bars(serie).close.tolist() == [10.2, 11.]
    assert load_bars(tmp_path / HIST / serie.name).close.tolist() == [11., 11.]
    validate_index(load_bars(serie))
    assert pd.read_parquet(serie)["volume"].tolist() == [800, 800]
    diario = tmp_path / "diario"
    assert exportar(serie, diario, date(2021, 12, 30), date(2022, 1, 3)) == 2
    assert (diario / serie.name / "anomesdia=20220103").is_dir()
    pd.testing.assert_frame_equal(load_bars(serie), load_bars(diario / serie.name))
    assert processar("ABC3", fontes, tmp_path) == r
    mt["close"][0] = 10.3
    with pytest.raises(ValueError, match="Divergência"):
        processar("ABC3", fontes, tmp_path)
    (serie / "2021.parquet").rename(serie / "2021.fora")
    with pytest.raises(ValueError, match="ausentes"):
        verificar(tmp_path, r["catalogo"])


def test_so_sqlite_e_sobreposicao_total(tmp_path):
    sql = linhas("2021-12-30 10:00:00")
    fontes = {SERVIDOR: {"5": rico(sql)}, "SQLite": {"5": sql, "2": sql}}
    r = processar("ABC3", fontes, tmp_path)
    assert [s["arquivos"] for s in r["catalogo"]] == [1, 1, 0]
    assert (tmp_path / "ABC3_t2.parquet").is_dir()
    assert not (tmp_path / HIST).exists()


def test_classificacao():
    def validar(s, descricao):
        return acao(SimpleNamespace(name=s, description=descricao, path="BOVESPA\\A VISTA\\" + s))
    assert validar("B3SA3", "B3          ON      NM")
    assert validar("TAEE11", "TAESA       UNT     N2")
    assert not validar("ABCD11", "FII ABCD    CI")
    assert not validar("ABC34", "FIRMA       DR")
    assert not validar("TF484", "ATIVO TESTE   ON DR")
    assert not validar("BBAS11", "BRASIL      ON  SJ1 NM")


def test_terminal_sem_historico_ou_no_limite(monkeypatch):
    monkeypatch.setattr("barras.coletar_acoes.time.sleep", lambda _: None)
    mt = SimpleNamespace(copy_rates_from_pos=lambda *_: rico(linhas()))
    with pytest.raises(RuntimeError, match="sincronização"):
        consultar(mt, "ABC3", 100, date(2026, 1, 1))
    mt.copy_rates_from_pos = lambda *_: rico(linhas("2025-12-30 10:00:00"))
    with pytest.raises(RuntimeError, match="limite"):
        consultar(mt, "ABC3", 1, date(2026, 1, 1))
