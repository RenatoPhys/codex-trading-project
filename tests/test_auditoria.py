import numpy as np
import pandas as pd
import pytest

from barras.auditoria import limites, diagnostico, conferir_diario


def test_bootstrap_usa_mesmas_datas_com_resto_e_colunas_duplicadas():
    x = np.array([10., 0, 5, -3, -1, 8, 2])
    df = pd.DataFrame(dict(a=x, b=-x, c=x, caixa=0.0))
    res = limites(df, 3, 300, 11)
    starts = np.random.default_rng(11).integers(7, size=(300, 3))
    ix = (starts[:, :, None] + np.arange(3)).reshape(300, -1)[:, :7] % 7
    centered = x[ix].mean(axis=1) - x.mean()
    critical = np.quantile(abs(centered), .95)
    np.testing.assert_allclose(res.iloc[:3], [x.mean()-critical, -x.mean()-critical,
                                               x.mean()-critical])
    assert np.isnan(res.caixa)


def test_matriz_com_falha_nao_e_caixa():
    x = pd.DataFrame({"a": [1., 2., np.nan, 0.]})
    with pytest.raises(ValueError):
        limites(x, 2, 100, 0)
    with pytest.raises(ValueError):
        limites(x.fillna(0).set_axis([1, 1, 2, 3]), 2, 100, 0)


def test_estabilidade_inclui_caixa_e_zero_inicial():
    days = pd.date_range("2022-12-28", periods=25)
    matrix = pd.DataFrame({"p": [-2, -4, 6, 0, 5] + [0]*20, "caixa": 0}, index=days)
    out = diagnostico(matrix, replicas=100)
    assert out.loc["p", "media_dia"] == .2
    assert out.loc["p", "dd_diario"] == 6
    assert out.loc["p", "sem_10_melhores"] == -6
    assert out.loc["p", "sem_melhor_ano"] == 0
    assert np.isnan(out.loc["caixa", "li95_dia_b10"])


def test_estresse_e_conciliado_por_dia_com_livro():
    dates = pd.date_range("2025-01-01", periods=2)
    book = pd.DataFrame(dict(entrada=[dates[0]], liquido=[8.]))
    days = pd.DataFrame(dict(data=dates, operacoes=[1,0], liquido=[4.,0.], acumulado=[4.,4.]))
    conferir_diario(book, days, dates, 4)
    for field in ["liquido", "acumulado", "operacoes"]:
        bad = days.copy()
        bad.loc[0, field] -= 1
        with pytest.raises(ValueError):
            conferir_diario(book, bad, dates, 4)
    with pytest.raises(ValueError):
        conferir_diario(book, days.iloc[:1], dates, 4)


def test_auditoria_integrada_preserva_rodada_e_recusa_divergencias(tmp_path):
    from auditar_fabrica import audit
    from barras.auditoria import archive
    from barras.fabrica import evaluate, save
    from barras.lotes import Lotes

    index = pd.DatetimeIndex([t for y in (2022, 2023) for day in pd.bdate_range(f"{y}-02-01", periods=22)
                             for t in pd.date_range(day + pd.Timedelta(hours=10), periods=6, freq="5min")])
    close = np.tile([100000,100000,100010,100015,100055,100055], 44) + np.repeat(np.arange(44)*55,6)
    prices = pd.DataFrame({k: close for k in ["open","high","low","close"]}, index=index.rename("time"))
    plan = dict(inicio="2022-01-01", fim="2023-12-31", primeiro_teste=2023, horas=[10],
                min_operacoes=1, execucao="abertura", limites=[1], extras=[2.15,4,6],
                stops=[20], alvos=[35], estrategias={"rompimento":{"window":[2]}})
    engine = Lotes(prices)
    tables = evaluate(engine, plan, [2023])
    folder, out, source = tmp_path/"h14_a", tmp_path/"audit", tmp_path/"WIN@N_t5.parquet"
    prices.reset_index().to_parquet(source, index=False)
    save(folder, plan, tables, source, engine.bars)
    audit([folder], tmp_path, True, out)
    assert pd.read_csv(out/"diagnostico.csv").operacoes.item() > 0
    assert len(pd.read_csv(out/"diagnostico_execucao.csv")) == 12
    with pytest.raises(FileExistsError):
        audit([folder], tmp_path, True, out)
    with pytest.raises(ValueError, match="Hash"):
        archive(folder, {"WIN": engine.bars + 5})
    tables["treino"].assign(escolhida=False).to_csv(folder/"treino.csv", index=False)
    with pytest.raises(ValueError, match="Seleção"):
        archive(folder)
