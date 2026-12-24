"""Cálculos do Pattern RSI. Os modos completo e rápido usam o mesmo laço."""

import numpy as np
from numba import njit


@njit(cache=True, nogil=True)
def rsi(close, window):
    # Mesma ordem aritmética da implementação de Wilder anterior, sem fastmath.
    values = np.zeros(len(close))
    gain = loss = 0.0
    for i in range(1, len(close)):
        change = float(close[i]) - float(close[i - 1])
        gain += max(change, 0.0)
        loss += max(-change, 0.0)
        if i < window:
            continue
        gain /= window
        loss /= window
        if gain + loss:
            values[i] = 100 * (gain / (gain + loss))
        gain *= window - 1
        loss *= window - 1
    return values


@njit(cache=True, nogil=True)
def signals(close, indicator, hour, allowed, lower, upper):
    sides = np.zeros(len(close), dtype=np.int8)
    for i in range(len(close)):
        if allowed[hour[i]]:
            if i > 0 and close[i] > close[i - 1]:
                if indicator[i] >= upper:
                    sides[i] = 1
            elif indicator[i] <= lower:
                sides[i] = -1
    return sides


@njit(cache=True, nogil=True)
def execute(high, low, close, sides, last, stop, target, buffer, cost, detailed,
            opening=None, limit=288, tick_size=5, tick_value=1,
            trajectory=0, missing_after=None):
    """Preços inteiros e resultado em reais. Os padrões mantêm o WIN em pontos."""
    n = len(close)
    active = np.empty(24 * 60 // 5, dtype=np.int64)
    # Em discovery não se materializam operações ou curvas.
    ledger = np.empty((n if detailed else 0, 7), dtype=np.int64)
    marks = np.empty((n if detailed else 0, 4), dtype=np.int64)
    count = opened = wins = ambiguous = max_open = 0
    realized = peak = day_peak = max_dd = day_dd = 0

    for i in range(n):
        # A ordem já foi decidida. Nem um gap libera vaga para o mesmo preço de abertura.
        if opening is not None and sides[i] and opened < limit:
            active[opened] = i
            opened += 1
            realized -= cost
            max_open = max(max_open, opened)
        remaining = floating = position = 0
        for k in range(opened):
            entry = active[k]
            side = sides[entry]
            price = close[entry] if opening is None else opening[entry]
            adverse = price - low[i] if side == 1 else high[i] - price
            favorable = high[i] - price if side == 1 else price - low[i]
            stopped = adverse > stop if opening is None else adverse >= stop
            reached = favorable >= target + buffer
            if opening is not None and trajectory and entry != i:
                # Um gap observável resolve a saída antes dos extremos intrabar.
                move = side * (opening[i] - price)
                if move <= -stop:
                    reached = False
                elif move >= target + buffer:
                    stopped = False
            # Mesmo caminho para todos os lotes. Máxima (+1) favorece primeiro
            # compras, mínima (-1) vendas. Legado (0) e estresse (2) priorizam stop.
            if stopped and not (reached and trajectory == side):
                reason, exit_price = 1, price - side * stop
                if opening is not None and side * (opening[i] - exit_price) < 0:
                    exit_price = opening[i]
            elif reached:
                reason, exit_price = 2, price + side * target
            elif last[i]:
                reason, exit_price = 0, close[i]
            else:
                # Compacta só as posições que sobrevivem à barra, preservando a ordem.
                active[remaining] = entry
                remaining += 1
                position += side
                floating += side * (close[i] - price) // tick_size * tick_value
                continue

            # Um contrato por lote. As distâncias sempre têm um número inteiro de ticks.
            gross = side * (exit_price - price) // tick_size * tick_value
            realized += gross
            wins += gross > cost
            ambiguous += stopped and reached
            if detailed:
                ledger[count, 0] = entry
                ledger[count, 1] = i
                ledger[count, 2] = side
                ledger[count, 3] = exit_price
                ledger[count, 4] = reason
                ledger[count, 5] = stopped and reached
                ledger[count, 6] = gross
            count += 1

        opened = remaining
        # Entrada no fechamento, depois de testar as saídas das posições anteriores.
        if opening is None and sides[i] and not last[i] and opened < limit:
            active[opened] = i
            opened += 1
            position += sides[i]
            realized -= cost
        max_open = max(max_open, opened)
        pnl = realized + floating
        peak = max(peak, pnl)
        max_dd = max(max_dd, peak - pnl)
        if last[i]:
            day_peak = max(day_peak, pnl)
            day_dd = max(day_dd, day_peak - pnl)
        if detailed:
            marks[i, 0] = opened
            marks[i, 1] = position
            marks[i, 2] = pnl
            marks[i, 3] = peak - pnl
            if missing_after is not None and missing_after[i] and opened:
                # A última marca observável mantém os lotes em aberto. Nunca
                # substituímos uma zeragem programada ausente pelo preço anterior.
                marks = marks[:i + 1]
                break

    return ledger[:count], marks, (count, wins, realized, max_dd, day_dd, max_open, ambiguous)
