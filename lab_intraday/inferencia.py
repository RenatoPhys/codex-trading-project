"""Limites simultâneos para os líquidos e os excessos anuais equiparados."""
import numpy as np
import pandas as pd
from .experimento import CUSTOS

SEMENTE, REPLICAS = 20261225, 5000


def _saldos(somas):
    p, b, n, m = np.moveaxis(somas, -1, 0)
    if ((m == 0) & (n > 0)).any():
        raise ValueError("P sem B")
    frac = np.divide(n, m, out=np.zeros_like(n, dtype=float), where=m > 0)
    return np.stack([p, p-b*frac], axis=-1)


def bootstrap(livros, bloco, replicas=REPLICAS, semente=SEMENTE):
    rng = np.random.default_rng(semente)
    nomes, matriz = [], []
    datas = next(iter(livros.values())).index
    for nome, d in livros.items():
        if not d.index.equals(datas):
            raise ValueError("Calendários diferentes")
        if d.indeterminada.any() or not d.disponivel.any():
            continue
        custo = CUSTOS["WDO" if nome == "H41" else "WIN"][1]
        a = np.column_stack([d[f"P_{custo}"], d[f"B_{custo}"], d.P.ne(0), d.B.ne(0)])
        if not np.isfinite(a).all():
            raise ValueError("Diário sem apuração completa")
        matriz.append(a)
        nomes.append(nome)
    if not matriz:
        return pd.DataFrame()
    valores = np.stack(matriz, axis=1)
    sim = np.zeros((replicas, len(nomes), 2))
    obs = np.zeros_like(sim[0])
    for ano in datas.year.unique():
        a = valores[datas.year == ano]
        n = len(a)
        obs += _saldos(a.sum(axis=0))
        k = (n+bloco-1)//bloco
        inicios = rng.integers(n, size=(replicas, k))
        # Soma cumulativa para que o último bloco circular contribua só até n.
        seq = a[np.arange(n+bloco) % n]
        acum = np.concatenate([np.zeros_like(a[:1]), seq.cumsum(axis=0)])
        duracoes = np.minimum(bloco, n - np.arange(k)*bloco)
        saldos = (acum[inicios+duracoes] - acum[inicios]).sum(axis=1)
        sim += _saldos(saldos)
    obs /= len(datas)
    sim /= len(datas)
    se = sim.std(axis=0, ddof=1)
    valida = (se > 0) & (np.ptp(sim, axis=0) > 0)
    critico = np.nan
    if valida.any():
        maximos = ((sim[:, valida] - obs[valida]) / se[valida]).max(axis=1)
        critico = np.quantile(maximos, .95, method="linear")
    li = np.where(valida, obs - critico*se, np.nan)
    return pd.DataFrame([dict(estudo=nome, metrica=campo, bloco=bloco, replicas=replicas,
                              semente=semente, familia=valida.sum(), pregoes=len(datas),
                              media=obs[i,j], erro=se[i,j], critico=critico, LI=li[i,j])
                         for i, nome in enumerate(nomes)
                         for j, campo in enumerate(("P", "excesso"))])
