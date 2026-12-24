"""Decomposição retrospectiva das mudanças de execução, com e sem nova seleção."""

import json
from dataclasses import dataclass
from itertools import product

import numpy as np
import pandas as pd

from .auditoria import STRESS
from .fabrica import USES_WIN, signal_grid, validate
from .lotes import Lotes
from .tempos import OHLC, agregar

# Cada efeito é medido contra a etapa anterior, com duas trajetórias alternativas.
PREVIOUS = dict(legado="legado", extremos="legado", expiracao="extremos",
                estresse="expiracao", maxima="estresse", minima="estresse")


@dataclass
class Year:
    params: str
    book: np.ndarray
    balance: np.ndarray
    expired: int
    peak: int
    net_peak: int


def changes(before, after):
    """Um lote por entrada. A marca de ambiguidade por si só não altera uma execução."""
    common, old, new = np.intersect1d(before[:, 0], after[:, 0], assume_unique=True, return_indices=True)
    cols = [1, 2, 3, 4, 6]  # saída, lado, preço, motivo e bruto. Mesma abertura M5 por entrada.
    altered = (before[old][:, cols] != after[new][:, cols]).any(axis=1).sum()
    return len(after)-len(common), len(before)-len(common), int(altered)


def _year(params, ledger, marks, expired, start, end):
    book = ledger[(ledger[:, 0] >= start) & (ledger[:, 0] < end)]
    balance = marks[start:end, 2] - marks[start-1, 2]
    peak = marks[start-1:end-1, 0].copy()
    peak[book[:, 0] - start] += 1
    return Year(params, book, balance, int(expired[start:end].sum()),
                int(peak.max()), int(abs(marks[start:end, 1]).max()))


def _select(engine, grid, limit, plan, cuts, fixed, legacy_train):
    """Retém só os blocos anuais das duas seleções. O ranking só usa o prefixo de treino."""
    frozen, selected, ranks = {}, {}, {}
    for key, (sides, expired), stop, target in grid:
        ledger, marks = engine.execute_arrays(sides, stop, target, limit, expired=expired)
        # O livro está em ordem de saída. Os lotes nunca atravessam o ano.
        counts = np.searchsorted(ledger[:, 1], [a for a, _ in cuts.values()])
        for (year, (start, end)), count in zip(cuts.items(), counts):
            net = int(marks[start-1, 2])
            dd = int(marks[:start, 3].max())
            if legacy_train is not None and legacy_train.get((year, key)) != (count, net, dd):
                raise ValueError(f"Treino legado divergente em {year}, {key}.")
            chosen = key == fixed[year]
            eligible = count >= plan["min_operacoes"] and net > 0 and dd > 0
            if eligible:
                rank = (-net/dd, -net, key)
            wins = eligible and (year not in ranks or rank < ranks[year])
            if chosen or wins:
                result = _year(key, ledger, marks, expired, start, end)
                if chosen:
                    frozen[year] = result
                if wins:
                    ranks[year], selected[year] = rank, result
    for year, (start, end) in cuts.items():
        cash = Year("", np.empty((0, 7), dtype=np.int64), np.zeros(end-start, dtype=np.int64), 0, 0, 0)
        if fixed[year] and year not in frozen:
            raise ValueError(f"Escolha arquivada fora da grade em {year}.")
        frozen.setdefault(year, cash)
        selected.setdefault(year, cash)
        if legacy_train is not None and selected[year].params != fixed[year]:
            raise ValueError(f"Seleção legada divergente em {year}.")
    return {"congelada": frozen, "refeita": selected}


def _grid(engine, signals, plan):
    for params, events in signals:
        if not events.isin([-1, 0, 1]).all():
            raise ValueError("Evento inválido.")
        data = engine.prepare_sides(events.to_numpy(dtype=np.int8))
        for stop, target in product(plan["stops"], plan["alvos"]):
            key = json.dumps(dict(**params, stop=stop, target=target), sort_keys=True, separators=(",", ":"))
            yield key, data, stop, target


def _verify_book(engine, original, ledger):
    price = engine.open[ledger[:, 0]] / engine.scale
    expected = np.column_stack([engine.index.get_indexer(original.entrada),
        engine.index.get_indexer(original.saida), original.lado, original.preco_saida*engine.scale,
        original.motivo.map({"fim_dia": 0, "stop": 1, "alvo": 2}), original.ambigua, original.bruto])
    if (not np.array_equal(ledger, expected) or not np.array_equal(price, original.preco_entrada)):
        raise ValueError("O livro legado não foi reproduzido.")


def _dd(balance):
    return int((np.maximum.accumulate(balance.clip(min=0)) - balance).max())


