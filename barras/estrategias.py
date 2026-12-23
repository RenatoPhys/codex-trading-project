"""Posição-alvo no fechamento de cada barra de uma única sessão."""

import numpy as np
import pandas as pd


def _validate_window(window: int) -> None:
    if not isinstance(window, (int, np.integer)) or window < 2:
        raise ValueError("A janela deve ser um inteiro de pelo menos 2 barras.")


def donchian(bars: pd.DataFrame, window: int) -> pd.Series:
    """Mantém a posição até romper o lado oposto do canal das barras anteriores."""
    _validate_window(window)
    upper = bars["high"].rolling(window).max().shift(1)
    lower = bars["low"].rolling(window).min().shift(1)
    signal = np.select([bars["close"] > upper, bars["close"] < lower], [1, -1], np.nan)
    return pd.Series(signal, index=bars.index).ffill().fillna(0).astype("int8")


def rsi_trend(bars: pd.DataFrame, window: int) -> pd.Series:
    """Entra na direção do movimento além de 70/30 e sai ao voltar a 50."""
    _validate_window(window)
    changes = np.diff(bars["close"].to_numpy(dtype=float))
    targets = np.zeros(len(bars), dtype="int8")
    if len(changes) < window:
        return pd.Series(targets, index=bars.index)

    # Wilder começa com médias simples das primeiras N variações.
    gain = np.maximum(changes[:window], 0).mean()
    loss = np.maximum(-changes[:window], 0).mean()
    position = 0
    for i in range(window, len(bars)):
        change = changes[i - 1]
        if i > window:
            gain = ((window - 1) * gain + max(change, 0)) / window
            loss = ((window - 1) * loss + max(-change, 0)) / window
        # Evita que um RSI de 30 vire 29,999999999999996 na comparação estrita.
        rsi = round(100 * gain / (gain + loss), 12) if gain + loss else 50
        if change > 0 and rsi > 70:
            position = 1
        elif change < 0 and rsi < 30:
            position = -1
        elif (position == 1 and rsi <= 50) or (position == -1 and rsi >= 50):
            position = 0
        targets[i] = position
    return pd.Series(targets, index=bars.index)
