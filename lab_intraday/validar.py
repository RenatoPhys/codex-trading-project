"""Truncamento das fontes reais e segunda implementação do bootstrap conjunto."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd

from barras.dados import DATABASE, load_bars
from .amplitude import amplitude
from .fontes import recorte
from .secundarios import persistencia, retencao

NOMES = ("H42","H43","H40","H41")


def comparar_serie(ref, atual):
    # O CSV é relido como int64. No Windows o NumPy pode usar int32 para o lado.
    if ref.dtype.kind == atual.dtype.kind == "i":
        ref, atual = ref.astype("int64"), atual.astype("int64")
    pd.testing.assert_series_equal(ref, atual, check_freq=False, check_exact=True)


def limites(pasta, dias):
    tab = pd.read_csv(pasta/"limites.csv")
    dados = []
    for h in NOMES:
        d = pd.read_csv(pasta/(h+"_5.csv"))
        assert pd.DatetimeIndex(d.data).equals(dias)
        k = 21 if h == "H41" else 6
        dados.append(np.array([d[f"P_{k}"],d[f"B_{k}"],d.P.abs(),d.B.abs()]))
    linhas = []
    for b in (10,5,20):
        r = np.random.default_rng(20261225)
        simulacoes = np.zeros((5000,4,2))
        for ano in dias.year.unique():
            m = dias.year==ano
            n = int(m.sum())
            sorteios = r.integers(n,size=(5000,(n+b-1)//b))
            idx = ((sorteios[:,:,None]+np.arange(b)) % n).reshape(5000,-1)[:,:n]
            # Soma direta dos diários reamostrados, sem somas acumuladas.
            for j,d in enumerate(dados):
                p,c,np_,nc = [v[m][idx].sum(axis=1) for v in d]
                simulacoes[:,j,0] += p
                simulacoes[:,j,1] += p - c*np_/np.maximum(nc,1)
        g = tab[tab.bloco==b]
        se = simulacoes.std(axis=0,ddof=1).ravel()/len(dias)
        obs = g.media.to_numpy()
        t = np.max((simulacoes.reshape(5000,-1)/len(dias)-obs)/se,axis=1)
        q = np.percentile(t,95)
        li = obs-q*se
        np.testing.assert_allclose(g.LI,li,atol=1e-10,rtol=0)
        linhas.append(dict(bloco=b,critico=q,max_erro_LI=np.max(abs(g.LI-li)),colunas=len(li)))
    return pd.DataFrame(linhas)


def truncar(pasta, acoes, raiz, dias):
    linhas = []
    for h in ["H43","H40","H41"]:
        d = pd.read_csv(pasta/(h+"_sinais.csv"), parse_dates=["data","decisao"]).set_index("data")
        ativo = "WDO" if h=="H41" else "WIN"
        futuro = load_bars(raiz/(ativo+"@N_t5.parquet"),dias[0].date(),dias[-1].date())
        mensal = ~dias.to_period("M").duplicated()
        elegiveis = d.index[(d.index.year>=2020) & d.P.ne(0) & mensal]
        teste = elegiveis[len(elegiveis)//2]
        t = d.at[teste,"decisao"]
        if h=="H43":
            a = pd.read_parquet(acoes,columns=["time","emissor","ticker","open","close"])
        for corte in [True,False]:
            depois = futuro.index + pd.Timedelta(minutes=5) > t
            if corte:
                f = futuro[~depois]
                datas = dias[dias<=teste]
            else:
                f = futuro.copy()
                f.loc[depois] = f.loc[depois]*2
                datas = dias
            if h=="H43":
                depois = a.time + pd.Timedelta(minutes=5) > t
                if corte:
                    aux = a[~depois]
                else:
                    aux = a.copy()
                    aux.loc[depois,"close"] *= 2
                s = amplitude(f,datas,aux)[0]
                campos = ["A","x","z","beta","validos","cesta"]
            elif h=="H40":
                s = persistencia(f,datas)
                campos = ["V","D","z","RV"]
            else:
                s = retencao(f,datas)
                campos = ["p95","R","salto"]
            s = s.loc[:teste]
            ref = d.loc[:teste]
            for col in campos:
                np.testing.assert_allclose(ref[col],s[col],equal_nan=True,atol=1e-9,rtol=0)
            for col in ["P","B","disponivel","decisao","motivo"]:
                comparar_serie(ref[col],s[col])
            linhas.append(dict(estudo=h, corte=t, tipo="truncado" if corte else "perturbado",
                               pregoes=len(s), operacoes=s.P.abs().sum(), divergencias=0))
    return pd.DataFrame(linhas)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pasta",type=Path)
    p.add_argument("acoes",type=Path)
    p.add_argument("saida",type=Path)
    p.add_argument("--raiz",type=Path,default=DATABASE)
    args = p.parse_args()
    args.saida.mkdir(exist_ok=False,parents=True)
    dias = recorte()
    limites(args.pasta,dias[dias.year>=2020]).to_csv(args.saida/"bootstrap.csv",index=False)
    truncar(args.pasta,args.acoes,args.raiz,dias).to_csv(args.saida/"causalidade.csv",index=False)
