"""Seleção anual por família, para motores intradiários que zeram todo pregão."""

import json

import numpy as np
import pandas as pd

from .motor import Result


def _flow(result: Result):
    """Variação por barra em centavos. Cada operação paga o extra na entrada."""
    curve = result.curve
    balance = np.rint(curve.acumulado.to_numpy() * 100).astype("int64")
    trades = result.trades
    entries = curve.index.get_indexer(trades.entrada)
    if (entries < 0).any() or round(trades.liquido.sum() * 100) != balance[-1]:
        raise ValueError("Operações e curva não reconciliam.")
    exposure = curve.get("pico_barra", curve.get("abertas"))
    if exposure is None:
        exposure = curve.posicao.abs()
    return pd.DataFrame(
        {
            "fluxo": np.diff(balance, prepend=0),
            "entradas": np.bincount(entries, minlength=len(curve)),
            "contratos": exposure.to_numpy(),
            "descartados": curve.get("descartados", 0),
        },
        index=curve.index,
    )


def _metrics(block):
    balance = block.fluxo.to_numpy().cumsum()
    peak = np.maximum.accumulate(np.maximum(balance, 0))
    dd = int((peak - balance).max())
    net, count = int(balance[-1]), int(block.entradas.sum())
    return {
        "inicio": block.index[0].date(),
        "fim": block.index[-1].date(),
        "operacoes": count,
        "liquido": net / 100,
        "media_por_operacao": net / (100 * count) if count else np.nan,
        "drawdown": dd / 100,
        "lucro_dd": net / dd if dd else np.nan,
        "pico_contratos": int(block.contratos.max()),
        "descartados": int(block.descartados.sum()),
    }


def walk_forward(simulations, years, min_trades, extras):
    """Consome pares (parâmetros, Result) de uma família. Retém só os testes escolhidos.

    Cada motor calcula causalmente o período inteiro uma vez por configuração.
    Apenas o prefixo anterior a janeiro pode influir na escolha para aquele ano.
    """
    training, winners, selected, ledgers = [], {}, {}, {}
    index = None
    for params, result in simulations:
        flow = _flow(result)
        if index is None:
            index = flow.index
            if index[0].year >= years[0] or set(years) - set(index.year):
                raise ValueError("São necessários dados de treino e de cada ano de teste.")
            cuts = index.searchsorted([pd.Timestamp(y, 1, 1) for y in [*years, years[-1] + 1]])
        elif not index.equals(flow.index):
            raise ValueError("As configurações da família precisam usar as mesmas barras.")

        key = json.dumps(params, sort_keys=True, separators=(",", ":"))
        for year, start, end in zip(years, cuts, cuts[1:]):
            stats = _metrics(flow.iloc[:start])
            eligible = (
                stats["operacoes"] >= min_trades and stats["liquido"] > 0 and stats["drawdown"] > 0
            )
            row = dict(ano_teste=year, parametros=key, **stats, elegivel=eligible, escolhida=False)
            training.append(row)
            if not eligible:
                continue
            rank = (-stats["lucro_dd"], -stats["liquido"], key)
            if year not in winners or rank < winners[year][0]:
                winners[year] = rank, row
                selected[year] = flow.iloc[start:end].copy()
                trades = result.trades
                ledgers[year] = trades.loc[pd.DatetimeIndex(trades.entrada).year == year].copy()

    if index is None:
        raise ValueError("Nenhuma configuração para testar.")
    for year, start, end in zip(years, cuts, cuts[1:]):
        if year in winners:
            winners[year][1]["escolhida"] = True
        else:
            selected[year] = pd.DataFrame(0, index=index[start:end], columns=flow.columns)

    # O teste segue a mesma seleção em todos os cenários de custo.
    annual, totals, daily = [], [], []
    base = pd.concat([selected[year] for year in years])
    for extra in [0, *extras]:
        test = base.assign(fluxo=base.fluxo - round(extra * 100) * base.entradas)
        positive = 0
        for year, block in test.groupby(test.index.year):
            params = winners[year][1]["parametros"] if year in winners else None
            stats = _metrics(block)
            positive += int(stats["liquido"] > 0)
            annual.append(dict(ano=year, extra=extra, parametros=params, **stats))
        totals.append(
            dict(extra=extra, anos_ativos=len(winners), anos_positivos=positive, **_metrics(test))
        )
        days = test.groupby(test.index.normalize()).agg(
            fluxo=("fluxo", "sum"),
            operacoes=("entradas", "sum"),
            pico_contratos=("contratos", "max"),
            descartados=("descartados", "sum"),
        )
        days["acumulado"] = days.fluxo.cumsum() / 100
        days["liquido"] = days.pop("fluxo") / 100
        daily.append(days.rename_axis("data").reset_index().assign(extra=extra))

    return {
        "treino": pd.DataFrame(training),
        "anual": pd.DataFrame(annual),
        "resumo": pd.DataFrame(totals),
        "diario": pd.concat(daily, ignore_index=True),
        "operacoes": (
            pd.concat([ledgers[y] for y in sorted(ledgers)], ignore_index=True)
            if ledgers
            else result.trades.iloc[:0].copy()
        ),
    }
