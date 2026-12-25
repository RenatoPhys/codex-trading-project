"""Execução no relógio e estatística descritiva dos dois livros."""
import numpy as np
import pandas as pd
from barras.dados import validate_index
from barras.volume import cinzas

CUSTOS = {"WIN": (2, 6, 8), "WDO": (11, 21, 26)}
PONTO = {"WIN": .2, "WDO": 10.}


def executar(barras, sinais, ativo, atraso):
    validate_index(barras)
    d = sinais.copy().rename_axis("data")
    if (atraso not in (5, 10) or not d.index.is_unique or not d.index.is_monotonic_increasing
            or not d[["P", "B"]].isin([-1, 0, 1]).all().all()):
        raise ValueError("Atraso, grade diária ou lado inválido")
    ordem = d.B.ne(0)
    if (d.P.ne(0) & ~ordem).any() or (ordem & (~d.disponivel | d.decisao.isna())).any():
        raise ValueError("Ordem sem sinal válido ou sem controle")
    d["especial"] = d.index.isin(cinzas())
    d["entrada"] = d.decisao.where(ordem) + pd.Timedelta(minutes=atraso)
    d["saida"] = d.entrada + pd.Timedelta(minutes=30)
    if (ordem & d.saida.dt.normalize().ne(d.index)).any():
        raise ValueError("Mudança de data na execução")
    t = d.entrada.to_numpy()[:, None] + np.arange(0, 35, 5).astype("timedelta64[m]")
    opens = barras.open.reindex(t.ravel()).to_numpy(float).reshape(-1, 7)
    d["aberturas"] = np.isfinite(opens).sum(axis=1)
    d["indeterminada"] = ordem & d.aberturas.ne(7)
    d["preco_entrada"], d["preco_saida"] = opens[:, 0], opens[:, 6]
    d["estado"] = np.select([d.indeterminada, ordem, d.disponivel, d.especial],
                            ["indeterminada", "executada", "caixa", "sessao_especial"], "indisponivel")
    for livro in ("P", "B"):
        tem = d[livro].ne(0)
        bruto = (d.preco_saida - d.preco_entrada) * d[livro] * PONTO[ativo]
        d["bruto_" + livro] = bruto.where(~d.indeterminada).where(tem, 0.)
        for custo in CUSTOS[ativo]:
            d[f"{livro}_{custo}"] = d["bruto_" + livro] - custo * tem
    return d


def dd(s):
    c = np.r_[0., np.cumsum(s.to_numpy(float))]
    return (np.maximum.accumulate(c) - c).max()


def estatisticas(d, custo):
    p, b = d[f"P_{custo}"], d[f"B_{custo}"]
    np_, nb = d.P.ne(0), d.B.ne(0)
    v = d.index[d.disponivel]
    n, m = np_.sum(), nb.sum()
    out = dict(pregoes=len(d), disponiveis=len(v), op_P=n, op_B=m,
               indeterminadas=d.indeterminada.sum(), custo=custo,
               inicio=v.min(), fim=v.max(), sem_fonte_ou_estimacao=len(d)-len(v))
    if d.indeterminada.any() or not len(v):
        return out
    ano = d.index.year
    proporcao = np_.groupby(ano).transform("sum") / nb.groupby(ano).transform("sum").replace(0, np.nan)
    ex = p - b * proporcao.fillna(0.)
    inversao = np_ & d.P.eq(-d.B)
    ativos = p.groupby(ano).sum().loc[np.unique(v.year)]
    cobertos = int(((d.index >= v.min()) & (d.index <= v.max())).sum())
    out.update(bruto_P=d.bruto_P.sum(), bruto_B=d.bruto_B.sum(), P=p.sum(), B=b.sum(),
               diferenca=p.sum()-b.sum(), excesso=ex.sum(), P_dia=p.mean(), excesso_dia=ex.mean(),
               P_disponivel=p.sum()/len(v), excesso_disponivel=ex.sum()/len(v),
               pregoes_intervalo=cobertos, P_intervalo=p.sum()/cobertos,
               excesso_intervalo=ex.sum()/cobertos, P_op=p.sum()/n if n else np.nan,
               excesso_op=ex.sum()/n if n else np.nan, equilibrio=d.bruto_P.sum()/n if n else np.nan,
               DD=dd(p), DD_B=dd(b), pior=p.min(), cauda5=p.nsmallest(int(np.ceil(.05*len(d)))).mean(),
               cauda5_disponivel=p.loc[v].nsmallest(int(np.ceil(.05*len(v)))).mean(),
               sem10=p.sum()-p.nlargest(10).sum(), sem_melhor_ano=p.sum()-ativos.max(),
               melhor_ano=ativos.idxmax(), inversoes=inversao.sum(), concordancias=(np_ & d.P.eq(d.B)).sum(),
               delta_inversoes=(p-b)[inversao].sum(), P_inversoes=p[inversao].sum(),
               P_concordancias=p[np_ & d.P.eq(d.B)].sum())
    return out


def resumo(d, estudo, ativo, atraso):
    linhas = []
    for ano, g in [("Total", d), *d.groupby(d.index.year)]:
        for custo in CUSTOS[ativo]:
            linhas.append(dict(estudo=estudo, ativo=ativo, atraso=atraso, ano=ano,
                               **estatisticas(g, custo)))
    return pd.DataFrame(linhas)
