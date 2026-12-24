"""Fábrica WIN e WDO com execução M5. Execute python -m barras.fabrica planos/wdo_m5.json."""

import argparse
import hashlib
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from functools import partial
from itertools import product
from pathlib import Path

import pandas as pd

from .avaliacao import walk_forward
from .candles import compressao, engolfo, falso_rompimento, rejeicao
from .contexto import CONTEXTO
from .dados import DATABASE, load_bars
from .estrategias import reversao, rompimento
from .indicadores import cruzamento, impulso, pullback, rsi_retorno, sequencia
from .intermercado import INTERMERCADO
from .lotes import COSTS, Lotes, validate_distance
from .pattern_rsi import Params, entry_signals
from .sessao import canal_diario, faixa_abertura, gap, movimento_abertura, primeira_saida
from .sinais_volume import JANELAS, decisoes
from .tempos import FLUXO, HORARIO, OHLC, RELATIVO, agregar


def _rsi(bars, window, lower, upper):
    params = Params(window=window, lower=lower, upper=upper, hours=tuple(range(18)))
    return entry_signals(bars.close, params)


# Uma função de sinais e os eixos da grade. Horários e saídas valem para todas.
STRATEGIES = {
    **{name: (partial(decisoes, name), ()) for name in JANELAS},
    "pattern_rsi": (_rsi, ("window", "lower", "upper")),
    "rompimento": (rompimento, ("window",)),
    "reversao": (reversao, ("window", "z")),
    "cruzamento": (cruzamento, ("window",)),
    "pullback": (pullback, ("window",)),
    "impulso": (impulso, ("window",)),
    "rsi_retorno": (rsi_retorno, ("window",)),
    "sequencia": (sequencia, ("window",)),
    "falso_rompimento": (falso_rompimento, ("window",)),
    "engolfo": (engolfo, ("window",)),
    "rejeicao": (rejeicao, ("window",)),
    "compressao": (compressao, ("window",)),
    "faixa_abertura": (faixa_abertura, ("window",)),
    "canal_diario": (canal_diario, ("window",)),
    "gap": (gap, ("min_gap",)),
    "forca_abertura": (movimento_abertura, ("window",)),
    "exaustao_abertura": (partial(movimento_abertura, inverse=True), ("window",)),
    "continua_gap": (partial(movimento_abertura, with_gap=True), ("window",)),
    "corrige_gap": (partial(movimento_abertura, with_gap=True, inverse=True), ("window",)),
    "primeiro_rompimento": (primeira_saida, ("window",)),
    "falha_faixa": (partial(primeira_saida, failure=True), ("window",)),
    **{name: (signal, ("window",)) for name, signal in INTERMERCADO.items()},
    **{name: (signal, ("window",)) for name, signal in
       (CONTEXTO | FLUXO | HORARIO | RELATIVO).items()},
}

USES_WIN = INTERMERCADO.keys() | RELATIVO.keys()
# As regras de sessão originais contam M5 a partir de 09h e não podem ser reescaladas.
M5_ONLY = INTERMERCADO.keys() | JANELAS.keys() | {
    "faixa_abertura", "gap", "forca_abertura", "exaustao_abertura", "continua_gap",
    "corrige_gap", "primeiro_rompimento", "falha_faixa", "canal_diario",
}


def _axis(values, name):
    if not isinstance(values, list) or not values or len(set(values)) != len(values):
        raise ValueError(f"{name} exige uma lista não vazia e sem repetições.")
    return values


def _grid(name, axes, asset="WIN"):
    if name not in STRATEGIES:
        raise ValueError(f"Estratégia desconhecida: {name}.")
    keys = STRATEGIES[name][1]
    if not isinstance(axes, dict) or set(axes) != set(keys):
        raise ValueError(f"Grade de {name} exige {', '.join(keys)}.")
    for values in product(*(_axis(axes[k], k) for k in keys)):
        params = dict(zip(keys, values))
        z = params.get("z", 1)
        if type(z) not in (int, float) or not 0 < z < float("inf"):
            raise ValueError("z deve ser positivo e finito.")
        if name == "pattern_rsi":
            Params(**params)
        if "window" in params:
            minimum = 1 if name in ("canal_diario", "faixa_abertura") else 2
            window = params["window"]
            if type(window) is not int or not minimum <= window < 2**31:
                raise ValueError(f"Janela inválida em {name}.")
        if name == "gap":
            validate_distance(params["min_gap"], asset)
        yield params


