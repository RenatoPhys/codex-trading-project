"""Verificações dos contrastes sem recorrer ao histórico."""

import numpy as np
import pandas as pd
import pytest

from barras.contrastes_volume import contrastes


def _exemplo(p, b):
    dias = pd.bdate_range("2022-01-03", periods=len(p))
    sinais = pd.DataFrame(dict(status="valido", candidata=p, controle=b), index=dias)
    livro = pd.DataFrame(index=dias)
    for tipo, col in [("P", "candidata"), ("B", "controle")]:
        livro["bruto_"+tipo] = sinais[col] * np.arange(10, len(p)*10+1, 10)
        livro[tipo] = livro["bruto_"+tipo] - sinais[col].abs()*6
    livro["delta"] = livro.P - livro.B
    return sinais, livro


def test_v2_tercis_so_no_treino_com_empates_e_vazios(tmp_path):
    treino = pd.DataFrame(dict(status="valido", controle=[-1, 1, 1, -1, 0], candidata=0,
                               D=[-1, 2, 3, -4, 999], K=[.1, .2, .3, .4, .99]),
                         index=pd.bdate_range("2021-11-15", periods=5))
    t, d = _exemplo([0, 1, 1, 0], [-1, 1, 1, 0])
    t["D"], t["K"] = [-2, 999, 99, 0], [.3, .3, .3, np.nan]
    d.iloc[2] = np.nan
    contrastes(tmp_path, {"V2": pd.concat([treino, t])}, {"V2": d})
    cortes = pd.read_csv(tmp_path / "v2_tercis.csv")
    assert cortes.n_treino.eq(4).all()
    assert cortes.corte_1_3.tolist() == pytest.approx([2, .2])
    celulas = pd.read_csv(tmp_path / "v2_celulas.csv")
    assert len(celulas) == 36 and celulas.pregoes.sum() == 2
    x = celulas.loc[(celulas.pregoes > 0) & (celulas.grupo == "descartados")].iloc[0]
    assert x.tercil_abs_D == 1 and x.tercil_K == 2
    assert x.bruto_evitado == 10 and x.custos_poupados == 6 and x.delta == 16
    assert pd.read_csv(tmp_path / "v2_atribuicao.csv").iloc[0].delta == 16


def test_v2_sem_treino(tmp_path):
    t, d = _exemplo([0], [1])
    t["D"], t["K"] = 7., .3
    contrastes(tmp_path, {"V2": t}, {"V2": d})
    assert pd.read_csv(tmp_path / "v2_tercis.csv").corte_1_3.isna().all()
    assert pd.read_csv(tmp_path / "v2_celulas.csv").tercil_abs_D.eq("sem_treino").all()


def test_v3_distancia_e_mudancas(tmp_path):
    t, d = _exemplo([1, 1, 0, 1, 0], [1, -1, 1, 0, 0])
    t["A"], t["A0"] = 100000, [100005, 99990, 99995, 99985, 100000]
    t["distancia_ticks"] = (t.A-t.A0).abs()/5
    contrastes(tmp_path, {"V3": t}, {"V3": d})
    x = pd.read_csv(tmp_path / "v3_ancoras.csv", index_col="grupo")
    assert x.loc["troca_lado", "delta"] == 40
    assert x.loc["mudancas", "pregoes"] == 3
    assert x.loc["mudancas", "distancia_media_ticks"] == 2
    assert x.loc["todos", "delta"] == x.loc["mudancas", "delta"]


@pytest.mark.parametrize("com_rolagem", [True, False])
def test_v4_placebo_mesmas_datas_e_rolagem(tmp_path, com_rolagem):
    t, d = _exemplo([-1, 1, 0, 1], [1, 1, 0, -1])
    t["lider"] = ["WIN", "WDO", "WIN", "WDO"]
    t["A_WIN"], t["A_WDO"] = [2, 1, 2, 1], [1, 2, 1, 2]
    t["placebo"] = [np.nan, -1, 0, -1]
    d["placebo_liquido"] = [np.nan, -26, 0, np.nan]
    r = pd.DataFrame(dict(WIN=[True, False, None, False], WDO=False), index=t.index)
    contrastes(tmp_path, {"V4": t}, {"V4": d}, r if com_rolagem else None)
    x = pd.read_csv(tmp_path / "v4_placebo.csv").iloc[0]
    assert x.pregoes == 2 and x.sem_placebo == 2
    assert x.P == 14 and x.delta == 0
    assert x.delta_placebo == -40 and x.ganho_sobre_placebo == 40
    l = pd.read_csv(tmp_path / "v4_lider.csv")
    assert l.pregoes.sum() == 3 and l.delta.sum() == 60
    g = pd.read_csv(tmp_path / "v4_rolagem.csv")
    assert g.loc[g.rolagem_WIN.eq("desconhecida"), "pregoes"].sum() == (1 if com_rolagem else 4)
    assert pd.read_csv(tmp_path / "v4_dispersao.csv").pregoes.sum() == 14


def test_v5_cobertura_e_grupos(tmp_path):
    t, d = _exemplo([1, 0, 0, 1], [1, 1, 0, 1])
    t["total"], t["n"], t["fracao"] = [100, 200, 300, 400], [10, 40, 50, 60], [1, .96, .95, .9]
    t.loc[t.index[-1], "status"] = "lado_insuficiente"
    contrastes(tmp_path, {"V5": t}, {"V5": d})
    x = pd.read_csv(tmp_path / "v5_grupos.csv", index_col="grupo")
    assert x.loc["descartados", "contratos"] == 200 and x.loc["descartados", "negocios"] == 40
    y = pd.read_csv(tmp_path / "v5_cobertura.csv").iloc[0]
    assert y.calendario == 4 and y.cobertura_95 == y.pares == 3
    assert y.contratos_pares == 600


def test_v5_indisponivel(tmp_path):
    t, d = _exemplo([0], [0])
    t["status"] = "negocios_ausentes"
    contrastes(tmp_path, {"V5": t}, {"V5": d})
    assert not list(tmp_path.glob("*.csv"))
