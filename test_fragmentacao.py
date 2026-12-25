import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import pyarrow as pa

from lab_intraday.fragmentacao import _do_pregao, _grade, _lados, _prefixo, auditar, negocios, vencimento


def exemplo(tamanho=64):
    dias = pd.bdate_range("2024-01-02", periods=tamanho)
    grade = _grade(dias, 870, 15)
    rng = np.random.default_rng(6124)
    preco = 120000 + 5 * rng.integers(-30, 31, len(grade))
    w = pd.DataFrame(dict(open=120000, close=preco,
                          high=np.maximum(preco, 120000) + 5 * rng.integers(20, size=len(grade)),
                          low=np.minimum(preco, 120000) - 5 * rng.integers(20, size=len(grade)),
                          volume=rng.integers(1000, 2001, len(grade))), index=grade)
    f = w.rename(columns={"volume": "quantidade"}).assign(
        fonte="B3", contrato="WING24", compativel=True, negocios=rng.integers(50, 701, len(grade)))
    return w, dias, f


class TestFita(unittest.TestCase):
    def test_lacuna_win_com_zip(self):
        w, d, f = exemplo(1)
        w = w.iloc[1:]
        self.assertEqual(negocios(w, d, f)[0].motivo.iloc[0], "win_incompleto")
        self.assertTrue(np.isnan(_abertura_win(w, f.index[0])))

    def test_39_40_e_calendario(self):
        w, d, f = exemplo()
        s, placebo, t, c = negocios(w, d, f)
        self.assertEqual(s.treino.iloc[39:41].tolist(), [39, 40])
        self.assertFalse(s.disponivel.iloc[39])
        self.assertTrue(s.disponivel.iloc[40])
        self.assertFalse(placebo.disponivel.iloc[40])
        self.assertTrue(placebo.disponivel.iloc[41])
        self.assertTrue(t.z.dropna().abs().le(3).all())
        self.assertEqual(c.dias.sum(), len(d))
        f.loc[f.index.normalize().isin(d[2:23]), "compativel"] = False
        s, *_ = negocios(w, d, f)
        self.assertEqual(s.treino.iloc[62], 39)
        self.assertFalse(s.disponivel.iloc[62])
        self.assertTrue(s.disponivel.iloc[63])

    def test_residuos_e_placebo(self):
        w, d, f = exemplo()
        s, placebo, t, _ = negocios(w, d, f)
        j = 49
        a = t.loc[t.time.dt.strftime("%H:%M").eq("14:35")]
        x = np.column_stack([np.ones(len(d)), np.log(a.Q), np.log1p(a.A), np.log1p(abs(a.r))])
        y = np.log(a.N).to_numpy()
        b = np.linalg.lstsq(x[:j], y[:j], rcond=None)[0]
        z = (y[j] - x[j] @ b) / np.sqrt(np.sum((y[:j] - x[:j] @ b)**2) / (j - 4))
        self.assertAlmostEqual(z, a.z_bruto.iloc[j])
        r = t.r.to_numpy().reshape(-1, 6)
        z = t.z.to_numpy().reshape(-1, 6)
        self.assertAlmostEqual(s.S.iloc[j], r[j] @ z[j] / np.linalg.norm(r[j]))
        self.assertAlmostEqual(placebo.S.iloc[j], r[j] @ z[j-1] / np.linalg.norm(r[j]))

    def test_rejeitar_contagem_invalida(self):
        for campo, valor in [("negocios", 0), ("negocios", -1), ("negocios", 5000),
                             ("quantidade", 0.01), ("negocios", 1.5), ("quantidade", np.inf)]:
            with self.subTest(campo=campo, valor=valor):
                w, d, f = exemplo(1)
                f[campo] = f[campo].astype(float)
                f.loc[f.index[3], campo] = valor
                s, *_ = negocios(w, d, f)
                self.assertEqual(s.motivo.iloc[0], "contagem_invalida")

    def test_fonte_contrato_reconciliacao(self):
        for campo, valor, motivo in [("fonte", "MT5", "fontes_misturadas"),
                                     ("contrato", "WINM24", "troca_vencimento"),
                                     ("contrato", "WIN@N", "sem_vencimento"),
                                     ("open", 20, "ohlc_divergente"),
                                     ("quantidade", 2050, "volume_divergente"),
                                     ("compativel", False, "incompativel")]:
            with self.subTest(campo=campo):
                w, d, f = exemplo(1)
                f.loc[f.index[0], campo] = valor
                s, *_ = negocios(w, d, f)
                self.assertEqual(s.motivo.iloc[0], motivo)

    def test_cortes_e_norma_zero(self):
        p, b = _lados(np.array([-1, -0.99, 1, 0.99, 2, np.nan]), np.array([4, 4, -3, 4, 0, 4]))
        self.assertEqual(p.tolist(), [-1, 0, 1, 0, 0, 0])
        self.assertEqual(b.tolist(), [1, 0, -1, 0, 0, 0])
        w, d, f = exemplo()
        for matriz in [w, f]:
            matriz.loc[matriz.index.normalize() == d[-1], "close"] = 120000
        s, *_ = negocios(w, d, f)
        self.assertEqual(s.motivo.iloc[-1], "soma_quadratica_zero")
        self.assertEqual(s.P.iloc[-1], 0)
        self.assertEqual(s.B.iloc[-1], 0)

    def test_prefixo_decisao_e_rolagem_futura(self):
        w, d, f = exemplo()
        corte = d[-2] + pd.Timedelta(hours=15)
        s0, p0, *_ = negocios(w, d[:-1], f)
        s1, p1, *_ = negocios(w[w.index < corte], d[:-1], f[f.index < corte])
        f.loc[f.index >= corte, "contrato"] = "WINJ24"
        w.loc[w.index >= corte, "close"] += 2000
        s2, p2, *_ = negocios(w, d, f)
        for a, b, c in [(s0, s1, s2), (p0, p1, p2)]:
            pd.testing.assert_frame_equal(a, b)
            pd.testing.assert_frame_equal(a, c.iloc[:-1])
        self.assertFalse(vencimento(w, d, f).ok_5.iloc[-2])
        self.assertEqual(vencimento(w, d, f).rolagem.iloc[-1], 1)

    def test_posteriores_nao_filtram_janela(self):
        w, d, f = exemplo(1)
        f = f.drop(f.index[-1])
        v = vencimento(w, d, f)
        self.assertTrue(v.ok_5.iloc[0])
        self.assertFalse(v.ok_10.iloc[0])
        self.assertTrue(negocios(w, d, f)[0].janela.iloc[0])

    def test_duplicatas_e_diretorio(self):
        w, d, f = exemplo(1)
        with self.assertRaisesRegex(ValueError, "duplicado"):
            negocios(w, d, pd.concat([f, f.iloc[:1]]))
        with TemporaryDirectory() as pasta:
            arq = Path(pasta)/"WIN_m5.csv"
            arq.write_text("preservar")
            with self.assertRaises(FileExistsError):
                auditar(pasta)
            self.assertEqual(arq.read_text(), "preservar")

    def test_id_reutilizado_entre_datas(self):
        dia = pd.Timestamp("2025-11-05")
        t = pa.table(dict(DataNegocio=[(dia-pd.Timedelta(days=1)).date(), dia.date()],
                          CodigoIdentificadorNegocio=[44827640, 44827640]))
        limpo, removidos = _do_pregao(t, dia)
        self.assertEqual(removidos, 1)
        self.assertEqual(limpo.to_pydict()["DataNegocio"], [dia.date()])

    def test_cancelamento_posterior(self):
        def gerar(hora, corte):
            return _prefixo(pd.Timestamp("2025-11-05"), "WINZ25", np.array([143000000, 143500000, hora]),
                            np.array([12, 13, 12]), np.array([0, 0, 2]), np.array([100, 105, 100]),
                            np.array([1, 2, 1]), 143000000, corte)
        antes = gerar(150000000, 150000000)
        pd.testing.assert_frame_equal(antes, gerar(163012000, 150000000))
        self.assertEqual(len(antes), 2)
        self.assertEqual(len(gerar(145959999, 150000000)), 1)
        self.assertEqual(len(gerar(150000000, 154500000)), 1)


