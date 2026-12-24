import numpy as np
import pandas as pd
import pytest

from barras.concentracao import concentracao, permitir, executar, marcas, dd
from barras.lotes import Lotes


def serie(mov):
    idx = pd.date_range("2024-01-04 09:00", periods=len(mov), freq="5min")
    c = 5000 + np.cumsum(mov)
    o = np.r_[5000, c[:-1]]
    return pd.DataFrame(dict(open=o, close=c, high=np.maximum(o,c), low=np.minimum(o,c)), index=idx)


def test_k_distribuicao_salto_limiar():
    assert concentracao(serie([.5]*12)).iloc[-1] == 1/12
    assert concentracao(serie([6]+[0]*11)).iloc[-1] == 1
    p = serie([3, 3, 2, 2, 2]+[0]*7)
    p.iloc[4,0] += 2
    k = concentracao(p)
    assert k.iloc[-1] == .30
    assert permitir(k, True).sum() == 1
    assert permitir(k).all()
    assert not permitir(pd.Series([.300001])).iat[0]
    assert concentracao(serie([0]*12)).isna().all()


def test_prefixo_com_falhas_e_troca_de_sessao():
    p = serie([.5,1,-1.5]*17)
    passado = concentracao(p).iloc[:23]
    p.iloc[23:] *= 1.3
    pd.testing.assert_series_equal(passado, concentracao(p).iloc[:23])
    pd.testing.assert_series_equal(passado, concentracao(p.iloc[:23]))
    sem = concentracao(p.drop(index=p.index[12]))
    assert sem.iloc[12:23].isna().all() and sem.iloc[23] > 0
    p.index = p.index[:20].append(p.index[20:]+pd.Timedelta(days=1))
    assert concentracao(p).iloc[20:31].isna().all()
    with pytest.raises(ValueError):
        concentracao(p.iloc[::-1])


def test_filtro_antes_de_disputar_vaga():
    p = serie([0]*20)
    engine = Lotes(p, "WDO", trajectory="maxima")
    eventos = np.zeros(len(p), dtype=np.int8)
    eventos[[11,14]] = [1,-1]
    cortes = {2024: (0,len(p),5,20)}
    original = executar(engine,eventos,cortes,1)
    liberar = np.arange(len(p)) != 11
    filtrado = executar(engine,eventos,cortes,1,liberar)
    assert original[:,0].tolist() == [12] and filtrado[:,0].tolist() == [15]
    assert filtrado[0,2] == -1 and eventos[11] == 1


def test_fluxos_sobrepostos_e_fechamento_na_entrada():
    p = serie([.5, 2, -1, 1.5, 2, -3, 1, 2, 2, -1])
    engine = Lotes(p, "WDO", trajectory="maxima")
    e = pd.Series([1,1,-1,1,-1,1,0,0,0,0], index=p.index)
    for alvo in (1, 10):
        r = engine.run(e, 2, alvo, limit=5)
        ledger,_ = engine.execute_arrays(engine.prepare_sides(e.to_numpy())[0], 2, alvo, 5)
        bruto,n = marcas(p,ledger,0)
        assert n.sum() == len(r.trades)
        assert dd(bruto-11*n) == r.curve.drawdown.max()
        np.testing.assert_array_equal((bruto-11*n).cumsum(),r.curve.acumulado)
