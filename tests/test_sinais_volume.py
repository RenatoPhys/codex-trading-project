"""Cenários sintéticos do guia. Não leem o acervo de pesquisa."""

import numpy as np
import pandas as pd
import pytest

from barras.sinais_volume import (
    JANELAS, decisoes, v1_faixa, v2_recuos, v3_ancora, v4_lider, v5_agressao,
)


def test_apendice():
    c = np.array([5000.5, 5001, 4999.5, 4999, 4999.5, 4999.5])
    u = [3, 3, 1, 1, 1, 1]
    assert v1_faixa(4990, 5000, c, u) == (1, -1)
    assert v1_faixa(4990, 5000, c, [1, 1, 3, 3, 1, 1]) == (-1, -1)
    assert v1_faixa(4990, 5000, 9990-c, u) == (-1, 1)
    assert v1_faixa(4990, 5000, [4999]*6, u) == (0, 0)
    assert v1_faixa(4990, 5000, [4989, 5001]+[4999]*4, u) == (0, 0)
    d = np.array([1., 1., -1.] * 4)
    assert v2_recuos(5000, 5000+d.cumsum(), 2+d, 3) == (1, 1)
    assert v2_recuos(5000, 5000+d.cumsum(), 2-d, 3) == (0, 1)
    p = [100050]*12 + [99950]*12
    assert v3_ancora(p, [3]*12+[1]*12, [1]*12+[3]*12, 100000) == (1, -1)
    assert v4_lider([100, 5], [150, 3], [2]*6, [1]*6) == (1, -1)
    assert v5_agressao(.6, 30, .4, 50) == (-1, -1)
    assert v5_agressao(-.6, 30, .4, 50) == (0, -1)


def test_toques_empates_e_limites():
    c = [0.5, 1, 1.5, 1.5, 1.5, 0]
    assert v1_faixa(0, 1, c, [1]*6) == (-1, -1)
    assert v1_faixa(0, 1, c[::-1], [1]*6) == (-1, -1)
    assert v1_faixa(0, 1, c[3:]+c[:3], [1]*6) == (1, 1)
    assert v1_faixa(0, 0, c, [1]*6) == (0, 0)
    assert v1_faixa(0, 1, [2]*6, [1]*6) == (0, 0)
    assert v1_faixa(0, 1, [2]+[1]*5, [5+1e-13]+[1]*5) == (-1, -1)
    d = np.array([1, 0, 1, -1] * 3)
    assert v2_recuos(0, d.cumsum(), [1, 200, 1, 1]*3, 3) == (0, 1)
    assert v2_recuos(0, d.cumsum(), 2+d, 3.1) == (0, 0)
    assert v2_recuos(0, np.arange(12), [1]*12, 0) == (0, 0)
    assert v3_ancora([10+1e-10]*24, [2]*24, [1]*24, 10) == (0, 0)
    assert v3_ancora(range(24), np.arange(1, 25)*7, np.arange(1, 25), 14) == (1, 1)
    assert v4_lider([-5, -5], [1, 1], [1]*6, [1+1e-14]*6) == (-1, -1)
    assert v4_lider([5, -5], [1, 1], [2]*6, [1]*6) == (0, 0)
    assert v5_agressao(-.3, -10, .3, 10) == (1, 1)
    assert v5_agressao(.4, 0, .3, 10) == (0, 0)
    with pytest.raises(ValueError):
        v1_faixa(0, 1, c, [1]*5+[0])
    with pytest.raises(ValueError):
        v3_ancora(range(23), [1]*24, [1]*24, 14)
    with pytest.raises(ValueError):
        v4_lider([5, 5], [1, 0], [1]*6, [1]*6)
    with pytest.raises(ValueError):
        v5_agressao(1.1, -10, .3, 10)


