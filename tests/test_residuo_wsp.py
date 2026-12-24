"""R3. OLS com intercepto, pares síncronos e decisões causais."""
import numpy as np
import pandas as pd
import pytest

from barras.residuo_wsp import sinal_r3


def precos(dias, d, ativo):
    horas = pd.to_timedelta(np.tile(np.arange(690, 720, 5), len(dias)), unit="min")
    idx = dias.repeat(6) + horas
    f = pd.DataFrame(dict(open=10000., high=11000., low=9000., close=10000.), index=idx)
    f.loc[idx[5::6], "close"] += d
    f.attrs["ativo"] = ativo
    return f


@pytest.fixture
def amostra():
    dias = pd.bdate_range("2022-02-01", periods=70)
    x = np.tile([-20., -10., 0., 10., 20.], 14)
    # Intercepto não nulo, inclinação dois e ruído não colinear.
    y = 35 + 2*x + np.resize([-5., 0., 5.], 70)
    x[60:62], y[60:62] = [100., -100.], [200., -120.]
    return precos(dias, y, "WIN"), precos(dias, x, "WSP"), dias


def test_regressao_com_intercepto_e_controle(amostra):
    win, wsp, dias = amostra
    t = sinal_r3(win, wsp, dias)
    assert t.index.equals(dias) and t.index.name == "data"
    assert t.status.iloc[:60].eq("aquecimento").all()
    assert t.iloc[:60][["candidata", "controle"]].isna().all().all()
    r = t.iloc[60]
    assert r.barra_sinal == dias[60] + pd.Timedelta("11:55:00")
    assert r.disponivel_em == dias[60] + pd.Timedelta("12:00:00")
    assert r.n == 60 and r.posto == 2
    assert r.a == pytest.approx(35/10000) and r.b == pytest.approx(2)
    assert r.residuo == pytest.approx(-35/10000)
    assert r.sse == pytest.approx(40 * (5/10000)**2)
    assert r.z == pytest.approx(-35 / np.sqrt(40*25/58))
    assert r.z_controle == pytest.approx((200-35) / np.sqrt((40*25 + 12*4000)/59))
    assert (r.candidata, r.controle) == (1, -1)
    assert t.iloc[61].candidata == -1


def test_faltas_nao_estendem_janela_e_mesmos_pares(amostra):
    win, wsp, dias = amostra
    win = win.drop(dias[2:12] + pd.Timedelta("11:45:00"))
    wsp = wsp.drop(dias[12:23] + pd.Timedelta("11:35:00"))
    t = sinal_r3(win, wsp, dias)
    assert t.iloc[60].n == 39 and t.iloc[60].status == "historico_pares"
    assert t.iloc[62].n == 39
    r = t.iloc[63]
    assert r.n == 40 and r.status == "valido"
    # Conferência independente pela covariância dos 40 dias comuns.
    x, y = t.r_WSP.iloc[23:63], t.r_WIN.iloc[23:63]
    b = y.cov(x) / x.var()
    assert r.b == pytest.approx(b)
    assert r.a == pytest.approx(y.mean() - b*x.mean())
    assert r.z_controle == pytest.approx((r.r_WIN - y.mean()) / y.std(ddof=1))


def test_prefixes_et_mutation_future(amostra):
    win, wsp, dias = amostra
    inteiro = sinal_r3(win, wsp, dias)
    limite = inteiro.barra_sinal.iloc[62]
    prefixo = sinal_r3(win.loc[:limite], wsp.loc[:limite], dias[:63])
    pd.testing.assert_frame_equal(prefixo, inteiro.iloc[:63])
    antes = sinal_r3(win.loc[:limite-pd.Timedelta(minutes=1)], wsp, dias)
    assert antes.iloc[62].status == "preco_incompleto_WIN"
    assert pd.isna(antes.iloc[62].candidata)
    for f in (win, wsp):
        f.loc[f.index > limite, "close"] = 9350
        f.loc[limite + pd.Timedelta(minutes=5)] = [9000, 9000, 9000, 9000]
        f.sort_index(inplace=True)
    pd.testing.assert_frame_equal(sinal_r3(win, wsp, dias).iloc[:63], prefixo)


def test_amplitude_nula_e_lacuna_na_referencia(amostra):
    win, wsp, dias = amostra
    wsp.loc[wsp.index.normalize() == dias[60]] = 10000
    wsp = wsp.drop(dias[61] + pd.Timedelta("11:40:00"))
    t = sinal_r3(win, wsp, dias)
    assert t.iloc[60].status == "amplitude_WSP_nula"
    assert t.iloc[61].status == "preco_incompleto_WSP"
    assert t.iloc[60:62][["candidata", "controle"]].isna().all().all()
    assert t.iloc[62].n == 58


@pytest.mark.parametrize("tipo", ["posto_insuficiente", "escala_WIN_nula", "escala_residuo_nula"])
def test_sem_ajuste_identificavel(amostra, tipo):
    win, wsp, dias = amostra
    if tipo == "posto_insuficiente":
        wsp.close = 10001
    elif tipo == "escala_WIN_nula":
        win.close = 10003
    else:
        win.close = 10035 + (wsp.close - 10000) * 2
    t = sinal_r3(win, wsp, dias)
    assert t.status.iloc[60:].eq(tipo).all()
    assert t[["candidata", "controle"]].isna().all().all()


def test_ativo_invertido_e_duplicata(amostra):
    win, wsp, dias = amostra
    with pytest.raises(ValueError, match="Ativo"):
        sinal_r3(wsp, win, dias)
    with pytest.raises(ValueError, match="duplicatas"):
        sinal_r3(win, pd.concat([wsp, wsp]), dias)


def test_inicio_tardio_do_wsp(amostra):
    win, wsp, dias = amostra
    t = sinal_r3(win, wsp.loc[dias[8]:], dias)
    assert t.iloc[67].status == "aquecimento"
    assert t.iloc[68].status == "valido" and t.iloc[68].n == 60
