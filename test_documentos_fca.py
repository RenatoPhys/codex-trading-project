"""Casos sintéticos e autônomos para o resgate de versões FCA."""
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import zipfile

import pandas as pd

from lab_intraday.documentos_fca import (COLUNAS, ENDERECO, confrontar, data,
                                        extrair, url_oficial, volumes_repetidos, xml)


Z = SimpleNamespace(emissor="01.234.567/0001-90", CD_CVM="012345", documento_geral="902",
                    DT_REFER="2020-01-01", DT_RECEB="2020-05-12", VERSAO="2",
                    DENOM_CIA="Companhia sintética")
EXTERNO = """<Documento><CompanhiaAberta>
<NumeroCnpjCompanhiaAberta>01.234.567/0001-90</NumeroCnpjCompanhiaAberta>
<CodigoCvm>01234-5</CodigoCvm></CompanhiaAberta>
<NumeroSequencialDocumento>902</NumeroSequencialDocumento>
<DataReferenciaDocumento>2020-01-01T00:00:00</DataReferenciaDocumento>
<NumeroVersaoDocumento>2</NumeroVersaoDocumento>
<DataEntrega>2020-05-12T14:13:00</DataEntrega></Documento>"""
NOVO = """<?xml version="1.0" encoding="utf-8"?>
<Xmlformulariocadastral><DadosEmpresa><CnpjEmpresa>01234567000190</CnpjEmpresa>
<CodigoCVM>012345</CodigoCVM><RazaoSocialEmpresa>Sintética</RazaoSocialEmpresa></DadosEmpresa>
<Documento><VersaoDocumento>2</VersaoDocumento><AnoReferencia>2020</AnoReferencia></Documento>
<ValoresMobiliarios>{}</ValoresMobiliarios></Xmlformulariocadastral>"""
VALOR = """<ValoresMobiliariosNegociados><ValorMobiliarioNegociado>21</ValorMobiliarioNegociado>
<AcoesBdrsUnitsAdmitidosNegociacao><ClasseAcaoPreferencial>1</ClasseAcaoPreferencial>
<CodigoNegociacao>TEST5</CodigoNegociacao></AcoesBdrsUnitsAdmitidosNegociacao>
<MercadoVmCapitalNegociado>3</MercadoVmCapitalNegociado>
<EntidadeAdministradoraMercado>75</EntidadeAdministradoraMercado>
<DtInicioNegociacao>01/01/2018</DtInicioNegociacao><DtFimNegociacao>21/11/2020</DtFimNegociacao>
<DtInicioListagem>12/04/2017 0:00:00</DtInicioListagem></ValoresMobiliariosNegociados>"""


def pacote(outer=EXTERNO, novo=NOVO.format(VALOR)):
    dentro, fora = io.BytesIO(), io.BytesIO()
    with zipfile.ZipFile(dentro, mode="w") as z:
        if novo is not None:
            z.writestr("1FCA2020v2.xml", novo.encode("latin1"))
        else:
            z.writestr("Documento.xml", EXTERNO)
            z.writestr("ValorMobiliarioMercadoNegociacao.xml", """
              <ArrayOfValorMobiliario><ValorMobiliario><CodigoNegociacao>TEST3</CodigoNegociacao>
              <ValorMobiliarioNegociado><DescricaoOpcaoDominio>Ações Ordinárias</DescricaoOpcaoDominio>
              </ValorMobiliarioNegociado><MercadosNegociacao><MercadoNegociacao>
              <DataInicioNeg>2019-05-29T00:00:00</DataInicioNeg>
              <DataFimNeg>0001-01-01T00:00:00</DataFimNeg></MercadoNegociacao></MercadosNegociacao>
              </ValorMobiliario></ArrayOfValorMobiliario>""")
    with zipfile.ZipFile(fora, mode="w") as z:
        z.writestr("FormularioCadastral.xml", outer)
        z.writestr("Teste.fca", dentro.getvalue())
    return fora


