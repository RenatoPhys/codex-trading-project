"""Compare rodadas salvas. Exige lucro em cada ano na base e no agregado sob estresse."""

import argparse
import json
from pathlib import Path

import pandas as pd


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
    return table.drop(columns="extra")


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
    print(f"{len(passed)} de {len(rows)} cenários passaram. Cada teto é uma simulação separada.")
    if len(passed):
        columns = ["rodada", "estrategia", "limite", "pico_contratos", "custo_total", "liquido",
                   "drawdown", "liquido_estresse", "drawdown_estresse", "anos_positivos_estresse"]
        print(passed[columns].to_string(index=False))


if __name__ == "__main__":
    main()
