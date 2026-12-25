"""H43. Cestas históricas e participação residual no WIN."""
from pathlib import Path

import numpy as np
import pandas as pd

from barras.dados import validate_index
from barras.volume import cinzas
from .regressao import ols

PAR = ["emissor", "ticker"]


def blocos(acoes, dias, tamanho=6):
    if isinstance(acoes, (str, Path)):
        acoes = pd.read_parquet(acoes, columns=["time", *PAR, "open", "close"])
    if acoes.duplicated(["ticker", "time"]).any():
        raise ValueError("Mais de uma barra no mesmo ticker e horário")
    t = pd.DatetimeIndex(acoes.time)
    if t.tz or t.hasnans or not t.floor("5min").equals(t):
        raise ValueError("Use horários locais de abertura M5")
    if acoes[PAR].isna().any().any() or acoes[PAR].eq("").any().any():
        raise ValueError("Falta identificação histórica do emissor ou código")
    precos = acoes[["open", "close"]].to_numpy(dtype=float)
    if not np.isfinite(precos).all() or (precos <= 0).any():
        raise ValueError("Preço inválido")
    k = t.hour * 60 + t.minute - 630
    usar = (k >= 0) & (k < tamanho * 5) & t.normalize().isin(dias)
    a = acoes.loc[usar, ["time", *PAR, "open", "close"]].copy()
    a["data"] = a.time.dt.normalize()
    a["mudou"] = a.close.ne(a.open)
    g = a.sort_values("time").groupby(["data", *PAR], observed=True, sort=False)
    b = g.agg(n=("time", "size"), movimentos=("mudou", "sum"), inicio=("open", "first"),
              fim=("close", "last")).reset_index()
    b = b.loc[b.n == tamanho].copy()
    b["retorno"] = b.fim / b.inicio - 1
    b["voto"] = np.sign(b.retorno)
    return b.set_index("data").sort_index()


def selecionar(b, dias):
    """Mantém inclusive o ranking dos meses sem 40 elegíveis."""
    meses = dias.to_period("M")
    ranking = []
    for i in np.flatnonzero(~meses.duplicated()):
        if i < 60:
            continue
        ini, fim = dias[i-60], dias[i-1]
        g = b.loc[ini:fim].groupby(PAR, observed=True)
        u = g.agg(movimentos=("movimentos", "sum"), blocos=("movimentos", "size")).reset_index()
        u = u.loc[u.blocos >= 57].sort_values(["movimentos", "blocos", *PAR],
                                               ascending=[False, False, True, True])
        u["primeira_classe"] = ~u.emissor.duplicated()
        u["ordem"] = u.primeira_classe.cumsum().where(u.primeira_classe)
        u["selecionado"] = u.ordem.le(40) & (u.primeira_classe.sum() >= 40)
        ranking.append(u.assign(mes=meses[i], treino_inicio=ini, treino_fim=fim))
    if not ranking:
        return pd.DataFrame(columns=[*PAR, "mes", "selecionado"])
    return pd.concat(ranking, ignore_index=True)


def participacao(b, dias, ranking):
    u = ranking.loc[ranking.selecionado.eq(True), ["mes", *PAR]]
    c = pd.DataFrame(dict(data=dias, mes=dias.to_period("M"))).merge(u, on="mes")
    c = c.merge(b.reset_index(), on=["data", *PAR], how="left", validate="1:1")
    c["ausente"] = c.voto.isna()
    c["zero"] = c.voto.eq(0)
    c["parado"] = c.movimentos.eq(0)
    s = c.groupby("data").agg(cesta=("ticker", "size"), validos=("voto", "count"),
                               zeros=("zero", "sum"), parados=("parado", "sum"), A=("voto", "mean"))
    s = s.reindex(dias)
    for col in ["cesta", "validos", "zeros", "parados"]:
        s[col] = s[col].fillna(0).astype(int)
    s["pct_zero"] = s.zeros * 100 / s.validos.replace(0, np.nan)
    s.loc[(s.cesta != 40) | (s.validos < 36), "A"] = np.nan
    return s, c


def estimar(win, s):
    validate_index(win)
    dias = s.index
    horas = np.arange(630, 660, 5).astype("timedelta64[m]")
    grade = win.reindex((dias.to_numpy()[:, None] + horas).ravel())
    inicio = grade.open.to_numpy(float).reshape(-1, 6)
    fim = grade.close.to_numpy(float).reshape(-1, 6)
    completo = np.isfinite(inicio + fim).all(axis=1)
    x = np.where(completo, fim[:, -1] / inicio[:, 0] - 1, np.nan)
    z, n, beta, motivo = ols(np.column_stack([np.ones(len(s)), x]), s.A, 120, 80)
    valido = np.isfinite(z)
    ativa = valido & (abs(z) >= 1) & (x != 0)
    motivo[valido] = "sem_sinal"
    motivo[valido & (x == 0)] = "win_zero"
    motivo[ativa] = np.where(np.sign(x[ativa]) == np.sign(z[ativa]), "concordancia", "inversao")
    motivo[s.validos < 36] = "menos_de_36"
    motivo[s.cesta != 40] = "sem_cesta"
    motivo[np.arange(len(s)) < 60] = "aquecimento"
    motivo[~completo] = "lacuna_win"
    motivo[~completo & dias.isin(cinzas())] = "sessao_especial"
    return s.assign(P=np.where(ativa, np.sign(z), 0).astype(int),
                    B=np.where(ativa, np.sign(x), 0).astype(int),
                    decisao=dias + pd.Timedelta(hours=11), disponivel=valido, motivo=motivo,
                    x=x, z=z, n=n, alfa=beta[:, 0], beta=beta[:, 1])


def amplitude(win, dias, acoes, tamanho=6, ranking=None):
    b = blocos(acoes, dias, tamanho)
    if ranking is None:
        ranking = selecionar(b, dias)
    s, c = participacao(b, dias, ranking)
    return estimar(win, s), ranking, c