def _report(engine, plan, versions, cuts, original):
    rows, daily, stats, books = [], {}, {}, {}
    first = next(iter(cuts.values()))[0]
    closes = np.flatnonzero(engine.last[first:])
    for version, control in PREVIOUS.items():
        for selection, results in versions[version].items():
            ledger = np.concatenate([results[y].book for y in cuts])
            ledger = ledger[ledger[:, 0].argsort()]
            if version == "legado":
                _verify_book(engine, original, ledger)
            entries = np.zeros(len(engine.index)-first, dtype=np.int64)
            entries[ledger[:, 0]-first] = 1
            # Uma escolha de um ano tardio pode aparecer antes na grade que a do ano anterior.
            base = np.concatenate([np.diff(results[y].balance, prepend=0) for y in cuts])
            if int(base.sum()) != int(ledger[:, 6].sum()) - engine.cost * len(ledger):
                raise ValueError("Livro e curva reexecutados não reconciliam.")
            for extra in [0, *plan["extras"]]:
                cost = round(engine.cost + extra, 2)
                net_flow = base * 100 - entries * round(extra * 100)
                if cost == STRESS[engine.asset]:
                    daily[version, selection] = np.diff(net_flow.cumsum()[closes], prepend=0) / 100
                for year in [*cuts, "Total"]:
                    if year == "Total":
                        book, path = ledger, net_flow.cumsum()
                        params = ""
                        parts = results.values()
                    else:
                        start, end = cuts[year]
                        part = results[year]
                        book, path = part.book, net_flow[start-first:end-first].cumsum()
                        params, parts = part.params, [part]
                    key = (version, selection, year)
                    if not extra:
                        books[key] = book
                    previous = (control, selection, year)
                    if not extra:
                        created, removed, altered = changes(books[previous], book)
                        stats[key] = dict(versao=version, comparador=control, selecao=selection,
                            ano=year, parametros=params, operacoes=len(book),
                            criadas=created, eliminadas=removed, alteradas=altered,
                            expirados=sum(p.expired for p in parts), ambiguas=int(book[:, 5].sum()),
                            pico_bruto=max(p.peak for p in parts), pico_liquido_fechamento=max(p.net_peak for p in parts),
                            bruto=int(book[:, 6].sum()), custo_equilibrio=book[:, 6].mean() if len(book) else np.nan,
                            **{name: int(book[book[:, 4] == code, 6].sum())
                               for code, name in enumerate(["bruto_fim_dia", "bruto_stop", "bruto_alvo"])})
                    net, dd = int(path[-1]) / 100, _dd(path) / 100
                    stats[key, cost] = net, dd
                    old, old_dd = stats[previous, cost]
                    initial, initial_dd = stats[("legado", selection, year), cost]
                    rows.append(dict(**stats[key], custo_total=cost, liquido=net, dd_m5=dd,
                                     delta_liquido=round(net-old, 2), delta_dd=round(dd-old_dd, 2),
                                     vs_legado=round(net-initial, 2), dd_vs_legado=round(dd-initial_dd, 2)))
    return rows, daily


def replay(folder, plan, prices, archive):
    """Reexecuta planos validados. A última barra observada é só uma sensibilidade."""
    _, end, _ = validate(plan)
    if plan["execucao"] != "abertura":
        raise ValueError("A auditoria requer planos de abertura.")
    asset = plan.get("ativo", "WIN")
    engines = {v: Lotes(prices[asset], asset, trajectory=None if v == "legado" else v)
               for v in PREVIOUS if v != "extremos"}
    base = engines["legado"]
    engines["extremos"] = base
    years = range(plan["primeiro_teste"], end.year+1)
    split = base.index.searchsorted([pd.Timestamp(y,1,1) for y in [*years, years[-1]+1]])
    cuts = dict(zip(years, zip(split, split[1:])))
    minutes = plan.get("minutos", 5)
    daily = base.bars.groupby(base.index.normalize()).agg(OHLC)
    bars = agregar(base.bars, minutes)
    context = agregar(base.bars, minutes, auditar_extremos=True)
    win = agregar(prices["WIN"], minutes) if USES_WIN & plan["estrategias"].keys() else None
    annual, book, train, summary = archive
    for name in plan["estrategias"]:
        original = list(signal_grid(base, plan, name, win, bars=bars, daily=daily))
        updated = original
        if name in ("varre_canal", "exaustao_dia"):
            updated = list(signal_grid(base, plan, name, win, bars=context, daily=daily))
        for limit in plan["limites"]:
            label = str(limit or "livre")
            ident = f"{folder}/{name}/{label}"

            def subset(df):
                return df[(df.estrategia == name) & (df.limite == label)]

            fixed = subset(annual).query("extra == 0").set_index("ano").parametros.fillna("")
            expected = {(r.ano_teste, r.parametros): (r.operacoes, r.liquido, r.drawdown)
                        for r in subset(train).itertuples()}
            variants = {}
            for mode in PREVIOUS:
                if mode == "extremos" and updated is original:
                    variants[mode] = variants["legado"]
                    continue
                engine = engines[mode]
                events = original if mode == "legado" else updated
                grid = _grid(engine, events, plan)
                variants[mode] = _select(engine, grid, limit, plan, cuts, fixed,
                                         expected if mode == "legado" else None)
            rows, series = _report(base, plan, variants, cuts, subset(book).sort_values("entrada"))
            legacy = {(r["ano"], r["custo_total"]): (r["liquido"], r["dd_m5"])
                      for r in rows if r["versao"] == "legado"}
            for frame in (subset(annual), subset(summary)):
                for r in frame.itertuples():
                    if legacy[getattr(r, "ano", "Total"), r.custo_total] != (r.liquido, r.drawdown):
                        raise ValueError(f"Resultado legado divergente em {ident}.")
            yield ident, rows, series
