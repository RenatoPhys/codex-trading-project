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
TRAJECTORIES = {None: 0, "expiracao": 0, "estresse": 2, "maxima": 1, "minima": -1}
M5 = pd.Timedelta(minutes=5)


class ExecucaoIndeterminada(ValueError):
    """Lacuna com lotes abertos. O livro parcial contém apenas os encerrados."""

    def __init__(self, expected, partial, positions):
        super().__init__(f"Execução indeterminada em {expected}, {len(positions)} lote(s) aberto(s).")
        self.expected = expected
        self.partial = partial
        self.positions = positions


def _schedule(index, liquidation):
    """Associa a cada M5 o início da barra de zeragem programada do seu pregão."""
    stamps = pd.DatetimeIndex(liquidation)
    days = stamps.normalize()
    if stamps.tz or stamps.hasnans or not days.is_unique or not stamps.equals(stamps.floor("5min")):
        raise ValueError("Informe uma zeragem por data, na grade M5 local e sem fuso.")
    locations = days.get_indexer(index.normalize())
    if (locations < 0).any():
        raise ValueError("Cada dia observado precisa de uma zeragem programada.")
    return stamps.take(locations)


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
    """Prepara os preços uma vez para todas as famílias da fábrica.

    Sem trajetória, reproduz o legado. Na abertura, 'expiracao' exige o próximo
    M5 exato, 'estresse' também antecipa gaps e mantém stop por lote. 'maxima'
    e 'minima' resolvem ambiguidades pelo primeiro extremo comum aos lotes.

    liquidation recebe timestamps locais de início do último M5 programado por
    dia, com saída no fechamento. Sem calendário, a zeragem observada é apenas
    uma hipótese retrospectiva e lacunas dentro de posições ficam sem validação.
    """

    def __init__(self, bars, asset="WIN", *, trajectory=None, liquidation=None):
        if trajectory not in TRAJECTORIES:
            raise ValueError("Use trajetória expiracao, estresse, maxima ou minima.")
        if liquidation is not None and trajectory is None:
            raise ValueError("A zeragem programada exige uma trajetória de abertura.")
        self.bars = _validate_bars(bars, asset)
        self.asset = asset
        self.cost = COSTS[asset]
        self.index = self.bars.index
        self.last = ~self.index.normalize().duplicated(keep="last")
        self.trajectory = trajectory
        self.missing_after = None
        if trajectory is not None:
            gap = self.last.copy()
            gap[:-1] |= (self.index[1:] - self.index[:-1]) != M5
            self.expire = gap
            if liquidation is not None:
                scheduled = _schedule(self.index, liquidation)
                self.last = self.index == scheduled
                self.expire = gap | (self.index >= scheduled)
                self.missing_after = gap & (self.index < scheduled)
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
        sides, expired = self.prepare_sides(signals.to_numpy(dtype=np.int8), execution)
        trades, marks = self.execute_arrays(sides, stop, target, limit, execution, expired=expired)
        return self._result(trades, marks, sides, expired, execution, limit)

    def prepare_sides(self, signals, execution="abertura"):
        """Alinha eventos M5 validados às entradas e identifica recusas na barra do sinal."""
        if signals.shape != self.close.shape:
            raise ValueError("Informe um sinal por barra M5.")
        if execution not in ("abertura", "fechamento"):
            raise ValueError("Use abertura ou fechamento.")
        if self.trajectory is not None and execution != "abertura":
            raise ValueError("A execução auditada exige abertura.")
        sides = np.array(signals, dtype=np.int8, copy=True)
        if self.trajectory is None:
            expired = np.zeros(len(sides), dtype=bool)
            sides[self.last] = 0
        else:
            expired = self.expire & (sides != 0)
            sides[self.expire] = 0
        if execution == "abertura":
            sides = np.roll(sides, 1)  # O último sinal de cada dia já está zerado.
        return sides, expired

    def execute_arrays(self, sides, stop, target, limit=None, execution="abertura", *, expired=None):
        """Reutiliza as entradas de prepare_sides. Devolve livro e marcas do kernel."""
        if sides.shape != self.close.shape:
            raise ValueError("Informe uma decisão por barra M5.")
        if execution != "abertura" and (execution != "fechamento" or self.trajectory is not None):
            raise ValueError("Execução incompatível com a trajetória.")
        if limit is not None and (type(limit) is not int or not 1 <= limit <= 288):
            raise ValueError("O limite deve ser de 1 a 288 ou null.")
        validate_distance(stop, self.asset)
        validate_distance(target, self.asset)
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
            self.open if execution == "abertura" else None,
            limit or 288,
            self.tick_size,
            self.tick_value,
            TRAJECTORIES[self.trajectory],
            self.missing_after,
        )
        if marks[-1, 0]:
            partial = self._result(trades, marks, sides, expired, execution, limit)
            n = len(marks)
            pending = (sides[:n] != 0) & ~partial.curve.descartados.to_numpy()
            pending[trades[:, 0]] = False
            entries = np.flatnonzero(pending)
            gross = sides[entries] * (self.close[n - 1] - self.open[entries]) // self.tick_size
            positions = pd.DataFrame({
                "entrada": self.index.take(entries),
                "lado": sides[entries],
                "preco_entrada": self.open[entries] / self.scale,
                "liquido_marcado": gross * self.tick_value - self.cost,
            })
            raise ExecucaoIndeterminada(self.index[n - 1] + M5, partial, positions)
        return trades, marks

    def _result(self, trades, marks, sides, expired, execution, limit):
        prices = self.open if execution == "abertura" else self.close
        n = len(marks)
        result = build_result(self.index[:n], self.close[:n], trades, marks, prices, self.asset)
        if execution == "abertura":
            # Um lote pode abrir e encerrar na mesma barra, antes da marcação.
            previous = np.roll(marks[:, 0], 1)
            previous[0] = 0
            accepted = (sides[:n] != 0) & (previous < (limit or 288))
        else:
            accepted = np.zeros(n, dtype=bool)
            accepted[trades[:, 0]] = True
        result.curve["descartados"] = (sides[:n] != 0) & ~accepted
        if execution == "abertura":
            result.curve["pico_barra"] = previous + accepted
        if self.trajectory is not None and expired is not None:
            result.curve["expirados"] = expired[:n]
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