def validate(plan):
    fields = {
        "inicio",
        "fim",
        "primeiro_teste",
        "min_operacoes",
        "execucao",
        "limites",
        "extras",
        "horas",
        "stops",
        "alvos",
        "estrategias",
    }
    if not isinstance(plan, dict) or set(plan) - {"ativo", "minutos"} != fields:
        raise ValueError(f"Campos do plano: {', '.join(sorted(fields))}. Ativo e minutos opcionais.")
    minutes = plan.get("minutos", 5)
    if type(minutes) is not int or not 5 <= minutes <= 480 or minutes % 5:
        raise ValueError("minutos deve ser múltiplo de 5 entre 5 e 480.")
    asset = plan.get("ativo", "WIN")
    if asset not in COSTS:
        raise ValueError("Use WIN ou WDO no campo ativo.")
    start, end = date.fromisoformat(plan["inicio"]), date.fromisoformat(plan["fim"])
    first = plan["primeiro_teste"]
    if type(first) is not int or not start.year < first <= end.year:
        raise ValueError("primeiro_teste deve separar o treino dos anos de teste.")
    if type(plan["min_operacoes"]) is not int or plan["min_operacoes"] < 1:
        raise ValueError("min_operacoes deve ser um inteiro positivo.")
    if plan["execucao"] not in ("abertura", "fechamento"):
        raise ValueError("Use abertura ou fechamento.")
    for limit in _axis(plan["limites"], "limites"):
        if limit is not None and (type(limit) is not int or not 1 <= limit <= 288):
            raise ValueError("Cada limite deve ser de 1 a 288 ou null.")
    if plan["extras"] != []:
        for extra in _axis(plan["extras"], "extras"):
            if type(extra) not in (int, float) or not 0 < extra < float("inf"):
                raise ValueError("Use extras positivos em reais. A base já está incluída.")
            cents = Decimal(str(extra)) * 100
            if cents != int(cents):
                raise ValueError("Use no máximo dois decimais nos custos extras.")
    hours = _axis(plan["horas"], "horas")
    stops, targets = _axis(plan["stops"], "stops"), _axis(plan["alvos"], "alvos")
    Params(hours=hours)
    for distance in stops + targets:
        validate_distance(distance, asset)
    families = plan["estrategias"]
    if not isinstance(families, dict) or not families:
        raise ValueError("Informe ao menos uma estratégia.")
    sizes = {}
    for name, axes in families.items():
        if name in M5_ONLY and minutes != 5:
            raise ValueError(f"{name} requer o relógio M5.")
        if name in JANELAS:
            raise ValueError("Use o plano de volume com horizonte fixo e fontes assinadas.")
        if name in USES_WIN and asset != "WDO":
            raise ValueError(f"{name} exige o WDO como ativo negociado.")
        count = sum(1 for _ in _grid(name, axes, asset))
        sizes[name] = count * len(stops) * len(targets) * len(plan["limites"])
    return start, end, sizes


