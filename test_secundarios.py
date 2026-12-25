"""Validações sintéticas de relógio, fronteiras e causalidade de H40/H41."""
import unittest

import numpy as np
import pandas as pd

from lab_intraday.secundarios import _rsi_wilder, persistencia, retencao


def _barras(valores, minuto):
    dias = pd.bdate_range("2022-01-03", periods=len(valores), name="data")
    idx = dias.repeat(valores.shape[1]) + pd.to_timedelta(
        np.tile(minuto + 5 * np.arange(valores.shape[1]), len(dias)), unit="min")
    f = valores.ravel()
    a = np.column_stack([valores[:, 0], valores[:, :-1]]).ravel()
    frame = pd.DataFrame(dict(open=a, high=np.maximum(a, f), low=np.minimum(a, f),
                              close=f, volume=1), index=idx)
    return frame, dias


def _causalidade(funcao, barras, dias, i):
    todos = funcao(barras, dias)
    corte = todos.iloc[i].decisao
    # A barra aberta na decisão ainda não fechou.
    prefixo = funcao(barras.loc[barras.index < corte], dias[:i + 1])
    pd.testing.assert_frame_equal(prefixo, todos.iloc[:i + 1])
    alterados = barras.copy()
    alterados.loc[alterados.index >= corte, ["open", "high", "low", "close"]] += 500
    pd.testing.assert_frame_equal(prefixo, funcao(alterados, dias).iloc[:i + 1])


class Persistencia(unittest.TestCase):
    def test_rsi_reinicia_e_suaviza(self):
        a = [0, 1, 1, 1, 1, 1, 1, -1, -1, -1, -4]
        f = np.array([np.cumsum(a), np.ones(11), -np.arange(11), np.arange(11)])
        rsi = _rsi_wilder(f)
        self.assertTrue(np.isnan(rsi[:, :9]).all())
        np.testing.assert_allclose(rsi[:, 9], [100 * 6 / 9, 50, 0, 100])
        self.assertAlmostEqual(rsi[0, 10], 100 * (8 * 6 / 9) / (8 + 4))

    def test_votos_sao_estritos_e_variacao_comeca_na_abertura(self):
        valores = np.array([100000 - 5 * np.minimum(np.arange(24), 12)])
        barras, dias = _barras(valores, 540)
        # O fechamento das 10h cai frente às 9h55, mas supera a abertura das 10h.
        barras.iloc[12, [0, 2]] = valores[0, 12] - 10
        linha = persistencia(barras, dias).iloc[0]
        self.assertEqual((linha.votos, linha.V, linha.D, linha.RV), (-1, -1, 10, 10))
        self.assertEqual((linha.P, linha.B), (0, 0))

    def test_limiares_de_rsi_e_fechamentos_iguais(self):
        # As variações das 9h55 recebem peso 8/9 em relação às das 10h.
        valores = np.full((2, 24), 100000.)
        valores[:, 11:] += np.array([[-315], [45]])
        valores[:, 12:] += np.array([[520], [-60]])
        np.testing.assert_allclose(_rsi_wilder(valores)[:, 12], [65, 40])
        s = persistencia(*_barras(valores, 540))
        self.assertEqual(s.votos.tolist(), [1, -1])

    def test_zero_em_caixa_e_falta_invalidam_treino(self):
        barras, dias = _barras(np.full((84, 24), 100000.), 540)
        barras.iloc[23, [1, 3]] += 5
        barras = barras.drop(barras.index[28])
        s = persistencia(barras, dias)
        self.assertFalse(s.iloc[1].disponivel)
        self.assertEqual(s.iloc[1].motivo, "lacuna_win")
        self.assertEqual(s.iloc[-1].n, 1)
        self.assertTrue(s.iloc[-1].disponivel)
        self.assertEqual((s.iloc[-1].P, s.iloc[-1].B), (0, 0))
        self.assertEqual(s.iloc[-1].motivo, "deslocamento_zero")

    def test_ols_e_causalidade(self):
        rng = np.random.default_rng(20261225)
        variacoes = rng.integers(-10, 11, size=(150, 27)) * 5
        d_zero = variacoes[:, 12:24].sum(axis=1) == 0
        variacoes[d_zero, 23] += 5
        barras, dias = _barras(100000 + variacoes.cumsum(axis=1), 540)
        s = persistencia(barras, dias)
        self.assertEqual(s.iloc[79].n, 79)
        self.assertFalse(s.iloc[79].disponivel)
        self.assertEqual(s.iloc[80].n, 80)
        self.assertTrue(s.iloc[80].disponivel)
        self.assertEqual(s.iloc[-1].n, 120)
        self.assertTrue(s.B.iloc[80:].ne(0).all())
        self.assertTrue(s.P.ne(0).any())
        np.testing.assert_equal(s.P.to_numpy(), np.where((s.V > 0) & (s.z >= 1), np.sign(s.D), 0))
        x = np.column_stack([np.ones(len(dias)), np.log1p(abs(s.D)), np.log1p(s.RV), s.razao])
        X, y = x[-121:-1], s.V.to_numpy()[-121:-1]
        beta = np.linalg.solve(X.T @ X, X.T @ y)
        esc = np.sqrt(np.sum((y - X @ beta) ** 2) / 116)
        self.assertAlmostEqual(s.z.iloc[-1], (s.V.iloc[-1] - x[-1] @ beta) / esc)
        _causalidade(persistencia, barras, dias, 121)


