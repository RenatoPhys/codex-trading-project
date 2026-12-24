"""Sinais intradiários com referências dos N pregões encerrados em M5."""

from functools import partial

import numpy as np
import pandas as pd

from .estrategias import _validate_window


def _history(daily, window):
    """Inclui o dia mais recente na conta e só publica o valor no dia seguinte."""
    _validate_window(window)
    span = daily.high - daily.low
    body = daily.close - daily.open
    return pd.DataFrame({
        "high": daily.high,
        "low": daily.low,
        "close": daily.close,
        "upper": daily.high.rolling(window).max(),
        "lower": daily.low.rolling(window).min(),
        "median_span": span.rolling(window).median(),
        "narrow": (span > 0) & (span == span.rolling(window).min()),
        "net": daily.close - daily.open.shift(window - 1),
        "up": (body > 0).rolling(window).sum(),
        "down": (body < 0).rolling(window).sum(),
    }).shift(1)


def _signal(bars, window, *, daily, minutes, rule):
    # O índice do bloco é a abertura do último M5 que o compõe. O diário
    # vem dos M5 originais, inclusive quando sobra uma fração de bloco no fim.
    days = bars.index.normalize()
    ref = _history(daily, window).reindex(days).set_axis(bars.index)
    close = bars.close
    if rule == "dia_estreito":
        narrow = ref.narrow.eq(True)
        buy = narrow & (close > ref.high)
        sell = narrow & (close < ref.low)
    elif rule == "gap_tendencia":
        first = bars.index == days + pd.Timedelta(minutes=540 + minutes - 5)
        buy = first & (ref.net > 0) & (bars.open > ref.close) & (close > bars.open)
        sell = first & (ref.net < 0) & (bars.open < ref.close) & (close < bars.open)
    elif rule == "falha_trend":
        middle = (ref.high + ref.low) / 2
        prev = close.groupby(days).shift().fillna(bars.open)
        down = (ref.net < 0) & (3 * ref.down >= 2 * window)
        up = (ref.net > 0) & (3 * ref.up >= 2 * window)
        buy = down & (prev <= middle) & (close > middle)
        sell = up & (prev >= middle) & (close < middle)
    elif rule == "reteste":
        # Apenas um fechamento de bloco anterior no mesmo dia arma o reteste.
        above = (close > ref.upper).groupby(days).cummax().groupby(days).shift(fill_value=False)
        below = (close < ref.lower).groupby(days).cummax().groupby(days).shift(fill_value=False)
        buy = above & (bars.low <= ref.upper) & (close > ref.upper)
        sell = below & (bars.high >= ref.lower) & (close < ref.lower)
    else:
        if "completo_m5" in bars:
            # Uma lacuna desde a abertura impede afirmar quais extremos
            # foram atingidos, mesmo que o bloco da decisão esteja íntegro.
            high = bars.high_m5.where(bars.completo_m5)
            low = bars.low_m5.where(bars.completo_m5)
        else:
            # Reprodução das rodadas originais, só com blocos completos.
            high = bars.high.groupby(days).cummax()
            low = bars.low.groupby(days).cummin()
        if rule == "varre_canal":
            inside = (close > ref.lower) & (close < ref.upper)
            buy = inside & (low < ref.lower) & (high <= ref.upper)
            sell = inside & (high > ref.upper) & (low >= ref.lower)
        elif rule == "exaustao_dia":
            span = high - low
            wide = (span > 0) & (span >= ref.median_span)
            buy = wide & (close > bars.open) & (close <= low + span / 4)
            sell = wide & (close < bars.open) & (close >= high - span / 4)
        else:
            raise ValueError(f"Regra de contexto desconhecida: {rule}.")

    side = pd.Series(np.select([buy, sell], [1, -1], 0), index=bars.index, dtype="int8")
    return side.where(side.ne(0).groupby(days).cumsum() == 1, 0)


CONTEXTO = {
    name: partial(_signal, rule=name)
    for name in ("dia_estreito", "varre_canal", "gap_tendencia", "falha_trend", "reteste", "exaustao_dia")
}
