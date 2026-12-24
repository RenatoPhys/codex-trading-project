"""Inventário dos candles Parquet de futuros e Tickmill. Não lê o backup."""

import argparse
import csv
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from .dados import DATABASE, OHLC

SOURCES = {"Parquet futuros": "candlestick data/futuros", "Tickmill": "tickmill/forex"}
COLUMNS = ["fonte", "ativo", "serie", "tempo", "inicio", "fim", "particoes",
           "dias_lidos", "linhas_amostra", "duplicatas_amostra", "situacao"]


def sample(day):
    """Verifica tempo e OHLC em uma partição. Conta todas as linhas lidas nesse dia."""
    data = pd.read_parquet(day, columns=["time", *OHLC], engine="pyarrow")
    when = pd.to_datetime(data.time, format="ISO8601", errors="raise")
    prices = data[OHLC].to_numpy(dtype=float)
    if data.empty or when.isna().any() or not np.isfinite(prices).all():
        raise ValueError("partição vazia ou valores ausentes")
    if not when.dt.strftime("%Y%m%d").eq(day.name[-8:]).all():
        raise ValueError("data incompatível")
    if ((data.high < data[["open", "close"]].max(axis=1)) |
            (data.low > data[["open", "close"]].min(axis=1))).any():
        raise ValueError("OHLC inconsistente")
    return len(data), int(when.duplicated().sum())


def inspect_series(job):
    source, path = job
    symbol, code = path.stem.rsplit("_t", 1)
    asset = re.split("[@$]", symbol)[0] if source == "Parquet futuros" else symbol
    timeframe = "H1" if code == "16385" else "M" + code
    days = sorted(d for d in path.iterdir() if re.fullmatch(r"anomesdia=\d{8}", d.name)
                  and d.is_dir())
    selected = sorted({0, len(days)//2, len(days)-1}) if days else []
    known, failures = {}, []

    def check(i):
        try:
            known[i] = sample(days[i])
        except (OSError, ValueError, TypeError, KeyError) as exc:
            failures.append(f"{days[i].name} {type(exc).__name__}")

    for i in selected:
        check(i)
    # Em caso de erro na extremidade, procure o primeiro e último dia legíveis.
    for candidates in (range(len(days)), reversed(range(len(days)))):
        for i in candidates:
            if i not in selected and i not in known:
                check(i)
            if i in known:
                break
    dates = [pd.Timestamp(days[i].name[-8:]).date().isoformat() for i in sorted(known)]
    status = "ok" if known else "sem amostra válida"
    if failures:
        status += " | " + ", ".join(failures[:3])
    return dict(fonte=source, ativo=asset, serie=symbol, tempo=timeframe,
                inicio=dates[0] if dates else "", fim=dates[-1] if dates else "",
                particoes=len(days), dias_lidos=len(known),
                linhas_amostra=sum(n for n, _ in known.values()),
                duplicatas_amostra=sum(n for _, n in known.values()), situacao=status)


def inventory(root):
    jobs = [(source, p) for source, folder in SOURCES.items()
            for p in sorted((root / folder).glob("*_t*.parquet"))
            if p.is_dir() and re.search(r"_t\d+$", p.stem)]
    if not jobs:
        raise ValueError("Nenhuma série Parquet encontrada na base.")
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(inspect_series, jobs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=DATABASE.parents[1])
    parser.add_argument("--salvar", type=Path, help="Novo CSV de metadados locais")
    args = parser.parse_args()
    rows = inventory(args.base)
    if args.salvar:
        with args.salvar.open("x", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
    for source in SOURCES:
        group = [r for r in rows if r["fonte"] == source]
        valid = [r for r in group if r["dias_lidos"]]
        assets = sorted({r["ativo"] for r in valid})
        print(f"{source} | {len(assets)} ativos | {len(valid)} de {len(group)} séries com amostra")
        print(", ".join(assets))
        for row in group:
            if row["situacao"] != "ok":
                print(row["serie"], row["tempo"], row["situacao"])


if __name__ == "__main__":
    main()