class Retencao(unittest.TestCase):
    def setUp(self):
        self.valores = np.tile(5000. + np.arange(64), (81, 1))

    def _ultima(self):
        return retencao(*_barras(self.valores, 595)).iloc[-1]

    def test_empate_nao_e_choque_e_15h_fora(self):
        self.valores[-1, 61:] += 200
        linha = self._ultima()
        self.assertEqual(linha.atribuicao, "sem_choque")
        self.assertTrue(linha.disponivel)
        self.assertEqual((linha.P, linha.B), (0, 0))
        self.assertEqual((linha.n, linha.p95), (80, 1))

    def test_negativo_meio_e_um(self):
        for fim, r, lado in [(4998, .5, 1), (4996, 1, -1)]:
            with self.subTest(r=r):
                self.valores[-1, 1:5] = [4996, 4995, 4996, fim]
                linha = self._ultima()
                self.assertEqual((linha.P, linha.B, linha.R), (lado, -1, r))
                self.assertEqual(linha.choque.strftime("%H%M"), "1000")
                self.assertEqual(linha.decisao.strftime("%H%M"), "1020")

    def test_nao_procura_segundo_choque(self):
        self.valores[-1, 1:6] = [5004, 5004, 5004, 5003, 5050]
        linha = self._ultima()
        self.assertEqual((linha.atribuicao, linha.R), ("neutra", .75))
        self.assertEqual((linha.P, linha.B), (0, 0))

    def test_ultimo_horario_e_reacao(self):
        self.valores[-1, 60:] = 5100
        linha = self._ultima()
        self.assertEqual(linha.choque.strftime("%H%M"), "1455")
        self.assertEqual(linha.decisao.strftime("%H%M"), "1515")
        self.assertEqual((linha.P, linha.B), (1, 1))

    def test_lacunas_ate_choque_ou_na_reacao(self):
        self.valores[-1, 4:] += 100
        frame, dias = _barras(self.valores, 595)
        for j in range(8):
            with self.subTest(j=j):
                linha = retencao(frame.drop(frame.index[-64 + j]), dias).iloc[-1]
                self.assertFalse(linha.disponivel)
                self.assertEqual(linha.motivo, "lacuna_wdo" if j <= 4 else "lacuna_reacao")
                self.assertEqual((linha.P, linha.B), (0, 0))
        self.assertTrue(retencao(frame.drop(frame.index[-56]), dias).iloc[-1].disponivel)

    def test_treino_e_por_horario_sem_filtro_pelo_resto_do_dia(self):
        self.valores[-1, 1:] += 10
        frame, dias = _barras(self.valores, 595)
        # Uma lacuna histórica às 10h05 não invalida o choque das 10h de hoje.
        linha = retencao(frame.drop(frame.index[2]), dias).iloc[-1]
        self.assertEqual((linha.n, linha.P, linha.B), (80, 1, 1))

    def test_interpolacao_e_janela_sem_busca_adicional(self):
        # Entre os 80 saltos de treino, 76 de um ponto e quatro de onze.
        self.valores[:4, 1:] += 10
        self.valores[-1, 1:] += 1
        self.assertAlmostEqual(self._ultima().p95, 1.5)
        valores = np.tile(5000. + np.arange(64), (145, 1))
        valores[-1, 1:] += 100
        frame, dias = _barras(valores, 595)
        frame = frame.drop(frame.index[24 * 64:65 * 64:64])
        linha = retencao(frame, dias).iloc[-1]
        self.assertEqual(linha.n, 79)
        self.assertFalse(linha.disponivel)
        self.assertEqual(linha.motivo, "treino_insuficiente")

    def test_causalidade_e_duplicatas(self):
        self.valores[-1, 5:] += 20
        frame, dias = _barras(np.vstack([self.valores, self.valores[0]]), 595)
        _causalidade(retencao, frame, dias, 80)
        for funcao in [retencao, persistencia]:
            with self.assertRaisesRegex(ValueError, "duplicado"):
                funcao(pd.concat([frame, frame.iloc[-1:]]), dias)


if __name__ == "__main__":
    unittest.main()
