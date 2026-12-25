"""Testes de seleção da fonte e de integridade do extrator H43."""
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import pandas as pd

from lab_intraday.extrair import combinar, consultar_sqlite, reservar, validar


def barras(preco=1., inicio="2022-01-03 10:30:00"):
    return pd.DataFrame(dict(time=pd.date_range(inicio, periods=6, freq="5min"),
                             open=preco, close=preco, volume=5, tick_volume=2,
                             sem_previa=False))


class ExtratorTest(unittest.TestCase):
    def test_sem_emenda(self):
        sql, rico = barras(), barras(2.)
        f = combinar(sql.drop(2), rico)
        self.assertEqual(len(f), 5)
        self.assertTrue(f.fonte.eq("SQLite").all())
        self.assertTrue(f.open.eq(1.).all())

    def test_primeira_barra_congela_fonte(self):
        sql, rico = barras().drop(0), barras(2.)
        f = combinar(sql, rico)
        self.assertTrue(f.fonte.eq("Rico-DEMO").all())
        pd.testing.assert_frame_equal(f.iloc[:-1], combinar(sql.iloc[:-1], rico.iloc[:-1]))
        pd.testing.assert_frame_equal(f, combinar(sql.iloc[0:0], rico))

    def test_horarios_e_precos(self):
        a = barras()
        with self.assertRaises(ValueError):
            combinar(pd.concat([a, a.iloc[:1]]), a)
        for valor in [0, np.nan, np.inf, -1]:
            with self.assertRaises(ValueError):
                validar(a.assign(close=valor))
        for relogio in [a.time.dt.tz_localize("UTC"), a.time + pd.Timedelta(seconds=1)]:
            with self.assertRaises(ValueError):
                validar(a.assign(time=relogio))

    def test_sqlite_repeticao_identica_e_conflito(self):
        c = sqlite3.connect(":memory:")
        self.addCleanup(c.close)
        c.execute("CREATE TABLE ABCD3_t5(time timestamp,open real,close real,volume int,tick_volume int)")
        for valor in [1., 1.]:
            c.execute("INSERT INTO ABCD3_t5 VALUES('2021-10-01 10:30:00',?,1,2,2)", (valor,))
        f, meta = consultar_sqlite(c, "ABCD3")
        self.assertEqual(meta["linhas_brutas"], 2)
        self.assertEqual(meta["repetidas_janela"], 1)
        self.assertTrue(f.sem_previa.all())
        c.execute("INSERT INTO ABCD3_t5 VALUES('2021-10-01 10:20:00',1,1,2,2)")
        c.execute("INSERT INTO ABCD3_t5 VALUES('2021-10-01 10:30:00',1,3,2,2)")
        f, meta = consultar_sqlite(c, "ABCD3")
        self.assertFalse(f.sem_previa.any())
        with self.assertRaises(ValueError):
            validar(f)

    def test_preservar_existente(self):
        with TemporaryDirectory() as tmp:
            arq = Path(tmp) / "dados.parquet"
            saida = Path(tmp) / "resultado"
            arq.write_bytes(b"intacto")
            with self.assertRaises(FileExistsError):
                reservar(arq, saida)
            self.assertFalse(saida.exists())
            self.assertEqual(arq.read_bytes(), b"intacto")
            saida.mkdir()
            with self.assertRaises(FileExistsError):
                reservar(arq.with_name("outro.parquet"), saida)


if __name__ == "__main__":
    unittest.main()