def _abertura_win(w, hora):
    return w.open.get(hora, np.nan)


def auditar_recorte(entrada, destino):
    """Auditoria opcional dos arquivos privados, independente dos testes sintéticos."""
    import hashlib
    import json
    import zipfile
    import pyarrow.csv as pcsv
    from barras.volume import ler, calendario
    from lab_intraday.fragmentacao import ZIPS, ORIGEM

    base, out = Path(entrada), Path(destino)
    out.mkdir(exist_ok=False, parents=True)
    d = calendario()
    w = ler("WIN")
    fita = pd.read_csv(base/"WIN_15h.csv", parse_dates=["time"]).set_index("time")
    inventario = pd.read_csv(base/"inventario.csv", parse_dates=["dia"]).set_index("dia")
    s, p, t, _ = negocios(w, d, fita)
    vetores = []
    for nome, arquivo in [("original", ORIGEM/"reconciliacao"/"WIN_m5.csv"),
                          ("final", base/"WIN_m5.csv"), ("prefixo", base/"WIN_15h.csv")]:
        a, b, _, _ = negocios(w, d, arquivo)
        vetores.append(a[["P", "B", "motivo", "janela", "S"]].add_suffix("_" + nome))
        if nome == "prefixo":
            pd.testing.assert_frame_equal(s, a)
            pd.testing.assert_frame_equal(p, b)
    pd.concat(vetores, axis=1).to_csv(out/"versoes_sinais.csv")
    datas = pd.to_datetime(["2024-08-05", "2025-11-05", "2026-03-13", "2026-08-05",
                            "2026-10-14", "2026-12-21"])
    amostra = d[s.P.ne(0)][[0, -1]].union(datas)
    conf, verificacoes = [], []
    for dia in amostra:
        # Verificar corte em fechamento e alterações futuras nas duas entradas.
        limite = dia + pd.Timedelta(hours=15)
        cal = d[d <= dia]
        sx, px, *_ = negocios(w[w.index < limite], cal, fita[fita.index < limite])
        wx, fx = w.copy(), fita.copy()
        wx.loc[wx.index >= limite, "close"] += 1500
        fx.loc[fx.index >= limite, "negocios"] = 1
        sy, py, *_ = negocios(wx, cal, fx)
        for padrao, corte, mudanca in [(s, sx, sy), (p, px, py)]:
            pd.testing.assert_frame_equal(padrao.loc[cal], corte)
            pd.testing.assert_frame_equal(corte, mudanca)
        # Reconstrução independente do ZIP. Separar antes de retirar pares com evento 2.
        inv = inventario.loc[dia]
        arq = ZIPS/inv.arquivo
        assert hashlib.sha256(arq.read_bytes()).hexdigest() == inv.sha256
        with zipfile.ZipFile(arq) as z:
            arquivo, = z.namelist()
            tab = pcsv.read_csv(pa.BufferReader(z.read(arquivo)),
                                read_options=pcsv.ReadOptions(use_threads=False),
                                parse_options=pcsv.ParseOptions(delimiter=";"),
                                convert_options=pcsv.ConvertOptions(decimal_point=",",
                                    include_columns=["DataNegocio", "HoraFechamento", "AcaoAtualizacao",
                                                     "CodigoIdentificadorNegocio", "PrecoNegocio",
                                                     "QuantidadeNegociada", "CodigoInstrumento"],
                                    auto_dict_encode=True))
        assert tab["CodigoInstrumento"].unique().to_pylist() == [inv.contrato]
        dia_ok = pa.compute.equal(tab["DataNegocio"], dia.date()).to_numpy(zero_copy_only=False)
        h, acao, ids, preco, q = (tab[c].to_numpy() for c in
                                   ["HoraFechamento", "AcaoAtualizacao", "CodigoIdentificadorNegocio",
                                    "PrecoNegocio", "QuantidadeNegociada"])
        assert np.all(h[1:] >= h[:-1])
        for ini, fim in [(143000000, 150000000), (150000000, 154500000)]:
            cancelados = ids[dia_ok & (h < fim) & (acao == 2)]
            bloco = dia_ok & (h >= ini) & (h < fim) & (acao == 0)
            if len(cancelados):
                bloco &= ~np.isin(ids, cancelados)
            minutos = (h[bloco] // 10000000) * 60 + (h[bloco] // 100000 % 100)
            a = pd.DataFrame(dict(preco=preco[bloco], q=q[bloco], abertura=minutos//5*5))
            for m, g in a.groupby("abertura", sort=False):
                hora = dia + pd.Timedelta(minutes=int(m))
                medido = [g.preco.iloc[0], g.preco.max(), g.preco.min(), g.preco.iloc[-1], g.q.sum(), len(g)]
                campos = ["open", "high", "low", "close", "quantidade", "negocios"]
                assert medido == fita.loc[hora, campos].tolist(), (hora, medido)
                assert inv.contrato == fita.at[hora, "contrato"]
                conf.append(dict(time=hora, contrato=inv.contrato, **dict(zip(campos, medido)),
                                 sha256=inv.sha256, abertura_WIN=_abertura_win(w, hora),
                                 compativel=fita.at[hora, "compativel"]))
        del tab, h, acao, ids, preco, q
        verificacoes.append(dict(data=dia, P=s.at[dia, "P"], B=s.at[dia, "B"],
                                  motivo=s.at[dia, "motivo"], corte=limite,
                                  prefixo_igual=True, alteracao_futura_igual=True))
        print("Fita conferida", dia.date(), flush=True)
    pd.DataFrame(conf).to_csv(out/"zip_vs_derivado.csv", index=False)
    pd.DataFrame(verificacoes).to_csv(out/"causalidade.csv", index=False)
    # Solução independente pelas equações normais em todas as datas de decisão.
    v = t.set_index("time")
    er = []
    for i in np.flatnonzero(s.disponivel):
        recorte = s.iloc[max(0, i-60):i]
        treino = recorte.index[recorte.janela]
        parcelas = []
        for minuto in range(870, 900, 5):
            dt = pd.Timedelta(minutes=minuto)
            g = v.loc[treino.append(d[i:i+1])+dt]
            x = np.column_stack([np.ones(len(g)), np.log(g.Q), np.log1p(g.A), np.log1p(g.r.abs())])
            y = np.log(g.N.to_numpy())
            a, b = x[:-1], y[:-1]
            beta = np.linalg.solve(a.T @ a, a.T @ b)
            escala = np.sqrt(np.sum((b-a@beta)**2)/(len(b)-4))
            z = np.clip((y[-1] - x[-1] @ beta)/escala, -3, 3)
            parcelas.append(z * g.r.iloc[-1])
        valor = sum(parcelas)/s.norma.iloc[i]
        assert np.isclose(valor, s.S.iloc[i], atol=1e-8, rtol=0)
        lado = int(np.sign(valor)) if abs(valor) >= 1 and s.D.iloc[i] != 0 else 0
        assert lado == s.P.iloc[i]
        er.append(dict(data=d[i], treino=len(treino), S=valor, S_original=s.S.iloc[i],
                       P=lado, erro=abs(valor-s.S.iloc[i])))
    pd.DataFrame(er).to_csv(out/"sinais_ols.csv", index=False)
    meta = dict(amostras=len(amostra), barras=len(conf), decisoes=len(er),
                erro_maximo=max(x["erro"] for x in er),
                reproducao=f"""python -c "from test_fragmentacao import auditar_recorte; auditar_recorte('{base.as_posix()}', '{out.as_posix()}')" """)
    (out/"manifesto.json").write_text(json.dumps(meta, indent=2), encoding="utf8")


if __name__ == "__main__":
    unittest.main()
