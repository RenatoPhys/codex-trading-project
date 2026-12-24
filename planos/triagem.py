"""Triagem exploratória. Exige lucro em cada ano na base e no agregado sob estresse."""

import argparse
import json
from pathlib import Path

import pandas as pd


def _diagnostics(folder, plan, table, summary, cost):
    """Mede fragilidade sem reescolher parâmetros nem alterar a triagem."""
    keys = ["estrategia", "limite"]
    annual = pd.read_csv(folder / "anual.csv", dtype={"limite": str})
    annual = annual.loc[annual.custo_total == cost]
    years = range(plan["primeiro_teste"], int(plan["fim"][:4]) + 1)
    if (
        annual.duplicated(keys + ["ano"]).any()
        or not annual.ano.isin(years).all()
        or annual[["operacoes", "liquido"]].isna().any().any()
    ):
        raise ValueError(f"Anos inválidos sob estresse em {folder}.")
    stats = annual.groupby(keys).agg(
        anos=("ano", "size"), anos_operados=("operacoes", lambda n: (n > 0).sum()),
        negocios=("operacoes", "sum"), saldo=("liquido", "sum"), melhor=("liquido", "max"),
    )
    table = table.join(stats, on=keys, validate="one_to_one")
    if (
        table.anos.ne(len(years)).any()
        or table.negocios.ne(table.operacoes).any()
        or table.saldo.round(2).ne(table.liquido_estresse).any()
    ):
        raise ValueError(f"Anual sob estresse não confere com o resumo em {folder}.")

    # O líquido já desconta o custo total, inclusive o slippage embutido do WDO.
    count = table.operacoes.where(table.operacoes > 0)
    table["folga_estresse"] = table.liquido_estresse / count
    table["custo_equilibrio"] = cost + table.folga_estresse
    table["sem_melhor_ano_estresse"] = (table.liquido_estresse - table.melhor).round(2)
    maximum = summary.custo_total.max()
    worst = summary.loc[summary.custo_total == maximum, keys + ["liquido"]].set_index(keys)
    table["custo_maximo"] = maximum
    table = table.join(worst.liquido.rename("liquido_custo_maximo"), on=keys, validate="one_to_one")
    for rate, net in [(cost, table.liquido_estresse), (maximum, table.liquido_custo_maximo)]:
        expected = table.liquido - (rate - table.custo_total) * table.operacoes
        if expected.round(2).ne(net).any():
            raise ValueError(f"Cenário de custo {rate} inconsistente em {folder}.")
    return table.drop(columns=["anos", "negocios", "saldo", "melhor"])


def screen(folder, cost):
    plan = json.loads((folder / "plano.json").read_text(encoding="utf-8"))
    years = int(plan["fim"][:4]) - plan["primeiro_teste"] + 1
    summary = pd.read_csv(folder / "resumo.csv", dtype={"limite": str})
    base = summary.loc[summary.extra == 0].copy()
    stress = summary.loc[summary.custo_total == cost]
    if stress.empty or cost <= base.custo_total.min():
        raise ValueError(f"{folder} precisa de um cenário mais caro que a base, com custo {cost}.")
    keys = ["estrategia", "limite"]
    table = base.merge(
        stress[keys + ["custo_total", "liquido", "drawdown", "anos_positivos"]],
        on=keys, suffixes=("", "_estresse"), validate="one_to_one", how="left",
    )
    if table.liquido_estresse.isna().any():
        raise ValueError(f"Cenários incompletos em {folder}.")
    table.insert(0, "rodada", folder.name)
    table["anos_teste"] = years
    table["triagem"] = "fora"
    table.loc[table.anos_ativos < years, "triagem"] = "anos em caixa"
    table.loc[table.anos_ativos == 0, "triagem"] = "sem seleção"
    passed = (table.anos_positivos == years) & (table.liquido_estresse > 0)
    table.loc[passed, "triagem"] = "passou"
    return _diagnostics(folder, plan, table.drop(columns="extra"), summary, cost)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pastas", type=Path, nargs="+", help="Diretórios completos da fábrica")
    parser.add_argument("--custo", type=float, default=6, help="Custo total sob estresse em reais")
    parser.add_argument("--salvar", type=Path, help="CSV novo com todas as linhas, inclusive rejeitadas")
    args = parser.parse_args()
    try:
        rows = pd.concat([screen(folder, args.custo) for folder in args.pastas], ignore_index=True)
        if args.salvar:
            rows.to_csv(args.salvar, mode="x", index=False, encoding="utf-8-sig")
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
    passed = rows.loc[rows.triagem == "passou"]
    print(f"{len(passed)} de {len(rows)} cenários passaram na triagem exploratória. "
          "Cada teto é uma simulação separada. Não há promoção automática.")
    if len(passed):
        columns = ["rodada", "estrategia", "limite", "pico_contratos", "custo_total", "liquido",
                   "drawdown", "liquido_estresse", "drawdown_estresse", "anos_positivos_estresse",
                   "anos_operados", "custo_equilibrio", "folga_estresse", "sem_melhor_ano_estresse",
                   "custo_maximo", "liquido_custo_maximo"]
        print(passed[columns].to_string(index=False, float_format="{:.2f}".format))


if __name__ == "__main__":
    main()
