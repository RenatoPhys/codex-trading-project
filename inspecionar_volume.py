from collections import Counter
from pathlib import Path
import pyarrow.dataset as ds


def esquemas(caminho):
    base = ds.dataset(str(caminho), format="parquet", partitioning="hive")
    return Counter(tuple((c.name, str(c.type)) for c in f.physical_schema)
                   for f in base.get_fragments())


if __name__ == "__main__":
    from barras.dados import DATABASE
    for ativo in ("WIN", "WDO"):
        caminho = Path(DATABASE) / f"{ativo}@N_t5.parquet"
        if caminho.exists():
            for esquema, quantidade in esquemas(caminho).items():
                print(ativo, quantidade, "fragmentos", esquema)
        else:
            print(ativo, "fonte ausente", caminho)
