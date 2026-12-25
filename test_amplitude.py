import unittest

import numpy as np
import pandas as pd

from lab_intraday.amplitude import amplitude, blocos, selecionar, participacao, estimar
from lab_intraday.cadastro import mapa, intervalos, CLASSES


def criar(dias, n=40):
    grade = ((dias.to_numpy()[:, None] + np.arange(630, 660, 5).astype("timedelta64[m]"))).ravel()
    a = pd.DataFrame({"time": np.tile(grade, n), "emissor": np.repeat([str(j) for j in range(n)], len(grade)),
                      "ticker": np.repeat(["T"+str(j) for j in range(n)], len(grade)),
                      "open": 10., "close": 11.})
    win = pd.DataFrame(dict(open=100., high=105., low=100., close=105.), index=grade)
    return a, win


class Cestas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dias = pd.bdate_range("2020-01-01", periods=90)
        cls.a, cls.w = criar(cls.dias)

    def test_39_e_40(self):
        for n in (39, 40):
            a = self.a[self.a.emissor.astype(int) < n]
            u = selecionar(blocos(a, self.dias), self.dias)
            self.assertEqual(u.selecionado.sum() > 0, n == 40)
            self.assertTrue((u.treino_fim < u.mes.dt.start_time).all())

    def test_57_dias_minimo(self):
        ini = self.dias.get_loc(pd.Timestamp("2020-04-01")) - 60
        for faltas in (3, 4):
            f = self.a.emissor.eq("0") & self.a.time.dt.normalize().isin(self.dias[ini:ini+faltas])
            u = selecionar(blocos(self.a[~f], self.dias), self.dias)
            self.assertEqual(u[u.mes == "2020-04"].selecionado.sum(), 40 if faltas == 3 else 0)

    def test_35_36_desaparecimento_e_duas_classes(self):
        a = pd.concat([self.a, self.a[self.a.emissor == "1"].assign(ticker="A1")])
        for falta in (4, 5):
            f = (a.time.dt.month == 4) & (a.emissor.astype(int) >= 40-falta)
            b = blocos(a[~f], self.dias)
            u = selecionar(b, self.dias)
            self.assertTrue(u[u.selecionado & u.emissor.eq("1")].ticker.eq("A1").all())
            s, c = participacao(b, self.dias, u)
            self.assertEqual(s.loc["2020-04-01", "validos"], 40-falta)
            self.assertEqual(s.loc["2020-04-01", "cesta"], 40)
            self.assertEqual(np.isfinite(s.loc["2020-04-01", "A"]), falta == 4)

    def test_zeros_e_duplicatas(self):
        with self.assertRaises(ValueError):
            blocos(pd.concat([self.a, self.a.head(1)]), self.dias)
        with self.assertRaises(ValueError):
            blocos(self.a.assign(open=0), self.dias)
        a = self.a.copy()
        a.loc[a.emissor.eq("1") & (a.time.dt.month == 4), "close"] = 10
        s = amplitude(self.w, self.dias, a)[0]
        self.assertEqual(s.loc["2020-04-02", "A"], 39/40)

    def test_win_neutro(self):
        r = np.random.default_rng(9)
        w = self.w.copy()
        w.close = r.uniform(100, 105, len(w))
        w.iloc[-1, w.columns.get_loc("close")] = 100
        s = pd.DataFrame(dict(validos=40, cesta=40, A=r.uniform(-.1, .1, len(self.dias))), index=self.dias)
        s.iloc[-1, -1] = 1
        d = estimar(w, s).iloc[-1]
        self.assertGreater(d.z, 1)
        self.assertEqual(d.P, 0)
        self.assertEqual(d.motivo, "win_zero")

    def test_causalidade_virada(self):
        dias = pd.bdate_range("2020-01-01", periods=190)
        a, w = criar(dias)
        r = np.random.default_rng(81)
        a.close = r.choice([9., 11.], size=len(a))
        w.close = r.integers(100, 106, len(w))
        corte = pd.Timestamp("2020-09-01 11:00")
        s = amplitude(w, dias, a)[0].loc[:corte]
        self.assertTrue(s.disponivel.iloc[-1])
        curto = amplitude(w[w.index < corte], dias[dias <= corte], a[a.time < corte])[0]
        pd.testing.assert_frame_equal(s, curto)
        a.loc[a.time >= corte, "close"] = 1
        w.loc[w.index >= corte, "close"] = 1
        pd.testing.assert_frame_equal(s, amplitude(w, dias, a)[0].loc[:corte])

    def test_fca_entrega_tardia_troca_codigo_e_conflito(self):
        d = pd.DataFrame(dict(CNPJ_CIA=["1","1","2","3"], CNPJ_Companhia=["1","1","2","4"],
            Codigo_Negociacao=["TEST3", "NOVO3", "NOVO3", "OUTR3"], Valor_Mobiliario=CLASSES[:1]*4,
            ID_DOC=["1","2","3","4"], DT_RECEB=["2019-12-30","2020-01-05","2020-01-08","2019-12-30"],
            DT_REFER=["2019-01-01","2020-01-01","2020-01-01","2019-01-01"], VERSAO="1",
            Nome_Empresarial="Empresa", Mercado="Bolsa", Sigla_Entidade_Administradora="B3",
            Sigla_Classe_Acao_Preferencial="", Data_Inicio_Negociacao="2018-01-01",
            Data_Fim_Negociacao=None, Data_Inicio_Listagem=None, Data_Fim_Listagem=None))
        dias = pd.date_range("2020-01-01", periods=10)
        m, amb = mapa(intervalos(d), dias)
        self.assertEqual(m.sort_values("data").ticker.tolist(), ["TEST3"]*5+["NOVO3"]*3)
        self.assertEqual(len(amb), 4)
        self.assertEqual(m.emissor.unique().tolist(), ["1"])
        anterior = mapa(intervalos(d.iloc[:1]), dias)[0]
        self.assertEqual(m[m.data <= dias[4]].ticker.tolist(), anterior[anterior.data <= dias[4]].ticker.tolist())
