from datetime import date

import pandas as pd

from barras.dados import load_bars
from barras.inventario import inventory


def write_year(folder, year, timestamps, keys=None):
    folder.mkdir(parents=True, exist_ok=True)
    time = pd.to_datetime(timestamps)
    data = pd.DataFrame({"time": time, "open": 10., "high": 11., "low": 9.,
                         "close": 10., "tick_volume": 2, "spread": 1, "volume": 100,
                         "anomesdia": keys if keys is not None else time.strftime("%Y%m%d")})
    data.astype({"anomesdia": "int32", "spread": "int32", "tick_volume": "uint64",
                 "volume": "uint64"}).to_parquet(folder / f"{year}.parquet", index=False)


def test_stock_years_sample_days_and_keep_sqlite_separate(tmp_path):
    base = tmp_path / "candlestick data/acoes_b3"
    m1 = base / "ACAO3_t1.parquet"
    write_year(m1, 2024, ["2024-12-26 10:00", "2024-12-26 10:00", "2024-12-27 10:01"])
    write_year(m1, 2025, ["2025-01-02 10:00", "2025-01-02 10:01", "2025-01-03 10:00",
                          "2025-01-06 10:00"])
    write_year(base / "ACAO3_t16408.parquet", 2025, ["2025-01-02"])
    write_year(base / "_historico_sqlite/ACAO3_t1.parquet", 2022, ["2022-05-04 10:00"])
    rows = inventory(tmp_path)
    assert len(rows) == 3
    current, daily, old = rows
    assert current == dict(fonte="Parquet ações", ativo="ACAO3", serie="ACAO3", tempo="M1",
                           inicio="2024-12-26", fim="2025-01-06", particoes=5, dias_lidos=3,
                           linhas_amostra=5, duplicatas_amostra=1, situacao="ok")
    assert (daily["tempo"], daily["dias_lidos"]) == ("D1", 1)
    assert old["fonte"] == "Parquet ações (SQLite histórico)"
    assert old["inicio"] == old["fim"] == "2022-05-04"
    assert len(load_bars(m1, date(2025, 1, 2), date(2025, 1, 2))) == 2


def test_bad_stock_days_and_bad_years_are_reported(tmp_path):
    folder = tmp_path / "candlestick data/acoes_b3/ACAO4_t16385.parquet"
    write_year(folder, 2024, ["2024-12-27", "2024-12-30"], keys=[20241226, 20241230])
    write_year(folder, 2025, ["2024-12-30"])
    (folder / "2023.parquet").write_bytes(b"invalid")
    (folder / "2024.part").write_bytes(b"incomplete")
    row, = inventory(tmp_path)
    assert row["tempo"] == "H1" and row["particoes"] == 2
    assert row["inicio"] == row["fim"] == "2024-12-30"
    assert row["dias_lidos"] == 1
    assert all(x in row["situacao"] for x in ["2023.parquet", "2025.parquet", "20241226"])
    assert "2024.part" not in row["situacao"]
