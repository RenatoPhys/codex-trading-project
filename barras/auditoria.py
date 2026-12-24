"""Conciliação e inferência conjunta das políticas anuais da fábrica."""

import hashlib
import json
from itertools import product

import numpy as np
import pandas as pd

from .fabrica import USES_WIN, validate
from .lotes import COSTS, SLIPPAGE
from .motor import point_cents

STRESS = {"WIN": 6, "WDO": 21}
SEED = 20261223
REPLICAS = 5000
BLOCKS = (10, 5, 20)


def limites(matrix, block, replicas=REPLICAS, seed=SEED):
    """Limite inferior unilateral simultâneo. Colunas constantes ficam sem estimativa."""
    data = matrix.to_numpy(dtype=float)
    n, k = data.shape
    if (not matrix.index.is_unique or not matrix.index.is_monotonic_increasing
            or not matrix.columns.is_unique or not np.isfinite(data).all()
            or not 0 < block <= n or not k or replicas < 2):
        raise ValueError("Matriz incompleta, duplicada, fora de ordem ou amostra insuficiente.")
    # Mesmos inícios circulares em todas as colunas, inclusive no bloco final truncado.
    active = np.ptp(data, axis=0) > 0
    result = pd.Series(np.nan, index=matrix.columns)
    if not active.any():
        return result
    x = data[:, active]
    means = x.mean(axis=0)
    prefix = np.vstack([np.zeros(x.shape[1]), np.vstack([x, x[:block]]).cumsum(axis=0)])
    full, rest = divmod(n, block)
    rng = np.random.default_rng(seed)
    sampled = np.empty((replicas, x.shape[1]))
    for i in range(0, replicas, 64):
        batch = sampled[i:i + 64]
        starts = rng.integers(n, size=(len(batch), full + bool(rest)))
        idx = starts[:, :full]
        batch[:] = (prefix[idx + block] - prefix[idx]).sum(axis=1)
        if rest:
            tail = starts[:, -1]
            batch += prefix[tail + rest] - prefix[tail]
    centered = sampled / n - means
    se = centered.std(axis=0, ddof=1)
    ok = se > 0
    if ok.any():
        maximum = (centered[:, ok] / se[ok]).max(axis=1)
        critical = np.quantile(maximum, .95)
        result.loc[result.index[active][ok]] = means[ok] - critical * se[ok]
    return result


def diagnostico(matrix, replicas=REPLICAS, seed=SEED):
    bands = {f"li95_dia_b{b}": limites(matrix, b, replicas, seed) for b in BLOCKS}
    balance = matrix.cumsum()
    dd = balance.cummax().clip(lower=0) - balance
    annual = matrix.groupby(matrix.index.year).sum()
    ordered = np.sort(matrix.to_numpy(), axis=0)
    # Conta também o período final ainda não recuperado.
    time = np.arange(1, len(dd) + 1)[:, None]
    recent = np.maximum.accumulate(np.where(dd == 0, time, 0), axis=0)
    return pd.DataFrame(dict(
        liquido=matrix.sum(), media_dia=matrix.mean(), dias_com_resultado=matrix.ne(0).sum(),
        dd_diario=dd.max(), maior_periodo_abaixo_pico=(time - recent).max(axis=0),
        pior_dia=matrix.min(), media_piores_5pct=ordered[:int(np.ceil(.05*len(dd)))].mean(axis=0),
        sem_melhor_ano=matrix.sum() - annual.max(),
        sem_10_melhores=matrix.sum() - ordered[-10:].clip(min=0).sum(axis=0), **bands,
    ))


