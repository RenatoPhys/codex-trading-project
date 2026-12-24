import pandas as pd
import numpy as np
import pytest

from barras.calendario_ptax import programa
from barras.estudo_reservas import plano_fixo, main
from barras.livros_reservas import organizar, simular, resumo_periodo
from barras.sinais_reservas import sinal_r1, sinal_r2


def exemplo():
    dias = pd.bdate_range("2022-01-03", periods=62).rename("data")
    idx = dias.repeat(39) + pd.to_timedelta(np.tile(np.arange(770, 965, 5), len(dias)), unit="m")
    p = pd.DataFrame(dict(open=5000., high=5020., low=4980., close=5000.), index=idx)
    p.loc[p.index.strftime("%H:%M") == "13:05", "close"] = 5002
    p.loc[p.index.strftime("%H:%M") == "14:05", "close"] = 5004
    p.loc[p.index.strftime("%H:%M") == "14:55", "close"] = 5006
    return dias, p


def test_r1_uma_barra_ou_doze_mesmo_corpo():
    dias, p = exemplo()
    # Neutralizar o fechamento de 14h05 usado pelo exemplo do controle R2.
    p.loc[dias[-2] + pd.Timedelta("14:05:00"), "close"] = 5000
    idx = dias[-1] + pd.to_timedelta(np.arange(840, 900, 5), unit="min")
    p.loc[idx, "close"] = np.arange(5000.5, 5006.5, .5)
    t = sinal_r1(p, dias)
    assert t.candidata.iloc[:60].isna().all()
    assert t.controle.iloc[-2:].to_list() == [1, 1]
    assert t.candidata.iloc[-2:].to_list() == [0, 1]
    assert t.K.iloc[-1] == pytest.approx(1/12)
    assert t.K.iloc[-2] == 1 and t.D.iloc[-2:].eq(6).all()
    p.loc[idx, "close"] = 5000
    assert sinal_r1(p, dias).iloc[-1].candidata == 0


def test_r1_limite_inclusivo_e_prefixo():
    dias, p = exemplo()
    idx = dias[-1] + pd.to_timedelta(np.arange(840, 900, 5), unit="min")
    # Soma dos quadrados de 3,3,2,2,2 = 30. K = 9/30.
    p.loc[idx, "close"] = 5000 - np.cumsum([3, 3, 2, 2, 2] + [0]*7)
    t = sinal_r1(p, dias)
    assert t.iloc[-1].K == .30 and t.iloc[-1].candidata == -1
    pd.testing.assert_frame_equal(t, sinal_r1(p.loc[:idx[-1]], dias))
    assert pd.isna(sinal_r1(p.loc[:idx[-2]], dias).iloc[-1].candidata)


def test_r2_referencia_propria_espera_e_calendario():
    dias, p = exemplo()
    regular = pd.Series(True, index=dias)
    regular.iloc[10:30] = False
    t = sinal_r2(p, dias, regular)
    b = sinal_r2(p, dias, regular, True)
    assert t.iloc[60].n == 40 and t.iloc[60].mediana == 2 and b.iloc[60].mediana == 4
    assert t.iloc[-1].lado == b.iloc[-1].lado == -1
    assert t.iloc[-1].disponivel_em == dias[-1] + pd.Timedelta("13:10:00")
    p.loc[p.index >= t.iloc[-1].disponivel_em, "close"] = 4985
    pd.testing.assert_frame_equal(t, sinal_r2(p, dias, regular))
    p = p.drop(t.iloc[-1].disponivel_em)
    t, c = organizar(t, p, plano_fixo()["regras"]["R2"], 0, "P")
    assert t.iloc[-1].lado == -1 and c.iloc[-1].motivo == "falta_na_espera"
    regular.iloc[30] = False
    assert pd.isna(sinal_r2(p, dias, regular).iloc[60].lado)
    assert not programa(pd.DatetimeIndex(["2022-03-02"])).iloc[0]


def test_r2_mesmo_lado_precos_diferentes_dd_e_atraso():
    dias, p = exemplo()
    plano = plano_fixo()
    regular = pd.Series(True, index=dias)
    for hora, v in [("13:15", 5000), ("13:20", 4999), ("13:45", 4996),
                    ("14:15", 5001), ("14:20", 5000), ("14:45", 5003)]:
        p.loc[dias[-1] + pd.Timedelta(hora + ":00"), "open"] = v
    s = sinal_r2(p, dias, regular).tail(1)
    b = sinal_r2(p, dias, regular, True).tail(1)
    for atraso, esperado in [(0, [19, -41, 60]), (5, [9, -51, 60])]:
        g = {("R2", atraso): organizar(s, p, plano["regras"]["R2"], atraso, "P"),
             ("R2_controle", atraso): organizar(b, p, plano["regras"]["R2_controle"], atraso, "B")}
        _, d, ops, m = list(simular("R2", g, {"WDO": p}, plano, atraso))[2]
        assert d.iloc[0][["P", "B", "delta"]].to_list() == esperado
        assert d.iloc[0].mudanca == "mesmo_lado_outro_horario"
        assert len(ops) == 2 and (ops.entrada - ops.disponivel_em).eq(pd.Timedelta(minutes=5+atraso)).all()
        assert m["delta"][0, m["P"].shape[1]] == m["P"][0,-1] + 2100
        assert resumo_periodo(d, m, d.elegivel)["delta"] == 60


def test_r2_lacuna_depois_do_sinal_nao_invalida_outra_perna():
    dias, p = exemplo()
    plano = plano_fixo()
    regular = pd.Series(True, index=dias)
    p = p.drop(dias[-1] + pd.Timedelta("13:45:00"))
    g = {}
    for k, perna in [("R2","P"), ("R2_controle","B")]:
        s = sinal_r2(p, dias, regular, perna == "B").tail(1)
        g[k,0] = organizar(s, p, plano["regras"][k], 0, perna)
    _, d, ops, _ = next(simular("R2", g, {"WDO":p}, plano, 0))
    assert not d.elegivel.iloc[0] and pd.isna(d.iloc[0].delta)
    assert d.iloc[0].status_P == "indeterminada" and d.iloc[0].status_B == "encerrada"
    assert len(ops) == 2


def test_destino_existente(tmp_path):
    with pytest.raises(SystemExit):
        main(["--salvar", str(tmp_path)])
