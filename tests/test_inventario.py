import pandas as pd
import pytest

from barras.inventario import inventory, sample


def write(folder, ymd, repeated=False):
    partition = folder / ("anomesdia=" + ymd)
    partition.mkdir(parents=True)
    frame = pd.DataFrame({"time": [pd.Timestamp(ymd)], "open": [10.0], "close": [11.0],
                          "low": [9.5], "high": [11.5]})
    pd.concat([frame] * (2 if repeated else 1)).to_parquet(partition / "candles.parquet")
    return partition


def test_variants_and_partitions(tmp_path):
    folder = tmp_path / "candlestick data/futuros/ABC@N_t5.parquet"
    write(folder, "20250107", True)
    write(folder, "20250108")
    write(folder, "20250110")
    (folder / "anomesdia=20250111").mkdir()
    write(tmp_path / "tickmill/forex/ABC.X_t16385.parquet", "20250103")
    first, second = inventory(tmp_path)
    assert (first["ativo"], first["serie"], first["tempo"]) == ("ABC", "ABC@N", "M5")
    assert (first["inicio"], first["fim"], first["particoes"]) == ("2025-01-07", "2025-01-10", 4)
    assert first["duplicatas_amostra"] == 1 and "20250111" in first["situacao"]
    assert (second["ativo"], second["tempo"], second["dias_lidos"]) == ("ABC.X", "H1", 1)


def test_empty_and_bad_dates(tmp_path):
    folder = tmp_path / "candlestick data/futuros/XYZ$_t1.parquet"
    folder.mkdir(parents=True)
    empty, = inventory(tmp_path)
    assert empty["dias_lidos"] == 0 and empty["fim"] == ""
    original = write(folder, "20250103")
    wrong = original.rename(folder / "anomesdia=20250104")
    with pytest.raises(ValueError, match="data"):
        sample(wrong)
