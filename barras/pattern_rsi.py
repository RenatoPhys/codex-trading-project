"""WIN M5. Padrões da solução 6, série s1, de grand_strategy_pattern.ipynb."""

from dataclasses import dataclass
from datetime import date
from numbers import Real
from typing import Optional

import numpy as np
import pandas as pd

from . import _pattern_numba as kernel
from .lotes import BUFFER, COST, INITIAL, build_result, validate_win
from .motor import Result

WINDOW = 9
LOWER, UPPER = 40, 65
HOURS = (10, 11, 16, 17)
STOP, TARGET = 400, 1500


@dataclass(frozen=True)
class Params:
    """Uma configuração. Stop e alvo em pontos de WIN."""

    window: int = WINDOW
    lower: float = LOWER
    upper: float = UPPER
    stop: int = STOP
    target: int = TARGET
    hours: tuple[int, ...] = HOURS

    def __post_init__(self):
        if type(self.window) is not int or not 2 <= self.window < 2**31:
            raise ValueError("A janela deve ser um inteiro de pelo menos 2 barras.")
        if any(isinstance(x, bool) or not isinstance(x, Real) for x in (self.lower, self.upper)):
            raise ValueError("Use cortes numéricos para o RSI.")
        if not 0 <= self.lower < self.upper <= 100:
            raise ValueError("O RSI exige 0 ≤ lower < upper ≤ 100.")
        for distance in (self.stop, self.target):
            if type(distance) is not int or not 0 < distance < 2**31 or distance % 5:
                raise ValueError("Stop e alvo devem ser múltiplos inteiros positivos de 5.")
        if (
            not isinstance(self.hours, (list, tuple))
            or not self.hours
            or any(type(h) is not int or not 0 <= h <= 17 for h in self.hours)
        ):
            raise ValueError("Informe horas inteiras de sinal até as 17h.")
        object.__setattr__(self, "hours", tuple(self.hours))


def _hours(index):
    # Índice 24 é reservado para barras fora da janela limite do notebook.
    hour = index.hour.to_numpy(dtype=np.int64, copy=True)
    hour[(hour == 17) & (index.minute >= 50)] = 24
    return hour


def _allowed(hours):
    allowed = np.zeros(25, dtype=bool)
    allowed[list(hours)] = True
    return allowed


def wilder_rsi(close: pd.Series) -> pd.Series:
    """RSI contínuo, preenchido com zero no aquecimento como no notebook."""
    return pd.Series(kernel.rsi(close.to_numpy(dtype=float), WINDOW), index=close.index)


def entry_signals(close: pd.Series, params: Params = Params()) -> pd.Series:
    """Cada sinal adiciona uma operação independente no fechamento da barra."""
    prices = close.to_numpy(dtype=float)
    sides = kernel.signals(
        prices, kernel.rsi(prices, params.window), _hours(close.index),
        _allowed(params.hours), float(params.lower), float(params.upper)
    )
    return pd.Series(sides, index=close.index, dtype="int64")


class PatternRSI:
    """Prepara o histórico uma vez e reutiliza o último RSI e os últimos sinais."""

    def __init__(self, bars: pd.DataFrame, *, start: Optional[date] = None):
        bars = validate_win(bars)
        self._offset = 0 if start is None else int(bars.index.searchsorted(pd.Timestamp(start)))
        self.index = bars.index[self._offset :]
        if self.index.empty:
            raise ValueError("Sem barras no período solicitado.")

        self._close = np.ascontiguousarray(bars.close, dtype=np.int64)
        self._high = np.ascontiguousarray(bars.high, dtype=np.int64)[self._offset :]
        self._low = np.ascontiguousarray(bars.low, dtype=np.int64)[self._offset :]
        self._hour = _hours(bars.index)
        self._last = ~self.index.normalize().duplicated(keep="last")
        self._sessions = int(self._last.sum())
        self._window = self._key = None

    def _simulate(self, params, detailed):
        # O histórico anterior ao início aquece o RSI, mas não abre posições.
        if params.window != self._window:
            self._indicator = kernel.rsi(self._close, params.window)
            self._window = params.window
        key = (params.window, params.lower, params.upper, params.hours)
        if key != self._key:
            self._sides = kernel.signals(
                self._close,
                self._indicator,
                self._hour,
                _allowed(params.hours),
                float(params.lower),
                float(params.upper),
            )[self._offset :]
            self._key = key

        return kernel.execute(
            self._high,
            self._low,
            self._close[self._offset :],
            self._sides,
            self._last,
            params.stop,
            params.target,
            BUFFER,
            COST,
            detailed,
        )

    def metrics(self, params: Params = Params()) -> dict:
        """Discovery sem criar DataFrames, livro de operações ou curva por barra."""
        _, _, stats = self._simulate(params, False)
        count, wins, net, dd, daily_dd, max_open, ambiguous = stats
        return {
            "primeiro_dia": str(self.index[0].date()),
            "ultimo_dia": str(self.index[-1].date()),
            "sessoes": self._sessions,
            "operacoes": count,
            "vencedoras": wins,
            "bruto": float(net + count * COST),
            "taxas": float(count * COST),
            "slippage": 0.0,
            "liquido": float(net),
            "drawdown_maximo": float(dd),
            "barras_faltantes_por_dia_excluido": {},
            "drawdown_maximo_diario": daily_dd,
            "max_abertas": max_open,
            "ambiguas": ambiguous,
            "capital_final": INITIAL + net,
        }

    def run(self, params: Params = Params()) -> Result:
        """Materializa as operações por ordem de entrada e a curva por fechamento."""
        trades, marks, _ = self._simulate(params, True)
        close = self._close[self._offset :]
        return build_result(self.index, close, trades, marks, close)


def pattern_rsi(
    bars: pd.DataFrame, *, start: Optional[date] = None, params: Params = Params()
) -> Result:
    """Atalho para um único backtest completo."""
    return PatternRSI(bars, start=start).run(params)


def drawdown(pnl):
    return pnl.cummax().clip(lower=0) - pnl


def reports(result: Result):
    """Calcula os dois drawdowns com o pico reiniciado a cada virada de ano."""
    curve = result.curve
    grouped = curve.groupby(curve.index.normalize())
    daily = grouped[["acumulado", "capital"]].last()
    daily["max_abertas"] = grouped.abertas.max()
    daily["drawdown"] = drawdown(daily.acumulado)
    daily["liquido"] = daily.acumulado.diff().fillna(daily.acumulado).astype(int)
    daily["acumulado_ano"] = daily.liquido.groupby(daily.index.year).cumsum()
    days = pd.DatetimeIndex(result.trades.entrada).normalize()
    daily["operacoes"] = days.value_counts().reindex(daily.index, fill_value=0)
    annual = daily.groupby(daily.index.year).agg(
        liquido=("liquido", "sum"),
        operacoes=("operacoes", "sum"),
        max_abertas=("max_abertas", "max"),
        pregoes=("capital", "size"),
    )
    annual.index.name = "ano"
    annual["dd_diario"] = daily.groupby(daily.index.year).acumulado_ano.apply(
        lambda series: drawdown(series).max()
    )
    # O saldo de referência é o anterior à primeira barra, que já pode ter custos.
    changes = curve.acumulado.diff().fillna(curve.acumulado)
    annual["dd_5min"] = changes.groupby(curve.index.year).apply(
        lambda series: drawdown(series.cumsum()).max()
    )
    return daily, annual
