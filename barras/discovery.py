"""Grade de configurações do Pattern RSI, com uma linha por simulação."""

import csv
from itertools import product

from .pattern_rsi import Params, PatternRSI


def configurations(grid):
    # Variar alvo e stop por último mantém os sinais quentes durante a busca.
    keys = ("window", "lower", "upper", "hours", "stop", "target")
    if not isinstance(grid, dict) or not grid or set(grid) - set(keys):
        raise ValueError(f"Use uma grade não vazia com as chaves {', '.join(keys)}.")
    if any(not isinstance(values, list) or not values for values in grid.values()):
        raise ValueError("Cada parâmetro da grade exige uma lista de valores.")
    defaults = Params()
    axes = [grid.get(k, [getattr(defaults, k)]) for k in keys]
    for values in product(*axes):
        yield Params(**dict(zip(keys, values)))


def write_grid(engine: PatternRSI, grid, stream):
    """Escreve o CSV incrementalmente, sem guardar curvas nem rankings em memória."""
    writer = None
    count = 0
    for params in configurations(grid):
        metrics = engine.metrics(params)
        # O Pattern RSI mantém os pregões incompletos, logo este campo é sempre vazio.
        del metrics["barras_faltantes_por_dia_excluido"]
        row = {**vars(params), **metrics}
        if writer is None:
            writer = csv.DictWriter(stream, fieldnames=row)
            writer.writeheader()
        writer.writerow(row)
        count += 1
    return count
