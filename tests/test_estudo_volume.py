import numpy as np
import pandas as pd
import pytest

from barras.estudo_volume import PLANO, ler_plano, main
from barras.horizonte_volume import cobertura, executar, conferir, resumir
from barras.sinais_volume import decisoes
from barras.volume import alinhar, agregar_m1, assinatura, calendario, verificar


def cenario():
    dias = calendario()[:61]
    indice = pd.DatetimeIndex([d + pd.Timedelta(minutes=i)
                               for d in dias for i in range(600, 725, 5)])
    p = pd.DataFrame(dict(open=4995., high=5000., low=4990., close=4995.), index=indice)
    v = pd.Series(10., index=indice)
    p.iloc[-13:-11, 1] = 5001
    p.iloc[-13:-11, 3] = 5001
    v.iloc[-13:-11] = 30
    p.iloc[-1, 0] = 4999
    p.iloc[-6, 0] = 4997
    p.iloc[-5, 3] = 4990
    return dias, p, v


def rodar(p, t, atraso=0):
    regra = ler_plano(PLANO)["regras"]["V1"]
    c = cobertura(t, p, regra, atraso)
    custo, d, livro, m = next(executar(t, c, p, regra, atraso, [2100]))
    conferir("V1", d, custo)
    return c, d, livro, m


def test_v1_ate_resultado_e_marcacao():
    dias, p, v = cenario()
    s, t = decisoes("V1", {"WDO": p}, {"WDO": v}, dias)
    assert s.dtype == "int8" and s.iloc[-8] == 1 and s.iloc[-7] == 0
    c, d, livro, m = rodar(p, t)
    assert len(livro) == 2 and d.P.isna().sum() == 60
    assert (d.iloc[-1][["P", "B", "delta"]].to_list() == [19, -61, 80])
    assert livro.preco_entrada.eq(4995).all() and livro.custo_centavos.eq(2100).all()
    r = resumir(d, m, c.elegivel)
    assert r["dd_m5_P"] == 71 and r["equilibrio_P"] == 40
    _, tardio, _, _ = rodar(p, t, 5)
    assert tardio.iloc[-1].P == -1 and tardio.iloc[-1].delta == 40


@pytest.mark.parametrize("indice,esperado", [(-7, "expirou"), (-4, "indeterminada"),
                                             (-1, "indeterminada")])
def test_lacuna_nao_inventa_entrada_ou_saida(indice, esperado):
    dias, p, v = cenario()
    p = p.drop(p.index[indice])
    _, t = decisoes("V1", {"WDO": p}, {"WDO": v}, dias)
    c, d, livro, _ = rodar(p, t)
    assert not c.elegivel.iloc[-1] and t.candidata.iloc[-1] == 1
    assert livro.status.eq(esperado).all() and d.P.isna().all()
    assert livro.custo_centavos.eq(0 if esperado == "expirou" else 2100).all()
    assert livro.preco_saida.isna().all()


def test_replay_exige_volume_e_join_nunca_encurta():
    _, p, v = cenario()
    meta = {"ohlc_sha256": assinatura(p), "volume_sha256": assinatura(v)}
    verificar(meta, p, v)
    v.iloc[0] += 1
    assert assinatura(p) == meta["ohlc_sha256"] and assinatura(v) != meta["volume_sha256"]
    with pytest.raises(ValueError, match="Volume"):
        verificar(meta, p, v)
    extra = v.index[-1] + pd.Timedelta(minutes=5)
    v.loc[extra] = 2
    x, dif = alinhar(p, v.iloc[1:], "WDO")
    assert x.index.equals(p.index) and np.isnan(x.iloc[0])
    assert len(dif["sem_preco"]) == len(dif["sem_volume"]) == 1
    with pytest.raises(ValueError, match="duplicados"):
        alinhar(p, pd.concat([v, v]), "WDO")
    v.attrs["vencimento"] = "WDOX23"
    p.attrs["vencimento"] = "WDOZ23"
    with pytest.raises(ValueError, match="vencimento"):
        alinhar(p, v, "WDO")


def test_m1_completo_sem_duplicatas():
    idx = pd.date_range("2022-02-01 14:00", periods=10, freq="min")
    f = pd.DataFrame(100., index=idx, columns=["open", "high", "low", "close", "volume"])
    f.iloc[2, 1] = 102
    f.iloc[4, 3] = 99
    x = agregar_m1(f)
    assert len(x) == 2 and x.volume.eq(500).all()
    assert x.iloc[0].high == 102 and x.iloc[0].close == 99
    rep = pd.concat([f.drop(idx[3]), f.iloc[[4]]]).sort_index()
    assert agregar_m1(rep).index.tolist() == [idx[5]]


def test_calendario_independente_e_destino_exclusivo(tmp_path):
    dias = calendario()
    assert pd.Timestamp("2024-08-02") in dias and pd.Timestamp("2025-05-01") not in dias
    assert pd.Timestamp("2023-11-20") in dias and pd.Timestamp("2024-11-20") not in dias
    with pytest.raises(SystemExit):
        main(["--salvar", str(tmp_path)])


def test_especificacao_fixa_e_fontes_fabrica(tmp_path):
    import json
    from barras.fabrica import signal_grid, M5_ONLY, STRATEGIES
    from barras.lotes import Lotes
    plano = ler_plano(PLANO)
    arq = tmp_path / "plano.json"
    arq.write_text(json.dumps(dict(plano, janela=30)), encoding="utf-8")
    with pytest.raises(ValueError, match="especificação"):
        ler_plano(arq)
    assert set(plano["regras"]) <= M5_ONLY & STRATEGIES.keys()
    dias, p, v = cenario()
    motor = Lotes(p, "WDO")
    fontes = ({"WDO": p}, {"WDO": v}, dias, None)
    t, eventos = next(signal_grid(motor, plano, "V1", fontes_volume=fontes))
    assert t.candidata.iloc[-1] == 1 and eventos.iloc[-8] == 1
    with pytest.raises(ValueError, match="fontes"):
        next(signal_grid(motor, plano, "V1"))
    with pytest.raises(ValueError, match="Ativo"):
        next(signal_grid(motor, plano, "V4", fontes_volume=fontes))