@pytest.fixture
def dados():
    dias = pd.bdate_range("2020-01-02", periods=64)
    minutos = np.arange(600, 910, 5)
    idx = dias.repeat(len(minutos)) + pd.to_timedelta(np.tile(minutos, len(dias)), unit="min")
    precos, volumes = {}, {}
    for ativo, base in [("WDO", 4995.), ("WIN", 100000.)]:
        m5 = pd.DataFrame(base, index=idx, columns=["open", "high", "low", "close"])
        v = pd.Series(100., index=idx)
        if ativo == "WDO":
            m5["low"], m5["high"] = 4990., 5002.
            m5.loc[m5.between_time("10:00", "10:55").index, "high"] = 5000.
            hist = m5.between_time("11:00", "11:25").index
            m5.loc[hist, "close"] = np.tile([5000.5, 5001, 4999.5, 4999, 4999.5, 4999.5], len(dias))
            v.loc[hist[60*6:61*6]] *= [3, 3, 1, 1, 1, 1]
            tarde = m5.between_time("14:00", "14:55").index
            d = np.array([1, 1, -1]*4)
            # Nas barras negativas o corpo do M5 tem sinal oposto à variação.
            m5.loc[tarde, "close"] = base + np.tile(d.cumsum(), len(dias))
            v.loc[tarde[60*12:61*12]] *= 2+d
        else:
            manha = m5.between_time("10:00", "11:55").index
            m5.loc[manha, "low"] = np.tile([base]*10+[base-150]*14, len(dias))
            m5.loc[manha, "high"] = np.tile([base+150]*10+[base]*14, len(dias))
            v.loc[manha[60*24:60*24+10]] *= 3
            fim = m5.between_time("14:25", "14:25").index
            m5.loc[fim, ["high", "close"]] = base+50
        m5.attrs["ativo"] = v.attrs["ativo"] = ativo
        precos[ativo], volumes[ativo] = m5, v
    negocios = pd.DataFrame(dict(compra=60., venda=40., total=100., n=50), index=dias)
    return precos, volumes, dias, negocios


@pytest.mark.parametrize("regra,par", [
    ("V1", (1, -1)), ("V2", (1, 1)), ("V3", (1, -1)), ("V4", (-1, 1)), ("V5", (-1, -1))
])
def test_relogio_prefixos_escala_e_futuro(dados, regra, par):
    precos, volumes, dias, negocios = dados
    ativo, _, fim = JANELAS[regra]
    ts = dias[60] + pd.Timedelta(minutes=fim-5)
    evento, t = decisoes(regra, *dados)
    assert evento.dtype == np.int8 and evento.index.equals(precos[ativo].index)
    assert t.index.equals(dias)
    assert t.status.iloc[:60].eq("aquecimento").all()
    assert t.candidata.iloc[:60].isna().all()
    assert t.status.iloc[60] == "valido"
    assert tuple(t[["candidata", "controle"]].iloc[60]) == par
    assert t.barra_sinal.iloc[60] == ts
    assert evento.loc[ts] == par[0]
    assert evento.loc[dias[60]:ts].abs().sum() == 1
    assert t.disponivel_em.iloc[60] == ts + pd.Timedelta(minutes=5)

    for corte in [ts - pd.Timedelta(minutes=5), ts]:
        barras = {k: v.loc[:corte] for k, v in precos.items()}
        qtd = {k: v.loc[:corte] for k, v in volumes.items()}
        e, p = decisoes(regra, barras, qtd, dias[:61], negocios.iloc[:61])
        pd.testing.assert_series_equal(evento.loc[:corte], e)
        if corte == ts:
            pd.testing.assert_frame_equal(t.iloc[:61], p)
        else:
            assert pd.isna(p.candidata.iloc[-1]) and pd.isna(p.controle.iloc[-1])

    volumes["WIN"] *= 7
    volumes["WDO"] *= 3
    negocios[["compra", "venda", "total"]] *= 2
    igual, _ = decisoes(regra, *dados)
    pd.testing.assert_series_equal(evento, igual)
    volumes["WIN"] /= 7
    volumes["WDO"] /= 3
    negocios[["compra", "venda", "total"]] /= 2
    for k in precos:
        precos[k].loc[precos[k].index > ts] *= 3
        volumes[k].loc[volumes[k].index > ts] *= 10
    negocios.loc[dias[61]:, "compra"] = 0
    novo, parcial = decisoes(regra, *dados)
    pd.testing.assert_series_equal(evento.loc[:ts], novo.loc[:ts])
    pd.testing.assert_frame_equal(t.iloc[:61], parcial.iloc[:61])


def test_diagnosticos(dados):
    _, v1 = decisoes("V1", *dados)
    assert v1.p.iloc[60] == .6 and v1.p0.iloc[60] == 1/3
    _, v2 = decisoes("V2", *dados)
    assert v2.D.iloc[60] == 4 and v2.K.iloc[60] == 1/12
    assert v2.u_favor.iloc[60] == 3 and v2.u_contra.iloc[60] == 1
    _, v3 = decisoes("V3", *dados)
    assert v3.A0.iloc[60] == v3.simples.iloc[60]
    assert v3.distancia_ticks.iloc[60] == pytest.approx((v3.A.iloc[60]-v3.A0.iloc[60])/5)
    _, v4 = decisoes("V4", *dados)
    assert v4.lider.iloc[60] == "WDO"
    assert v4.placebo.iloc[61] == -1 and v4.candidata.iloc[61] == 1


