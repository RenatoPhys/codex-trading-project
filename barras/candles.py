"""Sinais no fechamento. As janelas continuam entre pregões."""

import numpy as np
import pandas as pd

from .estrategias import _validate_window


def _channel(bars, window):
    _validate_window(window)
    lower = bars.low.rolling(window).min().shift(1)
    upper = bars.high.rolling(window).max().shift(1)
    return lower, upper


def _signals(buy, sell):
    return pd.Series(np.select([buy, sell], [1, -1], 0), index=buy.index, dtype="int8")


def falso_rompimento(bars: pd.DataFrame, window: int) -> pd.Series:
    """Viola um só extremo anterior e fecha estritamente dentro do canal."""
    lower, upper = _channel(bars, window)
    below, above = bars.low < lower, bars.high > upper
    inside = (bars.close > lower) & (bars.close < upper)
    return _signals(inside & below & ~above, inside & above & ~below)


def engolfo(bars: pd.DataFrame, window: int) -> pd.Series:
    """Em novo extremo, o corpo contém o anterior de cor oposta, inclusive as bordas."""
    lower, upper = _channel(bars, window)
    op, close = bars.open, bars.close
    prev_op, prev_close = op.shift(1), close.shift(1)
    buy = (bars.low < lower) & (prev_close < prev_op) & (op <= prev_close) & (close >= prev_op)
    sell = (bars.high > upper) & (prev_close > prev_op) & (op >= prev_close) & (close <= prev_op)
    return _signals(buy, sell)


def rejeicao(bars: pd.DataFrame, window: int) -> pd.Series:
    """Novo extremo com pavio desse lado ocupando ao menos 60% da amplitude."""
    lower, upper = _channel(bars, window)
    span = bars.high - bars.low
    bottom = np.minimum(bars.open, bars.close) - bars.low
    top = bars.high - np.maximum(bars.open, bars.close)
    buy = (bars.low < lower) & (span > 0) & (5 * bottom >= 3 * span)
    sell = (bars.high > upper) & (span > 0) & (5 * top >= 3 * span)
    return _signals(buy, sell)


def compressao(bars: pd.DataFrame, window: int) -> pd.Series:
    """Fecha além da barra anterior de menor amplitude na janela, aceitando empates."""
    _validate_window(window)
    span = bars.high - bars.low
    narrow = (span == span.rolling(window).min()).shift(1, fill_value=False)
    return _signals(narrow & (bars.close > bars.high.shift(1)),
                    narrow & (bars.close < bars.low.shift(1)))
