"""Uma decisão após a abertura, usando apenas janelas completas de WIN e WDO."""

from functools import partial

import numpy as np
import pandas as pd


def _direcao(bars, window, strong):
    days = bars.index.normalize()
    minutes = bars.index.hour * 60 + bars.index.minute - 540
    morning = bars.loc[(minutes >= 0) & (minutes < 5 * window)]
    group = morning.groupby(morning.index.normalize())
    delta = group.close.last() - group.open.first()
    side = np.sign(delta)
    if strong:
        width = group.high.max() - group.low.min()
        side = side.where(delta.abs() * 2 >= width, 0)
    # O dia só pode gerar evento no fechamento da enésima barra.
    ready = side.where(group.size() == window)
    event = ready.reindex(days).to_numpy()
    return pd.Series(event, index=bars.index).where(minutes == 5 * (window - 1))


def sinal(bars, win, window, *, regime, direction):
    wdo = _direcao(bars, window, False)
    if regime == "controle":
        return wdo.notna().astype("int8") * direction
    reference = _direcao(win, window, True).reindex(bars.index)
    common = reference.notna() & wdo.notna() & reference.ne(0)
    if regime == "todos":
        event = reference
    else:
        common &= reference * wdo == (1 if regime == "iguais" else -1)
        event = wdo
    return (direction * event).where(common, 0).astype("int8")


INTERMERCADO = {
    "lider_win": partial(sinal, regime="todos", direction=-1),
    "confirma_par": partial(sinal, regime="opostos", direction=1),
    "reverte_par": partial(sinal, regime="opostos", direction=-1),
    "diverge_par": partial(sinal, regime="iguais", direction=-1),
    "segue_par": partial(sinal, regime="iguais", direction=1),
    "controle_compra": partial(sinal, regime="controle", direction=1),
    "controle_venda": partial(sinal, regime="controle", direction=-1),
}
