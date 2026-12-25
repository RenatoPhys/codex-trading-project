"""Exporta um recorte de uma série de ações no layout diário de futuros."""

import argparse
from datetime import date
from pathlib import Path

import pyarrow.parquet as pq

from .acoes import SCHEMA


def exportar(serie, destino, inicio, fim):
    if inicio > fim:
        raise ValueError("Intervalo invertido")
    filtros = [("anomesdia", ">=", int(inicio.strftime("%Y%m%d"))),
               ("anomesdia", "<=", int(fim.strftime("%Y%m%d")))]
    tabela = pq.read_table(serie, filters=filtros)
    if tabela.schema != SCHEMA or not len(tabela):
        raise ValueError("Série incompatível ou período sem barras")
    pasta = destino / serie.name
    if pasta.resolve().is_relative_to(serie.resolve()):
        raise ValueError("Escolha um destino fora da série de origem")
    pasta.mkdir(parents=True, exist_ok=False)
    # Um lote por ano mantém o número de partições abaixo do limite do Arrow.
    anos = tabela["anomesdia"].to_numpy() // 10000
    for ano in range(inicio.year, fim.year + 1):
        parte = tabela.filter(anos == ano)
        if len(parte):
            pq.write_to_dataset(parte, root_path=pasta, partition_cols=["anomesdia"],
                                basename_template="part-{i}.parquet", compression="snappy")
    retorno = pq.read_table(pasta, columns=SCHEMA.names[:-1]).sort_by("time")
    if not retorno.equals(tabela.drop(["anomesdia"]).sort_by("time")):
        raise ValueError("A cópia diária divergiu dos candles anuais")
    return len(tabela)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("serie", type=Path)
    cli.add_argument("destino", type=Path, help="Diretório para a nova série")
    cli.add_argument("inicio", type=date.fromisoformat)
    cli.add_argument("fim", type=date.fromisoformat)
    args = cli.parse_args()
    print("Barras exportadas", exportar(args.serie, args.destino, args.inicio, args.fim))
