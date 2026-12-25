"""Leitura das barras e seleção de sessões com uma grade de horários explícita."""

from datetime import date, time
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

OHLC = ["open", "high", "low", "close"]
DATABASE = Path(__file__).resolve().parents[2] / "00.database/candlestick data/futuros"


def load_bars(path: Path, start: Optional[date] = None, end: Optional[date] = None) -> pd.DataFrame:
    """Lê datas inclusivas. O horário de cada candle é o da abertura, em São Paulo."""
    if start and end and start > end:
        raise ValueError("A data inicial deve preceder ou coincidir com a final.")
    path = Path(path)
    columns = ["time", *OHLC]
    if path.suffix.lower() == ".csv":
        data = pd.read_csv(path, usecols=columns)
    else:
        # Futuros particionam por dia. Nas ações a chave está no arquivo anual.
        filters = []
        usar_data = False
        if path.is_dir() and (start or end):
            usar_data = next(path.glob("anomesdia=*"), None) is not None
            if not usar_data:
                anual = next(path.glob("[0-9][0-9][0-9][0-9].parquet"), None)
                if anual:
                    import pyarrow.parquet as pq
                    usar_data = "anomesdia" in pq.read_schema(anual).names
        if usar_data:
            if start:
                filters.append(("anomesdia", ">=", int(start.strftime("%Y%m%d"))))
            if end:
                filters.append(("anomesdia", "<=", int(end.strftime("%Y%m%d"))))
        data = pd.read_parquet(path, engine="pyarrow", columns=columns, filters=filters or None)

    if pd.api.types.is_numeric_dtype(data["time"]):
        raise ValueError("Use time com data e hora de abertura, em vez de um número.")
    index = pd.DatetimeIndex(pd.to_datetime(data["time"], format="ISO8601"))
    if index.hasnans:
        raise ValueError("Há horários ausentes em time.")
    if index.tz is not None:
        index = index.tz_convert("America/Sao_Paulo").tz_localize(None)
    data.index = index.as_unit("ns")
    if start:
        data = data.loc[data.index >= pd.Timestamp(start)]
    if end:
        data = data.loc[data.index < pd.Timestamp(end) + pd.Timedelta(days=1)]
    return data[OHLC].sort_index()


def validate_index(bars):
    if bars.empty:
        raise ValueError("Sem barras no período solicitado.")
    if not isinstance(bars.index, pd.DatetimeIndex) or bars.index.tz or bars.index.hasnans:
        raise ValueError("Use DatetimeIndex local de São Paulo, sem fuso e sem lacunas NaT.")
    if not bars.index.is_unique:
        duplicate = bars.index[bars.index.duplicated()][0]
        raise ValueError(f"Horário duplicado em {duplicate}. Confira a origem dos dados.")
    if not bars.index.is_monotonic_increasing:
        raise ValueError("Horários fora de ordem.")
    if not set(OHLC).issubset(bars.columns):
        raise ValueError("Faltam colunas de preço (open, high, low, close).")


def validate_prices(bars, step):
    bars = bars[OHLC].astype(float)
    values = bars.to_numpy()
    open_price, high, low, close = values.T
    valid = np.isfinite(values).all(axis=1) & (values > 0).all(axis=1)
    valid &= (low <= np.minimum(open_price, close)) & (np.maximum(open_price, close) <= high)
    if not valid.all():
        raise ValueError(f"OHLC inválido em {bars.index[~valid][0]}.")
    if (values % step != 0).any():
        raise ValueError(f"Preço fora do passo de {step} do ativo. Confira a série e os ajustes.")
    return bars


def prepare_sessions(bars, minutes, opening, flatten, step, skip_incomplete):
    """Exige todas as aberturas da primeira barra até a barra da zeragem, inclusive."""
    validate_index(bars)
    if type(minutes) is not int or minutes < 1:
        raise ValueError("A duração da barra deve ser um número inteiro positivo de minutos.")
    first, last = time.fromisoformat(opening), time.fromisoformat(flatten)
    grid = pd.date_range(f"2000-01-01 {first}", f"2000-01-01 {last}", freq=f"{minutes}min")
    if len(grid) < 3 or grid[-1].time() != last:
        raise ValueError("Horários incompatíveis com a duração das barras ou sessão muito curta.")

    days = bars.index.normalize().unique()
    bars = validate_prices(bars.between_time(first, last), step)

    # Horários deslocados ou barras extras indicam série/timeframe incompatível.
    offsets = bars.index - bars.index.normalize()
    if not offsets.isin(grid - grid.normalize()).all():
        raise ValueError("Horário fora da grade. Confira a duração e a abertura das barras.")
    by_day = bars.groupby(bars.index.normalize()).size().reindex(days, fill_value=0)
    missing = by_day[by_day < len(grid)]
    skipped = {day.date().isoformat(): len(grid) - int(n) for day, n in missing.items()}
    if skipped and (not skip_incomplete or len(skipped) == len(days)):
        raise ValueError(
            f"Grade incompleta em {len(skipped)} de {len(days)} dias. "
            f"Primeira ocorrência em {next(iter(skipped))}. Confira a série e os horários."
        )
    return bars.loc[~bars.index.normalize().isin(missing.index)], skipped
