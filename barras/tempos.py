"""Sinal no último M5 de um bloco completo. A execução continua no relógio de 5 min."""

from functools import partial

import numpy as np
import pandas as pd

OHLC = {"open": "first", "high": "max", "low": "min", "close": "last"}


def _extremos_m5(bars, blocks):
    """Acumula os M5 observados até cada decisão, inclusive de blocos descartados."""
    session = bars.loc[_slot(bars) >= 540]
    by_day = session.groupby(session.index.normalize())
    # Na grade M5 validada por Lotes, uma lacuna deixa o contador atrasado
    # durante o resto do pregão. Não consultar a duração final da sessão.
    complete = by_day.cumcount() * 5 == _slot(session) - 540
    return blocks.assign(
        high_m5=by_day.high.cummax().reindex(blocks.index),
        low_m5=by_day.low.cummin().reindex(blocks.index),
        completo_m5=complete.reindex(blocks.index, fill_value=False),
    )


def agregar(bars, minutes, *, auditar_extremos=False):
    """Blocos completos desde 09h de São Paulo, com contexto M5 opcional."""
    if type(minutes) is not int or not 5 <= minutes <= 480 or minutes % 5:
        raise ValueError("Use blocos de 5 a 480 minutos, múltiplos de 5.")
    if minutes == 5:
        return _extremos_m5(bars, bars) if auditar_extremos else bars
    # Lotes já verificou grade M5, unicidade e preços. A contagem detecta lacunas.
    elapsed = bars.index.hour * 60 + bars.index.minute - 540
    mask = elapsed >= 0
    day = bars.index[mask].normalize()
    block = elapsed[mask] // minutes
    groups = bars.loc[mask].groupby([day, block])
    full = groups.agg(OHLC).loc[groups.size() == minutes // 5]
    days, slots = full.index.get_level_values(0), full.index.get_level_values(1)
    full.index = (days + pd.to_timedelta(540 + (slots + 1) * minutes - 5, unit="min")).rename(
        bars.index.name
    )
    return _extremos_m5(bars, full) if auditar_extremos else full


def _slot(bars):
    return bars.index.hour * 60 + bars.index.minute


def _normal(bars, window):
    amplitude = bars.high - bars.low
    return amplitude.groupby(_slot(bars)).transform(
        lambda s: s.shift().rolling(window).median()
    ).replace(0, np.nan)


def _first(events):
    count = events.ne(0).groupby(events.index.normalize()).cumsum()
    return events.where(count == 1, 0).astype("int8")


def extremos(bars, window, *, reverse=False):
    """Amplitude atípica para o horário e fechamento no quarto extremo da barra."""
    width = bars.high - bars.low
    large = width >= 1.5 * _normal(bars, window)
    side = np.sign(bars.close - bars.open)
    edge = (2 * bars.close - bars.high - bars.low) * side >= 0.5 * width
    return _first(side.where(large & edge, 0) * (-1 if reverse else 1))


def relativo(bars, win, window, *, mode):
    """Compara deslocamentos de WDO e WIN, normalizados por horário em cada ativo."""
    dollar = (bars.close - bars.open) / _normal(bars, window)
    index = ((win.close - win.open) / _normal(win, window)).reindex(bars.index)
    if mode == "par":
        mask = (dollar.abs() >= 0.75) & (index.abs() >= 0.75) & (dollar * index < 0)
        side = np.sign(dollar)
    elif mode == "win":
        mask = (index.abs() >= 1) & (dollar.abs() <= 0.35)
        side = -np.sign(index)
    else:
        mask = (dollar.abs() >= 1) & (index.abs() <= 0.35)
        side = np.sign(dollar) * (-1 if mode == "volta" else 1)
    return _first(side.where(mask, 0))


def fluxo(bars, window, *, daily, minutes=5, mode="segue", reverse=False):
    """Frequência de alta da hora à zeragem. Só pregões anteriores entram na decisão."""
    # A matriz contém uma linha por sessão e uma coluna por horário.
    dates = bars.index.normalize()
    slots = _slot(bars)
    prices = bars.close.to_frame().assign(date=dates, slot=slots).pivot(
        index="date", columns="slot", values="close"
    )
    past = prices.rsub(daily.close, axis="index").shift(1)
    rows, cols = past.index.get_indexer(dates), past.columns.get_indexer(slots)

    def current(table):
        return pd.Series(table.to_numpy()[rows, cols], index=bars.index)

    signs = np.sign(past)
    values = current(signs.rolling(window).mean())
    side = np.sign(values).where(values.abs() >= 0.4, 0)
    if mode == "duplo":
        long = current(signs.rolling(2 * window).mean())
        side = side.where(long * side >= 0.2, 0)
    elif mode == "mediana":
        typical = current(past.rolling(window).median())
        side = side.where(typical * side >= 5, 0)
    elif mode == "persistente":
        prior = side.groupby(dates).shift()
        step = bars.index.to_series().diff() == pd.to_timedelta(minutes, unit="min")
        side = side.where((prior == side) & step, 0)
    elif mode in ("recuo", "acordo"):
        movement = side * (bars.close - bars.open)
        side = side.where(movement < 0 if mode == "recuo" else movement > 0, 0)
    return _first(side * (-1 if reverse else 1))


RELATIVO = {
    "choque_duplo": partial(relativo, mode="par"),
    "choque_win": partial(relativo, mode="win"),
    "dolar_lider": partial(relativo, mode="segue"),
    "isolado_wdo": partial(relativo, mode="volta"),
}

HORARIO = {"hora_forte": extremos, "hora_fraca": partial(extremos, reverse=True)}
FLUXO = {
    "segue_fluxo": fluxo, "contra_fluxo": partial(fluxo, reverse=True),
    **{"fluxo_" + mode: partial(fluxo, mode=mode)
       for mode in ("duplo", "mediana", "persistente", "recuo", "acordo")},
}
