import unittest
import numpy as np
import pandas as pd

from lab_intraday.regressao import ols
from lab_intraday.experimento import executar, estatisticas
from lab_intraday.inferencia import bootstrap, _saldos


class Lab(unittest.TestCase):
    def test_lado_reaberto_de_csv(self):
        from lab_intraday.validar import comparar_serie
        lado = pd.Series([1,-1,0], dtype="int32")
        comparar_serie(lado.astype("int64"), lado)
        with self.assertRaises(AssertionError):
            comparar_serie(lado.astype("int64"), -lado)

    def test_versao_carregada(self):
        from lab_intraday.fontes import versoes
        self.assertEqual(versoes()["numpy"], np.__version__)

    def test_pasta_exclusiva(self):
        from lab_intraday.__main__ import criar_pasta
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            d = Path(tmp)/"resultado"
            criar_pasta(d)
            (d/"anterior").write_text("preservado")
            with self.assertRaises(FileExistsError):
                criar_pasta(d)
            self.assertEqual((d/"anterior").read_text(), "preservado")

    def setUp(self):
        self.t = pd.Timestamp("2026-01-02 11:00")
        self.m = pd.DataFrame({c: np.arange(100,145,5) for c in ["open","high","low","close"]},
                              index=pd.date_range(self.t, periods=9, freq="5min"))
        self.s = pd.DataFrame(dict(P=[1], B=[-1], decisao=self.t, disponivel=True), index=[self.t.normalize()])

    def test_seis_intervalos_um_custo(self):
        for atraso in (5,10):
            d = executar(self.m, self.s, "WIN", atraso).iloc[0]
            self.assertEqual(d.preco_entrada, 100+atraso)
            self.assertEqual((d.P_6,d.B_6,d.aberturas), (0,-12,7))
            self.assertEqual(d.P_2-d.B_2, 2*d.bruto_P)

    def test_lacuna_qualquer_posicao(self):
        for j in range(1,8):
            d = executar(self.m.drop(self.m.index[j]), self.s, "WIN", 5)
            self.assertTrue(d.indeterminada.iloc[0] and d.P_2.isna().all())
            self.assertNotIn("P", estatisticas(d, 6))
            self.assertTrue(bootstrap({"H42":d}, 5, 10).empty)

    def test_rejeita_duplicado(self):
        with self.assertRaises(ValueError):
            executar(pd.concat([self.m, self.m]), self.s, "WIN", 5)
        with self.assertRaises(ValueError):
            executar(self.m, pd.concat([self.s]*2), "WIN", 5)

    def test_caixa(self):
        d = executar(self.m.iloc[:2], self.s.assign(P=0,B=0), "WIN", 5)
        self.assertFalse(d.indeterminada.iloc[0])
        self.assertEqual(d.P_6.sum(), 0)

    def test_janela_e_escala(self):
        X = np.column_stack([np.ones(100), np.arange(100)])
        y = np.random.default_rng(11).normal(size=100)
        y[11:32] = np.nan
        z,n,b,m = ols(X,y,60,40)
        self.assertEqual(n[70],39)
        self.assertTrue(np.isnan(z[70]))
        self.assertEqual(n[72],40)
        self.assertAlmostEqual(z[72], (y[72]-X[72]@b[72])/np.sqrt(np.sum((y[32:72]-X[32:72]@b[72])**2)/38))
        self.assertEqual(ols(X,X[:,1],60,40)[3][-1], "escala_degenerada")
        self.assertEqual(ols(X*0,y,60,40)[3][-1], "posto_insuficiente")

    def test_giro_por_ano(self):
        a = np.array([[20,12,1,3], [-10,0,1,2], [0,0,0,0]])
        self.assertEqual(_saldos(a).sum(axis=0).tolist(), [10,6])
        with self.assertRaises(ValueError):
            _saldos(np.array([[20,0,1,0]]))

    def test_bootstrap_circular_conjunto(self):
        dias = pd.bdate_range("2020-12-15", periods=31)
        d = pd.DataFrame(dict(P_6=np.arange(31.)**2, B_6=np.arange(31.), P=1, B=1,
                              indeterminada=False, disponivel=True), index=dias)
        li = bootstrap({"H40":d,"H43":d},10,100,5)
        r = np.random.default_rng(5)
        rep = np.zeros(100)
        for _,g in d.groupby(d.index.year):
            idx = r.integers(len(g),size=(100,2))
            indices = (idx[:,:,None]+np.arange(10)).reshape(100,-1)[:,:len(g)] % len(g)
            rep += g.P_6.to_numpy()[indices].sum(axis=1)
        self.assertAlmostEqual(li.erro.iloc[0], (rep/31).std(ddof=1))
        self.assertEqual(li.LI.iloc[0],li.LI.iloc[2])
        self.assertTrue(bootstrap({"H40":d.assign(B_6=d.P_6)},5,100).LI.isna().iloc[1])
