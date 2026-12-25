import unittest
import numpy as np
import pandas as pd
from lab_intraday.b3_h43 import normalizar
from lab_intraday.rever_h43 import anterior, anexar
from lab_intraday.horario_h43 import medias_boot
from lab_intraday.cadastro import intervalos, mapa
from lab_intraday.especie_h43 import compativel
from lab_intraday.formacao_h43 import localizar
from pathlib import Path
from tempfile import TemporaryDirectory


class VerificarCadastro(unittest.TestCase):
    def test_exposicao_respeita_inicio_fim_e_bloco(self):
        with TemporaryDirectory() as pasta:
            u = pd.DataFrame(dict(ticker=["AAA3"],emissor="E",selecionado=True,mes="2021-02",
                                  treino_inicio="2020-11-02",treino_fim="2021-01-29"))
            u.to_csv(Path(pasta)/"H43_universo.csv",index=False)
            d = pd.DataFrame(dict(ticker="AAA3",emissor="E",barras=[6,6,6,6,5,6],
                    data=pd.to_datetime(["2020-10-30","2020-11-02","2021-01-29",
                                         "2021-02-01","2021-02-02","2021-03-01"])))
            self.assertEqual(localizar(d,Path(pasta)).etapa.tolist(),["formacao","formacao","voto"])

    def test_separar_especie_da_subclasse(self):
        d = pd.DataFrame(dict(especie_cvm=["PNA","PN","ON","UNT","PN","ON"],
                              classe_b3=["PN","PNB","PN","UNT","ON","ON"],
                              codigo_ok=[True]*5+[False]))
        self.assertEqual(compativel(d).tolist(),[True,True,False,True,False,False])

    def test_acentos_cotahist(self):
        linha = ("01" + " "*25 + "FROTA OCEÂNI" + "PNA").ljust(245)
        self.assertEqual(normalizar(linha.encode("utf8")+b"\r\n")[39:42], b"PNA")
        self.assertEqual(normalizar(linha.encode("latin1")),linha.encode("latin1"))
        with self.assertRaises(ValueError):
            normalizar(b"012026")

    def test_vinculo_sem_informacao_futura(self):
        dias = pd.to_datetime(["2020-01-03","2020-01-06","2020-01-07"])
        b = pd.DataFrame(dict(data=dias,ticker="PAPL3",classe_b3=["ON","PN","ON"],isin="BRTESTE"))
        a = pd.DataFrame(dict(data=dias,ticker="PAPL3",classe="Ações Ordinárias",emissor="C"))
        s = anterior(a,b,dias)
        self.assertEqual(s.classe_ok.tolist(),[False,True,False])
        self.assertEqual(s.codigo_ok.tolist(),[False,True,True])
        pd.testing.assert_frame_equal(anterior(a,b.iloc[:2],dias), s)
        b.loc[2,"isin"] = "NOVO"
        pd.testing.assert_frame_equal(anterior(a,b,dias), s)
        with self.assertRaises(ValueError):
            anterior(a,pd.concat([b,b]),dias)

    def test_pn_e_subclasse(self):
        dias = pd.date_range("2021-01-01",periods=3)
        b = pd.DataFrame(dict(data=dias,ticker="PAPL4",classe_b3=["PNA","PN","ON"],isin="BRTESTE"))
        a = pd.DataFrame(dict(data=dias,ticker="PAPL4",classe="Ações Preferenciais",emissor="C"))
        a.loc[2,"classe"] += " PNA"
        self.assertEqual(anterior(a,b,dias).classe_ok.tolist(),[False,True,False])

    def test_anexo_vazio_interrompe_sem_apagar_passado(self):
        a = pd.DataFrame(dict(CNPJ_Companhia=["a","a"], Data_Referencia=["2019-01-01","2020-01-01"],
            Versao=["1","1"],ID_Documento=["1","2"],Nome_Empresarial="teste",
            Valor_Mobiliario=["Ações Ordinárias",None],Sigla_Classe_Acao_Preferencial=None,
            Classe_Acao_Preferencial=None,Codigo_Negociacao=["PAPL3",None],Composicao_BDR_Unit=None,
            Mercado=["Bolsa",None], Sigla_Entidade_Administradora=["B3",None], Entidade_Administradora=None,
            Data_Inicio_Negociacao=["2018-01-01",None], Data_Fim_Negociacao=None,Segmento=None,
            Data_Inicio_Listagem=None, Data_Fim_Listagem=None))
        g = pd.DataFrame(dict(documento_geral=["1","2"],emissor="a",DT_REFER=a.Data_Referencia,
                              VERSAO="1",DT_RECEB=["2019-10-01","2020-01-03"]))
        base = a.iloc[:1].assign(ID_DOC="1",CNPJ_CIA="a",DT_REFER="2019-01-01",VERSAO="1",DT_RECEB="2019-10-01")
        d = anexar(base,g,a.iloc[1:])
        dias = pd.bdate_range("2020-01-02",periods=4)
        self.assertEqual(mapa(intervalos(d),dias)[0].data.tolist(),dias[:2].tolist())
        with self.assertRaises(ValueError):
            anexar(base,g,a)
        with self.assertRaises(ValueError):
            anexar(base,g,a.iloc[1:].assign(Versao="2"))

    def test_bootstrap_pareado_circular(self):
        ano = np.repeat([2024,2025], [24,25])
        x = np.arange(len(ano)*2).reshape(len(ano),2)
        ok = x[:,0] % 3 != 0
        res = medias_boot(x,ok,ano,10,221)
        r = np.random.default_rng(20261225)
        idx = []
        for k in [2024,2025]:
            j = np.where(ano == k)[0]
            i = r.integers(len(j),size=(221,3))
            ix = (i[:,:,None]+np.arange(10)).reshape(221,-1)[:,:len(j)]%len(j)
            idx.append(j[ix])
        esperado = np.vstack([x[i[ok[i]]].mean(axis=0) for i in np.hstack(idx)])
        np.testing.assert_allclose(res,esperado)