def conferir_diario(book, days, dates, extra):
    """Ausência de uma data nunca equivale a uma linha de caixa."""
    if not pd.DatetimeIndex(days.data).equals(dates):
        raise ValueError("Datas do diário divergentes.")
    grouped = book.groupby(book.entrada.dt.normalize()).liquido
    counts = grouped.size().reindex(dates, fill_value=0).to_numpy()
    net = grouped.sum().reindex(dates, fill_value=0).to_numpy() * 100 - counts * round(extra * 100)
    if (counts.sum() != len(book) or not np.array_equal(counts, days.operacoes)
            or not np.array_equal(net / 100, days.liquido)
            or not np.array_equal(net.cumsum() / 100, days.acumulado)):
        raise ValueError("Livro, diário, custos ou acumulado divergentes.")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(frame):
    return hashlib.sha256(pd.util.hash_pandas_object(frame, index=True).to_numpy().tobytes()).hexdigest()


def _tables(folder):
    for name in ("resumo", "anual", "diario", "operacoes", "treino"):
        frame = pd.read_csv(folder / f"{name}.csv", dtype={"limite": str})
        for col in ("entrada", "saida", "data"):
            if col in frame:
                frame[col] = pd.to_datetime(frame[col])
        yield frame


def check_pilot(pilot, expanded):
    plan, other = [read_json(d / "plano.json") for d in (pilot, expanded)]
    small, large = plan.pop("estrategias"), other.pop("estrategias")
    if plan != other or any(large.get(k) != v for k, v in small.items()):
        raise ValueError("Piloto diferente da grade ampliada.")
    for a, b in zip(_tables(pilot), _tables(expanded)):
        subset = b.loc[b.estrategia.isin(small), a.columns].reset_index(drop=True)
        pd.testing.assert_frame_equal(a, subset, check_exact=True, check_dtype=False)


def _choices(train, plan, years, annual):
    if (train.duplicated(["ano_teste", "parametros"]).any()
            or not (pd.to_datetime(train.fim).dt.year < train.ano_teste).all()):
        raise ValueError("Treino duplicado ou com vazamento de datas.")
    valid = (train.operacoes >= plan["min_operacoes"]) & (train.liquido > 0) & (train.drawdown > 0)
    eligible = train[valid].copy()
    eligible["ratio"] = eligible.liquido / eligible.drawdown
    best = eligible.sort_values(["ratio", "liquido", "parametros"], ascending=[False, False, True])
    best = best.drop_duplicates("ano_teste")
    params = best.set_index("ano_teste").parametros.reindex(years).fillna("")
    if (not valid.equals(train.elegivel) or not np.array_equal(train.index.isin(best.index), train.escolhida)
            or not annual.parametros.fillna("").eq(annual.ano.map(params)).all()):
        raise ValueError("Seleção anual incompatível com o treino.")


