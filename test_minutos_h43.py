"""Testes do painel condicional de H43 em M1."""
import io
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from lab_intraday.minutos_h43 import (
    _aberturas_b3, _conferir, _reconciliar, _trecho, executar, preparar, resumir)


class Minutos(unittest.TestCase):
    def setUp(self):
        self.dias = pd.bdate_range("2025-06-30", periods=5, name="data")
        idx = self.dias.repeat(45) + pd.to_timedelta(np.tile(np.arange(661, 706), 5), unit="min")
        self.serie = pd.DataFrame({"open": 100000 + 5 * np.tile(np.arange(1, 46), 5)}, index=idx)
        self.aud = pd.DataFrame(dict(contrato="WIN@N", fonte_minuto="M1", motivo_fonte="ok"),
                                index=self.dias)
        self.sinais = pd.DataFrame(dict(
            P=[1, -1, 0, 1, 0], B=[-1, -1, 0, 1, 0], disponivel=[True] * 4 + [False],
            indeterminada=False, motivo="exemplo", decisao=self.dias + pd.Timedelta(hours=11),
            P_6=[24, -36, 0, 24, 0], B_6=[-36, -36, 0, 24, 0]), index=self.dias)

    def test_mesmo_painel_e_decomposicao(self):
        longo, x = _conferir(self.serie, self.serie, self.aud)
        d, c = executar(self.sinais, x, longo, "operacional")
        self.assertEqual(c.incluido.sum(), 4)
        self.assertEqual(len(d), 120)
        self.assertTrue(d.loc[~d.ordem, "entrada"].isna().all())
        self.assertTrue(d.loc[~d.ordem, "custo"].eq(0).all())
        self.assertTrue(d.loc[~d.inversao, "excesso"].eq(0).all())
        self.assertEqual(d.entrada.dropna().dt.strftime("%H:%M").min(), "11:01")
        self.assertEqual(d.saida.dropna().dt.strftime("%H:%M").max(), "11:45")
        r = resumir(d)
        self.assertTrue(r.operacoes.eq(3).all())
        self.assertTrue(r.query('regra == "30min"').P_6.eq(12).all())
        f = r.query('regra == "fixa_1135" and atraso == 10').iloc[0]
        self.assertEqual((f.P_6, f.entrada_P, f.saida_P, f.excesso), (7, -5, 0, 50))

    def test_uma_lacuna_ou_ancora_divergente_exclui_todos_os_horarios(self):
        b = self.serie.drop(self.serie.index[21])
        m5 = self.serie.copy()
        m5.iloc[45 + 39] += 5
        longo, x = _conferir(b, m5, self.aud)
        d, c = executar(self.sinais, x, longo, "teste")
        self.assertEqual(c.iloc[0].estado_painel, "caminho_incompleto")
        self.assertEqual(c.iloc[1].m5_iguais, 3)
        self.assertFalse(d.data.isin(self.dias[:2]).any())
        self.assertTrue(resumir(d).operacoes.eq(1).all())

    def test_referencia_nao_reconciliada_e_duplicatas(self):
        with self.assertRaisesRegex(ValueError, "duplicado"):
            _conferir(pd.concat([self.serie, self.serie]), self.serie, self.aud)
        longo, x = _conferir(self.serie, self.serie, self.aud)
        self.sinais.loc[self.dias[0], "P_6"] += 1
        with self.assertRaisesRegex(ValueError, "referência"):
            executar(self.sinais, x, longo, "teste")

    def test_duas_referencias_arquivadas(self):
        longo, x = _conferir(self.serie, self.serie, self.aud)
        d, _ = executar(self.sinais, x, longo, "teste")
        with tempfile.TemporaryDirectory() as pasta:
            arq = Path(pasta) / "s_5.csv"
            for atraso in [5, 10]:
                s = self.sinais.assign(preco_entrada=100000 + 5 * atraso,
                                       preco_saida=100000 + 5 * (atraso + 30))
                s.to_csv(Path(pasta) / f"s_{atraso}.csv")
            conferido, hashes = _reconciliar(arq, "teste", self.sinais, x, d)
            self.assertEqual(len(hashes), 2)
            self.assertEqual(conferido.atraso.tolist(), [5, 10])
            self.assertEqual(conferido.P_M5.tolist(), [12, 12])

    def test_ordem_da_fita_e_cancelamento(self):
        raw = (
            "DataReferencia;CodigoInstrumento;AcaoAtualizacao;PrecoNegocio;QuantidadeNegociada;"
            "HoraFechamento;CodigoIdentificadorNegocio;TipoSessaoPregao;DataNegocio;A;B\n"
            "2025-07-02;WINQ25;0;120000,000;2;110100000;10;1;2025-07-01;1;2\n"
            "2025-07-02;WINQ25;0;120005,000;2;110100000;11;1;2025-07-02;1;2\n"
            "2025-07-02;WINQ25;0;120015,000;2;110100000;12;1;2025-07-02;1;2\n"
            "2025-07-02;WINQ25;0;120010,000;2;110100000;13;1;2025-07-02;1;2\n"
            "2025-07-02;WINQ25;2;120005,000;2;110200005;11;1;2025-07-02;1;2\n"
            "2025-07-02;WINQ25;0;120020,000;2;114559999;14;1;2025-07-02;1;2\n"
            "2025-07-02;WINQ25;0;120000,000;2;114600000;15;1;2025-07-02;1;2\n")
        dia = pd.Timestamp("2025-07-02")
        t = _trecho(io.BytesIO(raw.encode()), dia)
        x = _aberturas_b3(t, dia, "WINQ25", [11])
        self.assertEqual(x.index.strftime("%H:%M").tolist(), ["11:01", "11:45"])
        self.assertEqual(x.open.tolist(), [120015, 120020])
        self.assertEqual(x.sem_cancelar.tolist(), [120005, 120020])
        self.assertEqual(x.atraso_ms.tolist(), [0, 59999])
        duplicada = _trecho(io.BytesIO(raw.replace("000;13;", "000;12;").encode()), dia)
        with self.assertRaisesRegex(ValueError, "identificador"):
            _aberturas_b3(duplicada, dia, "WINQ25", [11])

    def test_pasta_existente(self):
        with tempfile.TemporaryDirectory() as pasta:
            with self.assertRaises(FileExistsError):
                preparar(Path(pasta), Path(pasta), 1)


if __name__ == "__main__":
    unittest.main()
