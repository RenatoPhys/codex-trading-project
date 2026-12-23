"""Execução na abertura seguinte. A contabilidade interna usa centavos inteiros."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Callable

import pandas as pd

from .dados import prepare_sessions


# Variação mínima de cotação em pontos. Slippage é dado em múltiplos desse passo.
STEPS = {"WIN": 5, "WDO": 0.5, "BIT": 20}


def point_cents(asset, day):
    if asset == "BIT":
        return 10 if day < pd.Timestamp("2025-06-16") else 1
    return {"WIN": 20, "WDO": 1000}[asset]


@dataclass
class Result:
    trades: pd.DataFrame
    curve: pd.DataFrame
    skipped: dict[str, int]

    def summary(self):
        pnl = self.trades["liquido"]
        return {
            "primeiro_dia": str(self.curve.index[0].date()),
            "ultimo_dia": str(self.curve.index[-1].date()),
            "sessoes": self.curve.index.normalize().nunique(),
            "operacoes": len(pnl),
            "vencedoras": int((pnl > 0).sum()),
            "bruto": round(float(self.trades["bruto"].sum()), 2),
            "taxas": round(float(self.trades["taxas"].sum()), 2),
            "slippage": round(float(self.trades["slippage"].sum()), 2),
            "liquido": float(self.curve["acumulado"].iat[-1]),
            "drawdown_maximo": float(self.curve["drawdown"].max()),
            "barras_faltantes_por_dia_excluido": self.skipped,
        }


def backtest(
    bars: pd.DataFrame,
    strategy: Callable[[pd.DataFrame], pd.Series],
    *,
    asset: str,
    fee: float,
    slippage: int,
    contracts: int = 1,
    minutes: int = 5,
    opening: str = "09:00",
    flatten: str = "17:00",
    skip_incomplete: bool = False,
) -> Result:
    """Aplica alvos de uma sessão. Taxa em R$ e slippage em passos, por lado e contrato."""
    if asset not in STEPS:
        raise ValueError("Ativo inválido. Use WIN, WDO ou BIT.")
    if type(contracts) is not int or contracts < 1:
        raise ValueError("Contratos deve ser um inteiro positivo.")
    if type(slippage) is not int or slippage < 0:
        raise ValueError("Slippage deve ser um inteiro não negativo.")
    cents = Decimal(str(fee)) * 100
    if not cents.is_finite() or cents < 0 or cents != int(cents):
        raise ValueError("Use uma taxa não negativa em reais com até duas casas decimais.")
    fee_side = int(cents) * contracts
    step = STEPS[asset]
    bars, skipped = prepare_sessions(bars, minutes, opening, flatten, step, skip_incomplete)

    trades, marks = [], []
    total = peak = 0
    for day, session in bars.groupby(bars.index.normalize()):
        # O sinal da penúltima barra chegaria na zeragem. Descartamos essa decisão.
        decisions = session.iloc[:-2]
        targets = strategy(decisions.copy())
        if not isinstance(targets, pd.Series) or not targets.index.equals(decisions.index):
            raise ValueError("A estratégia deve devolver uma Series com o mesmo índice.")
        if not targets.isin([-1, 0, 1]).all():
            raise ValueError("Posições-alvo permitidas são -1, 0 e 1.")
        positions = [0, *targets.astype(int).tolist(), 0]
        multiplier = point_cents(asset, day) * contracts
        slip_side = int(slippage * step * multiplier)
        position = 0
        last_price = session.open.iat[0]
        for stamp, price, target in zip(session.index, session.open, positions):
            # Da abertura anterior até esta, o resultado pertence à posição anterior.
            total += int((price - last_price) * multiplier) * position
            last_price = price
            if target != position:
                total -= abs(target - position) * (fee_side + slip_side)
                if position:
                    gross = int((price - entry_price) * multiplier) * position
                    net = gross - 2 * (fee_side + slip_side)
                    trades.append(
                        (
                            entry_time,
                            stamp,
                            position,
                            contracts,
                            entry_price,
                            price,
                            gross / 100,
                            2 * fee_side / 100,
                            2 * slip_side / 100,
                            net / 100,
                        )
                    )
                if target:
                    entry_time, entry_price = stamp, price
                position = target
            peak = max(peak, total)
            marks.append((price, position * contracts, total / 100, (peak - total) / 100))

    ledger = pd.DataFrame(
        trades,
        columns=[
            "entrada",
            "saida",
            "lado",
            "contratos",
            "abertura_entrada",
            "abertura_saida",
            "bruto",
            "taxas",
            "slippage",
            "liquido",
        ],
    )
    curve = pd.DataFrame(
        marks,
        index=bars.index,
        columns=[
            "abertura",
            "posicao",
            "acumulado",
            "drawdown",
        ],
    )
    curve.index.name = "time"
    return Result(ledger, curve, skipped)