def archive(folder, prices=None):
    """Valida uma rodada da pesquisa H14–H26. Retorna metadados, diários e tabelas do replay."""
    plan, origin = [read_json(folder / f"{name}.json") for name in ("plano", "origem")]
    start, end, sizes = validate(plan)
    asset = plan.get("ativo", "WIN")
    years = list(range(plan["primeiro_teste"], end.year + 1))
    cost, stress = COSTS[asset], STRESS[asset]
    extras = [0, *plan["extras"]]
    if (plan["execucao"] != "abertura" or stress-cost not in extras
            or cost != origin["custo_base"] or origin["serie"] != f"{asset} M5"
            or plan.get("minutos", 5) != origin.get("minutos_sinal", 5)):
        raise ValueError(f"Execução, ativo ou custos incompatíveis em {folder}.")
    if USES_WIN & sizes.keys() and not origin.get("referencia_win"):
        raise ValueError(f"Falta origem da referência WIN em {folder}.")
    summary, annual, daily, book, train = _tables(folder)
    dates = pd.DatetimeIndex(daily.data.unique()).sort_values()
    if (sorted(dates.year.unique()) != years or dates.max().date() > end
            or dates.min().date() < start):
        raise ValueError("Período do diário incompatível com o plano.")
    if prices is not None:
        for symbol, record in [(asset, origin), ("WIN", origin.get("referencia_win"))]:
            if record is None:
                continue
            bars = prices[symbol]
            if len(bars) != record["barras"] or digest(bars) != record["dados_sha256"]:
                raise ValueError(f"Hash ou contagem de {symbol} divergente em {folder}.")
            if not dates.equals(bars.index[bars.index.year >= years[0]].normalize().unique()):
                raise ValueError(f"Calendário divergente em {folder} para {symbol}.")
    keys = ["estrategia", "limite"]
    policies = list(product(sizes, [str(x or "livre") for x in plan["limites"]]))
    for frame in (summary, annual, daily, train, book):
        labels = set(frame.groupby(keys).groups)
        if labels - set(policies) or (frame is not book and len(labels) != len(policies)):
            raise ValueError(f"Políticas divergentes em {folder}.")
        if "extra" in frame and ("custo_total" not in frame or not frame.custo_total.eq((cost+frame.extra).round(2)).all()):
            raise ValueError(f"Custos divergentes em {folder}.")
    if (book.duplicated(keys + ["entrada"]).any() or not book.lado.isin([-1, 1]).all()
            or not book.entrada.dt.normalize().equals(book.saida.dt.normalize())
            or (book.saida < book.entrada).any() or not book.slippage.eq(SLIPPAGE[asset]).all()
            or not (book.taxas + book.slippage).eq(cost).all()
            or not book.liquido.eq(book.bruto - cost).all()
            or not (book.bruto * 100).eq((book.preco_saida-book.preco_entrada) * book.lado
                                         * point_cents(asset, None)).all()):
        raise ValueError(f"Livro inválido em {folder}.")
    grouped = [dict(tuple(frame.groupby(keys))) for frame in (summary, annual, daily, train, book)]
    rows, curves = {}, {}
    for name, limit in policies:
        key = (name, limit)
        sums, years_df, days, tr = [g[key] for g in grouped[:4]]
        orders = grouped[4].get(key, book.iloc[:0])
        ident = f"{folder.name}/{name}/{limit}"
        if (sorted(sums.extra) != sorted(extras)
                or sorted(zip(years_df.ano, years_df.extra)) != sorted(product(years, extras))
                or len(days) != len(dates)*len(extras)
                or not tr.groupby("ano_teste").size().reindex(years).eq(sizes[name]//len(plan["limites"])).all()):
            raise ValueError(f"Grade ou cobertura incompleta em {ident}.")
        _choices(tr, plan, years, years_df)
        for row in sums.itertuples():
            subset = days[days.extra == row.extra]
            yearly = years_df[years_df.extra == row.extra].set_index("ano").sort_index()
            conferir_diario(orders, subset, dates, row.extra)
            totals = subset.groupby(dates.year)[["operacoes", "liquido", "descartados"]].sum().round(2)
            if (not np.array_equal(totals, yearly[totals.columns])
                    or any(round(totals[col].sum(), 2) != getattr(row, col) for col in totals)
                    or yearly.parametros.count() != row.anos_ativos
                    or yearly.liquido.gt(0).sum() != row.anos_positivos
                    or subset.pico_contratos.max() != row.pico_contratos):
                raise ValueError(f"Anual ou resumo divergente em {ident}.")
            if row.extra == stress-cost:
                curves[ident] = subset.liquido.to_numpy()
                rows[ident] = dict(rodada=folder.name, ativo=asset, minutos=plan.get("minutos", 5),
                    estrategia=name, limite=limit, custo_total=stress, operacoes=len(orders),
                    anos_selecionados=row.anos_ativos, anos_operados=int(yearly.operacoes.gt(0).sum()),
                    dias_operados=int(subset.operacoes.gt(0).sum()), bruto=orders.bruto.sum(),
                    taxas=orders.taxas.sum(), slippage=orders.slippage.sum(),
                    custo_equilibrio=orders.bruto.mean(), folga=orders.bruto.mean()-stress,
                    liquido_base=orders.liquido.sum(), dd_m5=row.drawdown, pico_bruto=row.pico_contratos)
    return pd.DataFrame.from_dict(rows, orient="index"), pd.DataFrame(curves, index=dates), (annual, book, train, summary)