def signal_grid(engine, plan, name, reference=None, *, bars=None, daily=None, fontes_volume=None):
    """Eventos M5 comuns aos tetos e às variantes de execução de uma família."""
    if name in JANELAS:
        # As regras de horizonte só produzem eventos e decisões. Não há grade de barreiras.
        if fontes_volume is None or plan.get("minutos", 5) != 5:
            raise ValueError("A regra exige as fontes de volume em M5.")
        precos, volumes, calendario, negocios = fontes_volume
        ativo = JANELAS[name][0]
        if engine.asset != ativo or not engine.index.equals(precos[ativo].index):
            raise ValueError("Ativo negociado ou grade M5 incompatível com a regra.")
        eventos, tabela = STRATEGIES[name][0](precos, volumes, calendario, negocios)
        yield tabela, eventos
        return
    index = engine.index
    allowed = index.hour.isin(plan["horas"]) & ((index.hour < 17) | (index.minute <= 45))
    signal = STRATEGIES[name][0]
    minutes = plan.get("minutos", 5)
    if bars is None:
        bars = agregar(engine.bars, minutes)
        if reference is not None:
            reference = agregar(reference, minutes)
    if daily is None and (name in CONTEXTO or name in FLUXO):
        daily = engine.bars.groupby(index.normalize()).agg(OHLC)
    for params in _grid(name, plan["estrategias"][name], engine.asset):
        if name in USES_WIN:
            events = signal(bars, reference, **params)
        elif name in CONTEXTO or name in FLUXO:
            events = signal(bars, daily=daily, minutes=minutes, **params)
        else:
            events = signal(bars, **params)
        yield params, events.reindex(index, fill_value=0).where(allowed, 0)


def simulations(engine, plan, name, limit, reference=None, *, bars=None, daily=None):
    grid = signal_grid(engine, plan, name, reference, bars=bars, daily=daily)
    for params, events in grid:
        for stop, target in product(plan["stops"], plan["alvos"]):
            result = engine.run(events, stop, target, limit, plan["execucao"])
            yield dict(**params, stop=stop, target=target), result


def evaluate(engine, plan, years, reference=None):
    tables = {}
    minutes = plan.get("minutos", 5)
    bars = agregar(engine.bars, minutes)
    if bars.empty:
        raise ValueError("Nenhum bloco completo para o tempo gráfico escolhido.")
    daily = engine.bars.groupby(engine.index.normalize()).agg(OHLC)
    if reference is not None:
        reference = agregar(reference, minutes)
        if bars.index.intersection(reference.index).empty:
            raise ValueError("WIN e WDO sem blocos completos em comum.")
    for name, limit in product(plan["estrategias"], plan["limites"]):
        # Cada teto é uma decisão de exposição, nunca um parâmetro a otimizar.
        candidates = simulations(engine, plan, name, limit, reference, bars=bars, daily=daily)
        reports = walk_forward(candidates, years, plan["min_operacoes"], plan["extras"])
        for key, frame in reports.items():
            if "extra" in frame:
                frame["custo_total"] = (engine.cost + frame.extra).round(2)
            frame.insert(0, "limite", limit if limit is not None else "livre")
            frame.insert(0, "estrategia", name)
            tables.setdefault(key, []).append(frame)
    return {key: pd.concat(frames, ignore_index=True) for key, frames in tables.items()}


