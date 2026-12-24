"""Eventos de M5 com referências de abertura ou de pregões já encerrados."""

import numpy as np
import pandas as pd


def _minutes(index):
    return index.hour * 60 + index.minute - 9 * 60


def _events(index, buy, sell):
    return pd.Series(np.select([buy, sell], [1, -1], 0), index=index, dtype="int8")


def _cross(bars, upper, lower):
    previous = bars.close.shift(1)
    buy = (previous <= upper) & (bars.close > upper)
    sell = (previous >= lower) & (bars.close < lower)
    return _events(bars.index, buy, sell)


def _referencias(bars, window):
    if type(window) is not int or window < 1:
        raise ValueError("A janela de abertura deve ser um inteiro positivo.")
    minutes = _minutes(bars.index)
    days = bars.index.normalize()
    first = bars.loc[(minutes >= 0) & (minutes < 5 * window)]
    groups = first.groupby(first.index.normalize())
    # O motor garante horários M5 únicos. Qualquer falta invalida a faixa do dia.
    levels = groups.agg({"high": "max", "low": "min"})
    levels = levels.loc[groups.size() == window].reindex(days)
    return levels.high.to_numpy(), levels.low.to_numpy(), minutes >= 5 * window


def faixa_abertura(bars, window):
    """Cruza os extremos de uma faixa M5 completa iniciada às 09h."""
    high, low, after = _referencias(bars, window)
    return _cross(bars, high, low).where(after, 0)


def canal_diario(bars, window):
    """Cruza o canal dos últimos 'window' pregões observados, sem o dia corrente."""
    if type(window) is not int or window < 1:
        raise ValueError("A janela diária deve ser um inteiro positivo.")
    days = bars.index.normalize()
    daily = bars.groupby(days).agg({"high": "max", "low": "min"})
    history = daily.shift(1).rolling(window)
    upper = history.high.max().reindex(days).to_numpy()
    lower = history.low.min().reindex(days).to_numpy()
    return _cross(bars, upper, lower)


def gap(bars, min_gap):
    """Às 10h aposta contra o gap das 09h se o fechamento anterior segue intocado."""
    if type(min_gap) not in (int, float) or min_gap <= 0 or min_gap % 0.5:
        raise ValueError("min_gap deve ser um múltiplo positivo de meio ponto.")
    days = bars.index.normalize()
    minutes = _minutes(bars.index)
    previous = bars.close.groupby(days).last().shift(1).reindex(days).to_numpy()
    opening = bars.open.where(minutes == 0).groupby(days).transform("first")
    size = opening - previous
    # O toque intrabar fecha o gap, mesmo que depois o preço volte a se afastar.
    lowest = bars.low.where(minutes >= 0).groupby(days).cummin()
    highest = bars.high.where(minutes >= 0).groupby(days).cummax()
    # Se faltar uma barra da primeira hora, não sabemos se o gap foi fechado.
    observed = pd.Series(minutes >= 0, index=bars.index).groupby(days).cumsum()
    decision = (minutes == 60) & (observed == 13)
    buy = decision & (size <= -min_gap) & (highest < previous)
    sell = decision & (size >= min_gap) & (lowest > previous)
    return _events(bars.index, buy, sell)


def movimento_abertura(bars, window, *, inverse=False, with_gap=False):
    """Uma decisão após N barras completas, com deslocamento de pelo menos meia faixa."""
    if type(window) is not int or window < 1:
        raise ValueError("A janela de abertura deve ser um inteiro positivo.")
    days = bars.index.normalize()
    minutes = _minutes(bars.index)
    part = bars.loc[(minutes >= 0) & (minutes < window * 5)]
    by_day = part.groupby(part.index.normalize())
    width = by_day.high.max() - by_day.low.min()
    delta = by_day.close.last() - by_day.open.first()
    valid = (by_day.size() == window) & (width > 0) & (delta.abs() >= width * 0.5)
    if with_gap:
        previous = bars.close.groupby(days).last().shift(1)
        jump = by_day.open.first() - previous.reindex(width.index)
        valid &= (jump.abs() >= width * 0.5) & (jump * delta > 0)
    # A faixa só se torna conhecida no fechamento de sua última barra.
    signal = np.sign(delta).where(valid, 0).reindex(days, fill_value=0).to_numpy()
    signal = np.where(minutes == (window - 1) * 5, signal, 0)
    return pd.Series(-signal if inverse else signal, index=bars.index, dtype="int8")


def primeira_saida(bars, window, *, failure=False):
    """Só o primeiro rompimento da faixa inicial ou a primeira volta para dentro."""
    days = bars.index.normalize()
    if failure:
        high, low, after = _referencias(bars, window)
        inside = after & bars.close.between(low, high)
        prev = bars.close.shift()
        sides = _events(bars.index, inside & (prev < low), inside & (prev > high))
    else:
        sides = faixa_abertura(bars, window)
    count = sides.ne(0).groupby(days).cumsum()
    return sides.where(count == 1, 0)
