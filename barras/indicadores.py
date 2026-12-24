"""Eventos causais sobre o histórico contínuo. O relógio de entrada fica na fábrica."""

import numpy as np
import pandas as pd

from ._pattern_numba import rsi
from .estrategias import _validate_window


def _sides(buy, sell):
    return pd.Series(np.select([buy, sell], [1, -1], 0), index=buy.index, dtype="int8")


def cruzamento(bars, window):
    """A média exponencial rápida cruza a de período triplo."""
    _validate_window(window)
    fast = bars.close.ewm(span=window, adjust=False, min_periods=window).mean()
    slow = bars.close.ewm(span=3 * window, adjust=False, min_periods=3 * window).mean()
    delta = fast - slow
    return _sides((delta > 0) & (delta.shift() <= 0), (delta < 0) & (delta.shift() >= 0))


def pullback(bars, window):
    """Retorno pelo preço médio após recuo em tendência de prazo maior."""
    _validate_window(window)
    fast = bars.close.rolling(window).mean()
    slow = bars.close.rolling(3 * window).mean()
    trend = slow.diff(window)
    delta = bars.close - fast
    buy = (fast > slow) & (trend > 0) & (delta > 0) & (delta.shift() <= 0)
    sell = (fast < slow) & (trend < 0) & (delta < 0) & (delta.shift() >= 0)
    return _sides(buy, sell)


def impulso(bars, window):
    """Segue o corpo do candle se superar 1,5 vez a amplitude média anterior."""
    _validate_window(window)
    threshold = 1.5 * (bars.high - bars.low).rolling(window).mean().shift()
    body = bars.close - bars.open
    return _sides(body > threshold, body < -threshold)


def rsi_retorno(bars, window):
    """Compra quando o RSI volta acima de 30 e vende quando volta abaixo de 70."""
    _validate_window(window)
    values = pd.Series(rsi(bars.close.to_numpy(dtype=float), window), index=bars.index)
    # Zero no aquecimento do notebook não representa sobrevenda.
    values.iloc[:window] = np.nan
    values = values.where(bars.close.diff().abs().cumsum() > 0)
    previous = values.shift()
    return _sides((previous <= 30) & (values > 30), (previous >= 70) & (values < 70))


def sequencia(bars, window):
    """Aposta contra uma sequência de altas ou baixas uma vez ao atingir a janela."""
    _validate_window(window)
    run = np.sign(bars.close.diff()).rolling(window).sum()
    return _sides(
        (run == -window) & (run.shift() != -window),
        (run == window) & (run.shift() != window),
    )