def save(folder, plan, tables, source, bars, reference=None, reference_path=None):
    partial = folder.with_name(folder.name + ".part")
    partial.mkdir(parents=True, exist_ok=False)
    data = pd.util.hash_pandas_object(bars, index=True).to_numpy()
    code = hashlib.sha256()
    for module in sorted(Path(__file__).parent.glob("*.py")):
        code.update(module.read_bytes())
    asset = plan.get("ativo", "WIN")
    metadata = {
        "serie": f"{asset} M5",
        "minutos_sinal": plan.get("minutos", 5),
        "blocos_completos": len(agregar(bars, plan.get("minutos", 5))),
        "arquivo": str(source.resolve()),
        "barras": len(bars),
        "primeira": str(bars.index[0]),
        "ultima": str(bars.index[-1]),
        "pregoes": bars.index.normalize().nunique(),
        "custo_base": COSTS[asset],
        "dados_sha256": hashlib.sha256(data.tobytes()).hexdigest(),
        "codigo_sha256": code.hexdigest(),
    }
    if reference is not None:
        hashed = pd.util.hash_pandas_object(reference, index=True).to_numpy()
        metadata["referencia_win"] = {
            "arquivo": str(reference_path.resolve()), "barras": len(reference),
            "dados_sha256": hashlib.sha256(hashed.tobytes()).hexdigest(),
        }
    for name, content in (("plano", plan), ("origem", metadata)):
        (partial / f"{name}.json").write_text(
            json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    for key, frame in tables.items():
        frame.to_csv(partial / f"{key}.csv", index=False, encoding="utf-8-sig")
    partial.rename(folder)


def main(argv=None):
    args_cli = sys.argv[1:] if argv is None else argv
    if args_cli and Path(args_cli[0]).name == "volume_v1.json":
        from .estudo_volume import main as volume_main
        return volume_main(["--plano", *args_cli])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plano", type=Path)
    parser.add_argument("--minutos", type=int, help="Tempo do sinal em minutos, substitui o do plano")
    parser.add_argument("--arquivo", type=Path, help="Padrão local do ativo escolhido no plano")
    parser.add_argument("--referencia-win", type=Path, help="WIN M5 para os filtros de intermercado")
    parser.add_argument("--salvar", type=Path, help="Pasta nova, padrão em resultados/fabrica/")
    parser.add_argument("--listar", action="store_true", help="Conferir a grade sem ler os preços")
    args = parser.parse_args(argv)
    try:
        plan = json.loads(args.plano.read_text(encoding="utf-8-sig"))
        if args.minutos is not None:
            plan["minutos"] = args.minutos
        start, end, sizes = validate(plan)
        asset = plan.get("ativo", "WIN")
        series = f"{asset}@N_t5"
        args.arquivo = args.arquivo or DATABASE / f"{series}.parquet"
        years = range(plan["primeiro_teste"], end.year + 1)
        print(f"{asset} M{plan.get('minutos', 5)} em M5 | {sum(sizes.values())} simulações | teste {years[0]} a {years[-1]}")
        for name, size in sizes.items():
            print(f"  {name}: {size}")
        if args.listar:
            return
        folder = args.salvar or Path("resultados/fabrica") / datetime.now().strftime(
            "%Y%m%d_%H%M%S"
        )
        if folder.exists() or folder.with_name(folder.name + ".part").exists():
            raise FileExistsError
        stem = args.arquivo.stem.lower()
        if "@n_t" in stem and stem != series.lower():
            parser.error(f"O plano usa {asset} M5. Confira o arquivo.")
        engine = Lotes(load_bars(args.arquivo, start, end), asset=asset)
        missing = set(range(start.year, end.year + 1)) - set(engine.index.year)
        if missing:
            parser.error(f"Anos sem dados no plano: {sorted(missing)}.")
        reference = None
        if USES_WIN & sizes.keys():
            args.referencia_win = args.referencia_win or DATABASE / "WIN@N_t5.parquet"
            stem = args.referencia_win.stem.lower()
            if (("@n_t" in stem and stem != "win@n_t5")
                    or args.referencia_win.resolve() == args.arquivo.resolve()):
                parser.error("Use uma série distinta de WIN M5 como referência.")
            reference = Lotes(load_bars(args.referencia_win, start, end), asset="WIN").bars
            if not reference.index.intersection(engine.index).size:
                parser.error("WIN e WDO não têm horários em comum.")
        tables = evaluate(engine, plan, years, reference)
        save(folder, plan, tables, args.arquivo, engine.bars, reference, args.referencia_win)
    except FileExistsError:
        parser.error("Pasta de saída ou .part já existe. Escolha uma nova pasta.")
    except (ValueError, TypeError, OSError, ImportError) as exc:
        parser.error(str(exc))
    summary = tables["resumo"]
    columns = [
        "estrategia",
        "limite",
        "anos_ativos",
        "anos_positivos",
        "operacoes",
        "liquido",
        "drawdown",
        "lucro_dd",
        "pico_contratos",
    ]
    print(f"Anos de teste | custo base de R$ {engine.cost} por operação")
    print(summary.loc[summary.extra == 0, columns].round(2).to_string(index=False, na_rep="—"))
    print(f"Resultados em {folder}")


if __name__ == "__main__":
    main()