def test_historico_nao_salta_faltas(dados):
    precos, volumes, dias, negocios = dados
    v = volumes["WDO"]
    v.loc[dias[2:23] + pd.Timedelta(hours=11)] = np.nan
    _, t = decisoes("V1", *dados)
    assert t.min_obs_volume_WDO.iloc[61] == 39
    assert t.status.iloc[61] == "historico_volume_WDO"
    assert t.min_obs_volume_WDO.iloc[63] == 40
    assert t.status.iloc[63] == "valido"
    # Não comprimir o calendário se uma sessão inteira estiver ausente.
    precos["WIN"] = precos["WIN"].loc[precos["WIN"].index.normalize() != dias[60]]
    _, p = decisoes("V3", precos, volumes, dias, negocios)
    assert p.status.iloc[60] == "preco_incompleto_WIN"
    assert p.min_obs_volume_WIN.iloc[61] == 59


@pytest.mark.parametrize("valor,motivo", [
    (0, "volume_zero"), (-1, "volume_invalido"), (np.nan, "volume_ausente"),
    (np.inf, "volume_invalido")
])
def test_volume_invalido(dados, valor, motivo):
    _, volumes, dias, _ = dados
    volumes["WDO"].loc[dias[60] + pd.Timedelta(hours=11)] = valor
    _, t = decisoes("V1", *dados)
    assert t.status.iloc[60] == motivo + "_WDO"
    assert t.iloc[60][["candidata", "controle"]].isna().all()


def test_v4_referencia_ausente_e_placebo(dados):
    precos, _, dias, _ = dados
    precos["WDO"] = precos["WDO"].drop(dias[60] + pd.Timedelta(hours=14, minutes=15))
    evento, t = decisoes("V4", *dados)
    assert evento.index.equals(precos["WIN"].index)
    assert t.status.iloc[60] == "preco_incompleto_WDO"
    assert t.status.iloc[61] == "valido" and pd.isna(t.placebo.iloc[61])
    assert t.placebo.iloc[62] == 1
    precos["WIN"]["close"] = precos["WIN"].open
    _, t = decisoes("V4", *dados)
    assert t.status.iloc[61] == "mediana_zero_WIN"


def test_erros_de_indice_e_ativo(dados):
    precos, volumes, dias, _ = dados
    with pytest.raises(ValueError, match="duplicatas"):
        decisoes("V1", precos, volumes, dias.insert(1, dias[1]))
    with pytest.raises(ValueError, match="duplicatas"):
        decisoes("V1", precos, {"WDO": pd.concat([volumes["WDO"]]*2)}, dias)
    with pytest.raises(ValueError, match="Ativo"):
        decisoes("V4", precos, {"WDO": volumes["WIN"], "WIN": volumes["WDO"]}, dias)
    with pytest.raises(ValueError, match="Ativo"):
        decisoes("V4", {"WDO": precos["WIN"], "WIN": precos["WDO"]}, volumes, dias)


def test_v5_cobertura_pares_e_interpolacao(dados):
    precos, volumes, dias, negocios = dados
    negocios["compra"] = 50 + np.arange(len(dias)) % 50
    negocios["venda"] = 100 - negocios.compra
    negocios.loc[dias[20:40], "total"] = 120
    negocios.loc[dias[60], ["compra", "venda"]] = [90, 5]
    negocios.loc[dias[61], ["compra", "venda"]] = [90, 4]
    _, t = decisoes("V5", *dados)
    assert t.obs_pares.iloc[60] == 40
    assert t.status.iloc[60] == "valido" and t.fracao.iloc[60] == .95
    assert t.status.iloc[61] == "lado_insuficiente"
    assert t.p80.iloc[60] == pytest.approx(np.quantile((np.r_[0:20, 40:60] % 50)/50, .8))
    _, ausente = decisoes("V5", precos, volumes, dias)
    assert ausente.status.eq("negocios_ausentes").all()
    _, tardio = decisoes("V5", precos, volumes, dias, negocios.iloc[10:])
    assert tardio.status.iloc[60] == "aquecimento"
