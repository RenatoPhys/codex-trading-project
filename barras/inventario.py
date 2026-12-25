"""Inventário dos candles Parquet de futuros, Tickmill e ações B3. Não lê o backup."""

import argparse
import csv
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from .dados import DATABASE, OHLC

STOCK_SOURCES = {
    "Parquet ações": "candlestick data/acoes_b3",
    "Parquet ações (SQLite histórico)": "candlestick data/acoes_b3/_historico_sqlite",
}
SOURCES = {"Parquet futuros": "candlestick data/futuros", "Tickmill": "tickmill/forex",
           **STOCK_SOURCES}
COLUMNS = ["fonte", "ativo", "serie", "tempo", "inicio", "fim", "particoes",
           "dias_lidos", "linhas_amostra", "duplicatas_amostra", "situacao"]


def stock_days(path, failures):
    """Conta pregões como partições lógicas. Lê só a chave diária de cada ano."""
    days = []
    for year in sorted(path.glob("[0-9][0-9][0-9][0-9].parquet")):
        try:
            with pq.ParquetFile(year) as parquet:
                dates = parquet.read(columns=["anomesdia"], use_threads=False)["anomesdia"]
            if not len(dates) or dates.null_count:
                raise ValueError("ano vazio ou datas ausentes")
            keys = dates.unique().to_pylist()
            expected = int(year.stem)
            if any(not isinstance(day, int) or day // 10000 != expected for day in keys):
                raise ValueError("data fora do ano do arquivo")
            days.extend((str(day), year) for day in keys)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            failures.append(f"{year.name} {type(exc).__name__}")
    return sorted(days)


def sample(day, ymd=None):
    """Lê um dia de uma partição Hive ou de um arquivo anual com anomesdia."""
    filters = [("anomesdia", "=", int(ymd))] if ymd is not None else None
    data = pd.read_parquet(day, columns=["time", *OHLC], engine="pyarrow", filters=filters)
    when = pd.to_datetime(data.time, format="ISO8601", errors="raise")
    prices = data[OHLC].to_numpy(dtype=float)
    if data.empty or when.isna().any() or not np.isfinite(prices).all():
        raise ValueError("partição vazia ou valores ausentes")
    expected = str(ymd) if ymd is not None else day.name[-8:]
    if not when.dt.strftime("%Y%m%d").eq(expected).all():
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
    known, failures = {}, []
    if source in STOCK_SOURCES:
        if code == "16408":
            timeframe = "D1"
        days = stock_days(path, failures)
    else:
        days = sorted((d.name[-8:], d) for d in path.iterdir()
                      if re.fullmatch(r"anomesdia=\d{8}", d.name) and d.is_dir())
    selected = sorted({0, len(days)//2, len(days)-1}) if days else []

    def check(i):
        ymd, location = days[i]
        try:
            known[i] = sample(location, ymd if source in STOCK_SOURCES else None)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            failures.append(f"anomesdia={ymd} {type(exc).__name__}")

    for i in selected:
        check(i)
    # Em caso de erro na extremidade, procure o primeiro e último dia legíveis.
    for candidates in (range(len(days)), reversed(range(len(days)))):
        for i in candidates:
            if i not in selected and i not in known:
                check(i)
            if i in known:
                break
    dates = [pd.Timestamp(days[i][0]).date().isoformat() for i in sorted(known)]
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