class DocumentosTest(unittest.TestCase):
    def test_anexo_ausente_nao_confundido_com_vazio(self):
        dentro, fora = io.BytesIO(), io.BytesIO()
        with zipfile.ZipFile(dentro, mode="w") as z:
            z.writestr("Documento.xml", EXTERNO)
            z.writestr("FormularioCadastral.xml", "<FCA/>")
            z.writestr("DRI.xml", "<DRI/>")
        with zipfile.ZipFile(fora, mode="w") as z:
            z.writestr("FormularioCadastral.xml", EXTERNO)
            z.writestr("Teste.fca", dentro.getvalue())
        linhas, tipo, n, _ = extrair(fora, Z)
        self.assertEqual((tipo,n), ("antigo_sem_anexo",0))
        self.assertEqual(linhas[0][5:], [""] * 13)

    def test_link_do_indice(self):
        self.assertEqual(url_oficial("123", ENDERECO.replace("https:", "http:")+"123"), ENDERECO+"123")
        for url in [ENDERECO+"432", "https://example.com/123", ENDERECO+"123&abc"]:
            with self.assertRaises(ValueError):
                url_oficial("123", url)

    def test_formato_antigo(self):
        linhas, tipo, n, _ = extrair(pacote(novo=None), Z)
        self.assertEqual((tipo, n), ("antigo", 1))
        self.assertEqual(linhas[0][8], "TEST3")
        self.assertEqual(linhas[0][13:15], ["2019-05-29", ""])
        self.assertEqual(len(linhas[0]), len(COLUNAS))

    def test_formato_novo_acentos_e_datas(self):
        linhas, tipo, n, _ = extrair(pacote(), Z)
        self.assertEqual((tipo, n), ("novo", 1))
        item = dict(zip(COLUNAS, linhas[0]))
        self.assertEqual(item["Codigo_Negociacao"], "TEST5")
        self.assertEqual(item["Sigla_Classe_Acao_Preferencial"], "PNA")
        self.assertEqual(item["Data_Inicio_Listagem"], "2017-04-12")
        self.assertEqual(item["Data_Fim_Negociacao"], "2020-11-21")
        self.assertEqual(item["Mercado"], "Bolsa")
        self.assertEqual(item["Sigla_Entidade_Administradora"], "B3")

    def test_secao_vazia_substitui_sem_inventar_ativo(self):
        linhas, _, quantidade, _ = extrair(pacote(novo=NOVO.format("")), Z)
        self.assertEqual(quantidade, 0)
        self.assertEqual(linhas[0][3], Z.documento_geral)
        self.assertEqual(linhas[0][5:], [""] * 13)

    def test_conflitos_de_identificacao(self):
        for de, para in [("902", "903"), ("2020-05-12", "2020-05-11"), ("2020-01-01", "2019-01-01"),
                         ("01234-5", "12345-6"), ("0001-90", "0001-91"), (">2<", ">3<")]:
            with self.assertRaises(ValueError):
                extrair(pacote(outer=EXTERNO.replace(de, para)), Z)
        with self.assertRaises(ValueError):
            extrair(pacote(novo=NOVO.format(VALOR).replace("01234567000190", "99999999000109")), Z)

    def test_validacao_de_dominio(self):
        with self.assertRaises(ValueError):
            extrair(pacote(novo=NOVO.format(VALOR.replace(">21<", ">900<"))), Z)
        with self.assertRaises(ValueError):
            xml(b"<!DOCTYPE x><x/>")
        with self.assertRaises(ValueError):
            data("00/01/2024")

    def test_confronto_e_fim_exclusivo(self):
        ativos = pd.DataFrame(extrair(pacote(), Z)[0], columns=COLUNAS)
        exp = pd.DataFrame(dict(data=["2020-05-13", "2020-11-21", "2020-07-01"],
                                ticker=["TEST5", "TEST5", "TEST4"], emissor=Z.emissor,
                                documento="123", documento_geral="902"))
        antes = exp.assign(classe="Ações Preferenciais PNA")
        d = confrontar(exp, ativos, antes, [])
        self.assertEqual(d.situacao.tolist(), ["confirmado", "vigencia_nao_confirmada", "ticker_ausente"])
        d = confrontar(exp, ativos, antes.assign(classe="Ações Ordinárias"), [])
        self.assertEqual(d.situacao.iloc[0], "classe_divergente")

    def test_coincidencia_exige_as_duas_series_inteiras(self):
        with TemporaryDirectory() as tmp:
            exp = Path(tmp) / "exp.csv"
            arq = Path(tmp) / "dados.parquet"
            e = pd.DataFrame(dict(data="2023-01-02", ticker=["AAAA3", "BBBB3", "CCCC3"],
                                  emissor=["A", "B", "C"], documento_geral="123", defasado=False))
            e.to_csv(exp, index=False)
            a = pd.concat([pd.DataFrame(dict(time=pd.date_range("2023-01-02 10:30", periods=6, freq="5min"),
                ticker=z.ticker, emissor=z.emissor, fonte="teste", volume=[1,2,3,4,5,6],
                tick_volume=[1,1,1,1,1,2 if z.emissor == "C" else 1])) for z in e.itertuples()])
            a.to_parquet(arq, index=False)
            duplas, n = volumes_repetidos(exp, arq)
            self.assertEqual(n, 3)
            self.assertEqual(set(duplas.ticker), {"AAAA3", "BBBB3"})


if __name__ == "__main__":
    unittest.main()
