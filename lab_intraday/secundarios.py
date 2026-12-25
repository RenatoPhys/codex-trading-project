"""H40 e H41. Os preços chegam validados, em M5 local marcado na abertura."""

import numpy as np
import pandas as pd

from barras.dados import validate_index
from barras.volume import cinzas
from .regressao import ols


def _grade(barras, dias, inicio, tamanho):
    validate_index(barras)
    if (not dias.is_monotonic_increasing or not dias.is_unique or dias.hasnans
            or dias.tz or not dias.equals(dias.normalize())):
        raise ValueError("Calendário inválido")
    if not barras.index.equals(barras.index.floor("5min")):
        raise ValueError("Barras fora da grade M5")
    minutos = inicio + 5 * np.arange(tamanho)
    grade = dias.to_numpy(dtype="datetime64[ns]")[:, None] + minutos.astype("timedelta64[m]")
    return barras.reindex(grade.ravel())


def _rsi_wilder(fechamentos):
    """Uma linha por dia. A primeira observação do RSI é a do décimo preço."""
    variacoes = np.diff(fechamentos, axis=1)
    altas, baixas = np.maximum(variacoes, 0), np.maximum(-variacoes, 0)
    g = altas[:, :9].mean(axis=1)
    p = baixas[:, :9].mean(axis=1)
    rsi = np.full(fechamentos.shape, np.nan)
    for j in range(9, fechamentos.shape[1]):
        if j > 9:
            g = (8 * g + altas[:, j - 1]) / 9
            p = (8 * p + baixas[:, j - 1]) / 9
        rsi[:, j] = np.divide(100 * g, g + p, out=np.full(len(g), 50.), where=(g + p) != 0)
    return rsi


def persistencia(win, dias):
    """H40. Os votos comparam fechamentos, mas o deslocamento começa na abertura."""
    grade = _grade(win, dias, 9 * 60, 24)
    closes = grade.close.to_numpy(float).reshape(len(dias), 24)
    abertura = grade.open.to_numpy(float).reshape(len(dias), 24)[:, 12:13]
    completas = np.isfinite(closes).all(axis=1) & np.isfinite(abertura[:, 0])
    rsi = _rsi_wilder(closes)[:, 12:]
    delta = np.diff(closes[:, 11:], axis=1)
    votos = (((delta > 0) & (rsi >= 65)).sum(axis=1)
             - ((delta < 0) & (rsi <= 40)).sum(axis=1)).astype(float)
    votos[~completas] = np.nan

    r = np.diff(closes[:, 12:], axis=1, prepend=abertura)
    d = r.sum(axis=1)
    rv = np.sqrt((r * r).sum(axis=1))
    v = np.sign(d) * votos
    elegiveis = completas & (d != 0)
    razao = np.divide(abs(d), abs(r).sum(axis=1),
                      out=np.full(len(d), np.nan), where=elegiveis)
    x = np.column_stack((np.ones(len(d)), np.log1p(abs(d)), np.log1p(rv), razao))
    z, n, _, motivo = ols(x, np.where(elegiveis, v, np.nan), 120, 80)

    valido = elegiveis & np.isfinite(z)
    controle = np.where(valido, np.sign(d), 0).astype(int)
    candidata = np.where((v > 0) & (z >= 1), controle, 0)
    motivo = np.asarray(motivo, dtype=object).copy()
    motivo[elegiveis & (np.arange(len(dias)) < 80)] = "aquecimento"
    motivo[~completas] = "lacuna_win"
    motivo[~completas & dias.isin(cinzas())] = "sessao_especial"
    motivo[completas & (d == 0)] = "deslocamento_zero"
    motivo[valido] = "so_controle"
    motivo[candidata != 0] = "persistencia"
    return pd.DataFrame(dict(P=candidata, B=controle, decisao=dias + pd.Timedelta(hours=11),
                             disponivel=valido | (completas & (d == 0)), motivo=motivo,
                             D=d, RV=rv, razao=razao, votos=votos, V=v, z=z, n=n),
                        index=dias)


def retencao(wdo, dias):
    """H41. Cada percentil usa apenas pares no mesmo horário em datas anteriores."""
    grade = _grade(wdo, dias, 9 * 60 + 55, 64)  # 09h55, 60 saltos e três reações
    closes = grade.close.to_numpy(float).reshape(len(dias), 64)
    saltos = np.diff(closes[:, :61], axis=1)
    historico = pd.DataFrame(abs(saltos)).shift(1).rolling(120, min_periods=0)
    n = historico.count().to_numpy(dtype=int)
    limites = historico.quantile(.95, interpolation="linear").to_numpy()
    limites[n < 80] = np.nan
    especiais = dias.isin(cinzas())
    linhas = []
    for i, dia in enumerate(dias):
        linha = dict(P=0, B=0, decisao=pd.NaT, disponivel=False,
                     motivo="", atribuicao="indisponivel", choque=pd.NaT,
                     salto=np.nan, R=np.nan)
        for j, salto in enumerate(saltos[i]):
            if not np.isfinite(salto):
                linha["motivo"] = "sessao_especial" if especiais[i] else "lacuna_wdo"
                break
            if n[i, j] < 80:
                linha["motivo"] = "aquecimento" if i < 80 else "treino_insuficiente"
                break
            if abs(salto) <= limites[i, j]:
                continue

            # j é o índice pré-choque. A barra do choque é j+1.
            choque = dia + pd.Timedelta(minutes=600 + 5 * j)
            linha.update(choque=choque, salto=salto)
            if not np.isfinite(closes[i, j + 2:j + 5]).all():
                linha["motivo"] = "lacuna_reacao"
                break
            r = (closes[i, j + 4] - closes[i, j]) / salto
            lado = int(np.sign(salto))
            if r >= 1:
                linha.update(P=lado, B=lado, atribuicao="continuacao")
            elif r <= .5:
                linha.update(P=-lado, B=lado, atribuicao="inversao")
            else:
                linha.update(atribuicao="neutra")
            linha.update(R=r, motivo=linha["atribuicao"], disponivel=True,
                         decisao=choque + pd.Timedelta(minutes=20))
            break
        else:
            linha.update(motivo="sem_choque", atribuicao="sem_choque",
                         disponivel=True, decisao=dia + pd.Timedelta(hours=15))
        linha.update(n=n[i, j], p95=limites[i, j])
        linhas.append(linha)
    return pd.DataFrame(linhas, index=dias)
