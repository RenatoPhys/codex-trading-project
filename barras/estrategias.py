"""Sinais de entrada contínuos e posição-alvo do Donchian por sessão."""

from numbers import Real

import numpy as np
import pandas as pd


def _validate_window(window: int) -> None:
    if not isinstance(window, (int, np.integer)) or window < 2:
        raise ValueError("A janela deve ser um inteiro de pelo menos 2 barras.")


def rompimento(bars: pd.DataFrame, window: int) -> pd.Series:
    """Sinaliza cada fechamento estritamente fora do canal das barras anteriores."""
    _validate_window(window)
    upper = bars["high"].rolling(window).max().shift(1)
    lower = bars["low"].rolling(window).min().shift(1)
    signal = np.select([bars["close"] > upper, bars["close"] < lower], [1, -1], 0)
    return pd.Series(signal, index=bars.index, dtype="int8")


def donchian(bars: pd.DataFrame, window: int) -> pd.Series:
    """Mantém a posição até romper o lado oposto do canal das barras anteriores."""
    signal = rompimento(bars, window)
    return signal.where(signal != 0).ffill().fillna(0).astype("int8")


def reversao(bars: pd.DataFrame, window: int, z: float) -> pd.Series:
    """Primeiro toque ou excesso por excursão. Compra na banda inferior e vende na superior."""
    _validate_window(window)
    if isinstance(z, bool) or not isinstance(z, Real) or not 0 < z < float("inf"):
        raise ValueError("O multiplicador z deve ser um número positivo e finito.")

    close = bars["close"]
    rolling = close.rolling(window)
    distance = close - rolling.mean()
    width = z * rolling.std(ddof=0)
    lower = (width > 0) & (distance <= -width)
    upper = (width > 0) & (distance >= width)
    side = pd.Series(np.select([lower, upper], [1, -1], 0), index=bars.index, dtype="int8")
    return side.where(side != side.shift(1, fill_value=0), 0)
