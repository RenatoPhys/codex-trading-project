import numpy as np
import pandas as pd

from barras.h24_invertido import concentrado
from barras.concentracao import concentracao, executar
from barras.lotes import Lotes


def test_k_invertido_estrito():
    k = pd.Series([0,.29999,.30,.30001,1,np.nan,np.inf])
    assert concentrado(k).tolist() == [False,False,False,True,True,False,False]


def test_janelas_independentes_sem_esperar_precos_futuros():
    idx = pd.date_range("2022-01-03 09:00",periods=25,freq="5min")
    close = 5000 + np.cumsum([10]+[.5]*23+[500])
    p = pd.DataFrame(dict(open=np.r_[5000,close[:-1]],close=close),index=idx)
    assert not concentrado(concentracao(p,12))[23]
    assert concentrado(concentracao(p,24))[23]
    for n in (12,24):
        assert concentrado(concentracao(p.iloc[:24],n))[-1] == concentrado(concentracao(p,n))[23]
        assert not concentrado(concentracao(p.drop(index=idx[21]),n))[-2]


def test_recusa_libera_vaga_sem_inverter_o_lado():
    idx = pd.date_range("2022-01-03 09:00",periods=51,freq="5min")
    p = pd.DataFrame(5000.,columns=["open","high","low","close"],index=idx)
    engine = Lotes(p,"WDO")
    e = np.zeros(len(p),dtype="int8")
    e[23],e[47] = 1,-1
    k = pd.Series(np.nan,index=idx)
    k.iloc[23],k.iloc[47] = .30,.31
    cortes = {2022:(0,len(p),25,50)}
    assert executar(engine,e,cortes,1)[:,0].tolist() == [24]
    filtrado = executar(engine,e,cortes,1,concentrado(k))
    assert filtrado[:,0].tolist() == [48] and filtrado[0,2] == -1
