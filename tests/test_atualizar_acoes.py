from datetime import date, datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from barras.acoes import SERVIDOR, TEMPOS, gravar_json, processar, salvar_csv
from barras.atualizar_acoes import atualizar, corte


FIM = date(2026, 1, 2)
DIAS = ["2025-12-29", "2025-12-30", "2026-01-02", "2026-01-05"]


def rates(tf, dias):
    tipo = [("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"),
            ("close", "f8"), ("tick_volume", "u8"), ("spread", "i4"), ("real_volume", "u8")]
    hora = "00:00" if tf == 16408 else "10:00"
    return np.array([(np.datetime64(f"{d}T{hora}", "s").astype("i8"), 10, 12, 9, 11, 5, 1, 800)
                     for d in dias], dtype=tipo)


class Terminal:
    def __init__(self):
        self.servidor = SERVIDOR
        self.simbolo = SimpleNamespace(name="PETR4", description="PETROBRAS   PN  EDJ N2",
                                       path=r"BOVESPA\A VISTA\PETR4", select=False)

    def account_info(self):
        return SimpleNamespace(server=self.servidor)

    def terminal_info(self):
        return SimpleNamespace(connected=True, maxbars=1_000_000)

    def symbols_get(self):
        return (self.simbolo,)

    def symbol_info(self, s):
        assert s == self.simbolo.name
        return self.simbolo

    def symbol_select(self, s, ativar):
        self.symbol_info(s).select = ativar
        return True

    def copy_rates_range(self, s, tf, inicio, fim):
        assert self.symbol_info(s).select
        assert inicio.utcoffset() == fim.utcoffset() == timedelta(0)
        r = rates(tf, DIAS)
        return r[(r["time"] >= inicio.timestamp()) & (r["time"] <= fim.timestamp())]

    def last_error(self):
        return 1, "Success"


@pytest.fixture
def base(tmp_path):
    controle = tmp_path / "_controle"
    controle.mkdir()
    inicial = {str(tf): rates(tf, DIAS[:2]) for tf in TEMPOS}
    sql = {"5": rates(5, ["2023-08-04"])}
    dados = processar("PETR4", {SERVIDOR: inicial, "SQLite": sql}, tmp_path)
    salvar_csv(controle / "series.csv", dados["catalogo"])
    salvar_csv(controle / "sobreposicao.csv", dados["comparacoes"])
    salvar_csv(controle / "universo.csv", [dict(
        ativo="PETR4", lista=1, rico=1, sqlite=1, descricao="PETROBRAS   PN  EDJ N2",
        revisao_rico="conferido", fontes="Rico-DEMO / SQLite", inicio="2023-08-04", fim=DIAS[1])])
    gravar_json(controle / "coleta.json", {"mt5": {"fim": DIAS[1], "servidor": SERVIDOR}})
    return tmp_path


def test_corte_local():
    assert corte(datetime(2026, 1, 1, 21, 14, 59)) == date(2025, 12, 31)
    assert corte(datetime(2026, 1, 1, 21, 15)) == date(2026, 1, 1)


def test_virada_de_ano_e_reexecucao(base):
    mt = Terminal()
    legado = base / "_historico_sqlite/PETR4_t5.parquet/2023.parquet"
    antes = legado.read_bytes()
    for selecionado in (False, True):
        mt.simbolo.select = selecionado
        atualizar(mt, base, FIM)
        assert mt.simbolo.select is selecionado
        assert legado.read_bytes() == antes
        for tf in TEMPOS:
            pasta = base / f"PETR4_t{tf}.parquet"
            assert (pasta / "2026.parquet").exists()
            assert pd.read_parquet(pasta).anomesdia.tolist() == [20251229, 20251230, 20260102]
        series = pd.read_csv(base / "_controle/series.csv")
        rico = series[series.fonte == SERVIDOR]
        assert len(rico) == len(TEMPOS)
        assert (rico.linhas == 3).all() and (rico.arquivos == 2).all()
        assert (rico.fim == FIM.isoformat()).all()
        assert pd.read_csv(base / "_controle/universo.csv").fim.iloc[0] == FIM.isoformat()


def test_servidor_incorreto_nao_publica(base):
    mt = Terminal()
    mt.servidor = "Outro"
    with pytest.raises(RuntimeError):
        atualizar(mt, base, FIM)
    assert not list(base.glob("*_t*.parquet/2026.parquet"))
    assert not mt.simbolo.select


def test_revisao_de_preco_e_lacuna_no_mesmo_ano(base):
    mt = Terminal()
    original = mt.copy_rates_range

    def com_revisao(s, tf, inicio, fim):
        r = original(s, tf, inicio, fim)
        r["close"][0] = 11.8
        return r

    mt.copy_rates_range = com_revisao
    atualizar(mt, base, FIM)
    retorno = atualizar(mt, base, date(2026, 1, 5))
    assert retorno["adicionadas"] == 8
    assert retorno["divergencias_ohlc"] == {"PETR4": 8}
    assert not retorno["erros"]
    df = pd.read_parquet(base / "PETR4_t5.parquet")
    assert df.close.tolist() == [11.] * 4
    assert df.time.is_unique
    assert atualizar(mt, base, date(2026, 1, 5))["adicionadas"] == 0


def test_falha_intradiaria_nao_publica_d1_nem_avanca_controle(base, monkeypatch):
    monkeypatch.setattr("barras.atualizar_acoes.time.sleep", lambda _: None)
    mt = Terminal()
    original = mt.copy_rates_range
    mt.copy_rates_range = lambda s, tf, i, f: None if tf == 30 else original(s, tf, i, f)
    r = atualizar(mt, base, FIM)
    assert "PETR4" in r["erros"]
    assert not list(base.glob("*_t*.parquet/2026.parquet"))
    assert not (base / "_controle/ultimo_sucesso.json").exists()
    assert not mt.simbolo.select


def test_retomada_de_troca_interrompida(base, monkeypatch):
    from pathlib import Path
    mt = Terminal()
    original = Path.replace

    def falhar_uma_vez(self, destino):
        if destino.name == "series.csv":
            raise PermissionError("catálogo em uso")
        return original(self, destino)

    with monkeypatch.context() as local:
        local.setattr(Path, "replace", falhar_uma_vez)
        with pytest.raises(PermissionError):
            atualizar(mt, base, FIM)
    assert (base / "_controle/pendente.json").is_file()
    assert atualizar(mt, base, FIM)["adicionadas"] == 0
    assert not (base / "_controle/pendente.json").exists()
    catalogo = pd.read_csv(base / "_controle/series.csv")
    assert (catalogo.loc[catalogo.fonte == SERVIDOR, "linhas"] == 3).all()
