"""Execução de lotes independentes de um contrato de WIN ou WDO em M5."""

import numpy as np
import pandas as pd

from . import _pattern_numba as kernel
from .dados import validate_index, validate_prices
from .motor import STEPS, Result, point_cents

COSTS = {"WIN": 2, "WDO": 11}  # reais por operação completa, debitados na entrada
SLIPPAGE = {"WIN": 0, "WDO": 10}  # parcela já incluída em COSTS
BUFFER = STEPS["WIN"]
COST = COSTS["WIN"]
INITIAL = 5000  # saldo do gráfico s1, sem limite de margem


def validate_distance(value, asset):
    if asset not in COSTS:
        raise ValueError("O motor de lotes aceita WIN e WDO.")
    step = STEPS[asset]
    types = (int,) if asset == "WIN" else (int, float)
    if type(value) not in types or not 0 < value < 2**31 or value % step:
        raise ValueError(f"Use uma distância positiva múltipla de {step} pontos para {asset}.")


def _validate_bars(bars, asset):
    if asset not in COSTS:
        raise ValueError("O motor de lotes aceita WIN e WDO.")
    validate_index(bars)
    bars = validate_prices(bars, step=STEPS[asset])
    if not bars.index.equals(bars.index.floor("5min")):
        raise ValueError("O motor de lotes exige barras na grade de cinco minutos.")
    return bars


def validate_win(bars):
    return _validate_bars(bars, "WIN")


class Lotes:
    """Prepara os preços uma vez para todas as famílias da fábrica."""

    def __init__(self, bars, asset="WIN"):
        self.bars = _validate_bars(bars, asset)
        self.asset = asset
        self.cost = COSTS[asset]
        self.index = self.bars.index
        self.last = ~self.index.normalize().duplicated(keep="last")
        # No kernel, WIN usa pontos e WDO usa meios pontos. Os sinais usam preços nativos.
        self.tick_size, self.scale = STEPS[asset].as_integer_ratio()
        self.tick_value = int(STEPS[asset] * point_cents(asset, None) / 100)
        self.open, self.high, self.low, self.close = (
            np.ascontiguousarray(self.bars[col] * self.scale, dtype=np.int64)
            for col in ("open", "high", "low", "close")
        )

    def run(self, signals, stop, target, limit=None, execution="abertura"):
        """Recebe eventos no fechamento. Cada evento pode abrir um novo lote."""
        if not signals.index.equals(self.index) or not signals.isin([-1, 0, 1]).all():
            raise ValueError("Sinais devem ser -1, 0 ou 1 com o índice das barras.")
        if execution not in ("abertura", "fechamento"):
            raise ValueError("Use abertura ou fechamento.")
        if limit is not None and (type(limit) is not int or not 1 <= limit <= 288):
            raise ValueError("O limite deve ser de 1 a 288 ou null.")
        validate_distance(stop, self.asset)
        validate_distance(target, self.asset)

        sides = signals.to_numpy(dtype=np.int8, copy=True)
        sides[self.last] = 0
        opening = None
        if execution == "abertura":
            sides = np.roll(sides, 1)  # O último sinal de cada dia já está zerado.
            opening = self.open
        trades, marks, _ = kernel.execute(
            self.high,
            self.low,
            self.close,
            sides,
            self.last,
            int(stop * self.scale),
            int(target * self.scale),
            self.tick_size,  # folga de um tick no alvo
            self.cost,
            True,
            opening,
            limit or 288,
            self.tick_size,
            self.tick_value,
        )
        prices = self.open if opening is not None else self.close
        result = build_result(self.index, self.close, trades, marks, prices, self.asset)
        accepted = np.zeros(len(sides), dtype=bool)
        accepted[trades[:, 0]] = True
        result.curve["descartados"] = (sides != 0) & ~accepted
        if opening is not None:
            # Um lote pode abrir e encerrar na mesma barra, antes da marcação.
            result.curve["pico_barra"] = np.roll(marks[:, 0], 1) + accepted
        return result


class LotesWIN(Lotes):
    """Compatibilidade com o motor original de WIN."""

    def __init__(self, bars):
        super().__init__(bars, "WIN")


def build_result(index, close, trades, marks, prices, asset="WIN"):
    entry, exit_, side, price, reason, ambiguous, gross = trades[trades[:, 0].argsort()].T
    entry_price = prices[entry]
    if asset == "WDO":
        entry_price = entry_price * STEPS[asset]
        price = price * STEPS[asset]
        close = close * STEPS[asset]
    ledger = pd.DataFrame(
        {
            "entrada": index.take(entry),
            "saida": index.take(exit_),
            "lado": side,
            "preco_entrada": entry_price,
            "preco_saida": price,
            "motivo": np.array(["fim_dia", "stop", "alvo"], dtype=object)[reason],
            "ambigua": ambiguous.astype(bool),
            "bruto": gross,
            "taxas": COSTS[asset] - SLIPPAGE[asset],
            "slippage": SLIPPAGE[asset],
            "liquido": gross - COSTS[asset],
        }
    )
    opened, position, pnl, dd = marks.T
    curve = pd.DataFrame(
        {
            "fechamento": close,
            "abertas": opened,
            "posicao": position,
            "acumulado": pnl,
            "capital": INITIAL + pnl,
            "drawdown": dd,
        },
        index=index.rename("time"),
    )
    return Result(ledger, curve, {})
