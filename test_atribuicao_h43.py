import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from lab_intraday.atribuicao_h43 import (cestas, componentes, contrafactuais, escala, shapley,
                                         sinais)


class TestAtribuicao(unittest.TestCase):
    def test_associacao_unica_por_pregao(self):
        dias = pd.bdate_range("2024-01-02", periods=94)
        g = pd.MultiIndex.from_product([dias, [f"EMP{i:02d}" for i in range(41)]],
                                       names=["data","emissor"]).to_frame(index=False)
        g["ticker"] = g.emissor + "3"
        g["defasado"] = g.emissor.eq("EMP00") & g.data.eq(dias[-1])
        g["recebido_geral"] = dias[0] - pd.Timedelta(days=5)
        g["documento"],g["documento_geral"],g["barras"] = "101","101",6
        a = g.loc[g.index.repeat(6)].copy()
        a["time"] = a.data + pd.to_timedelta(np.tile(np.arange(630,660,5),len(g)), unit="min")
        a["open"],a["close"] = 10,11
        with TemporaryDirectory() as pasta:
            arq = Path(pasta)/"documentos.parquet"
            g.to_parquet(arq, index=False)
            (_,c,_), (_,cr,_) = componentes(dias, a, arq)
            self.assertEqual(c.ausente.sum(),0)
            self.assertEqual(cr.ausente.sum(),1)
            self.assertEqual(cr.corte_cadastral.sum(),1)
            self.assertEqual(cr.faltam_barras.sum(),0)

    def test_interacao_e_cancelamento(self):
        self.assertEqual(shapley(0,0,0,1), (.5,.5))
        self.assertEqual(shapley(0,1,0,0), (.5,-.5))
        self.assertEqual(shapley(-7,-5,-3,12), (8.5,10.5))

    def test_ordem_inversa(self):
        x = np.array([1,2,3,4])
        y = np.array([2,-1,4,5])
        a,b = shapley(x,y,2*x,3*y)
        c,d = shapley(3*y,2*x,y,x)
        np.testing.assert_array_equal(a,-c)
        np.testing.assert_array_equal(b,-d)

    def test_decisao_limite_e_zero(self):
        x = pd.DataFrame(dict(x=[1,0,-1], A=[1,1,-1], alfa=0., beta=0., escala=1.,
                              decisao=pd.Timestamp("2024-05-10 11:00"), disponivel=True))
        self.assertEqual(sinais(x,x).P.tolist(),[1,0,-1])
        with self.assertRaises(ValueError):
            sinais(x,x.assign(escala=0))
        with self.assertRaises(ValueError):
            sinais(x,x.assign(x=0))

    def test_corte_em_120(self):
        s = pd.DataFrame(dict(A=np.ones(123), x=np.ones(123), alfa=0., beta=0., n=120, disponivel=False))
        s.loc[0,"A"] = 1000
        s.loc[121,"disponivel"] = True
        s.loc[121:,"A"] = -1000
        self.assertAlmostEqual(escala(s).iloc[121],np.sqrt(120/118))

    def test_classe_e_mes_sem_cesta(self):
        d = pd.to_datetime(["2024-01-02","2024-02-01"])
        p = pd.DataFrame(dict(mes=pd.Period("2024-01"), emissor=range(40), ticker=range(40),
                              ordem=range(40), blocos=60, movimentos=120, selecionado=True))
        r = p.copy()
        r.loc[0,"ticker"] = 41
        m,_ = cestas(p,r,d)
        self.assertEqual(m.iloc[0].emissores_comuns,40)
        self.assertEqual(m.iloc[0].pares_comuns,39)
        self.assertEqual(m.iloc[0].troca_classe,1)
        self.assertTrue(np.isnan(m.iloc[1].emissores_comuns))

    def test_ordre_latente(self):
        t = pd.to_datetime(["2024-01-02"])
        p = pd.DataFrame(dict(decisao=t+pd.Timedelta(hours=11), disponivel=True, x=.001,
                              A=0., alfa=0., beta=0., escala=.1, P=0, B=0, z=0., n=110,
                              validos=40),index=t)
        r = p.assign(A=.12, alfa=.12)
        w = pd.DataFrame(dict(open=np.arange(100,135,5), high=150, low=90, close=120),
                         index=pd.date_range("2024-01-02 11:05", periods=7, freq="5min"))
        d,_ = contrafactuais(p,r,w,5)
        self.assertTrue(d.latente.iloc[0])
        self.assertEqual(d.liquido_A.iloc[0],6)
        self.assertEqual(d.liquido_ajuste.iloc[0],-6)
        self.assertEqual(d.delta_liquido.iloc[0],0)


if __name__ == "__main__":
    unittest.main()
