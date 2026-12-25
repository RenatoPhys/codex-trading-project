"""Leitura de M5 @N e rastreabilidade do recorte."""
import hashlib
import importlib
import importlib.metadata
import platform
import subprocess
import sys
from pathlib import Path
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from barras.dados import load_bars, validate_index, validate_prices
from barras.volume import assinatura, calendario


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for buf in iter(lambda: f.read(1 << 20), b""):
            h.update(buf)
    return h.hexdigest()


def recorte():
    dias = calendario()
    dias = dias[(dias >= "2019-01-02") & (dias <= "2026-12-21")]
    if not dias.is_unique or not dias.is_monotonic_increasing or len(dias) != 1985:
        raise ValueError("Calendário alterado, recupere a cópia congelada do protocolo")
    return dias


def futuro(raiz, ativo, dias):
    arq = raiz / (ativo + "@N_t5.parquet")
    precos = load_bars(arq, dias[0].date(), dias[-1].date())
    validate_index(precos)
    precos = validate_prices(precos, 5 if ativo == "WIN" else .5)
    if not precos.index.floor("5min").equals(precos.index):
        raise ValueError("Horário fora da grade")
    filtro = None
    if arq.is_dir() and next(arq.glob("anomesdia=*"), None):
        filtro = [("anomesdia", ">=", 20190102), ("anomesdia", "<=", 20261221)]
    if "volume" in pq.ParquetDataset(arq).schema.names:
        v = pd.read_parquet(arq, columns=["time", "volume"], filters=filtro)
        t = pd.DatetimeIndex(v.time)
        if t.tz:
            t = t.tz_convert("America/Sao_Paulo").tz_localize(None)
        v.index = t.as_unit("ns")
        v = v.sort_index().loc["2019-01-02":"2026-12-21"]
        if not v.index.equals(precos.index):
            raise ValueError("Relógios de volume e preço incompatíveis")
        precos["volume"] = v.volume
    else:
        precos["volume"] = np.nan
    meta = dict(caminho=str(arq.resolve()), inicio=str(precos.index.min()), fim=str(precos.index.max()),
                barras=len(precos), pregoes=precos.index.normalize().nunique(),
                duplicatas=int(precos.index.duplicated().sum()), sha256=assinatura(precos),
                fora_calendario=precos.index[~precos.index.normalize().isin(dias)].astype(str).tolist())
    return precos, meta


def versoes():
    return {p: importlib.import_module(p).__version__ for p in ("numpy", "pandas", "pyarrow", "numba")}


def manifesto(args, dias):
    def git(*op):
        return subprocess.run(["git", *op], capture_output=True, text=True).stdout.strip()
    codigo = list(Path("lab_intraday").glob("*.py")) + list(Path(".").glob("test_*.py"))
    codigo += [Path("barras") / (m + ".py") for m in ("volume", "dados", "negocios_volume")]
    arquivos = [p for p in vars(args).values() if isinstance(p, Path) and p.is_file()]
    return dict(commit=git("rev-parse", "HEAD"), estado=git("status", "--short"), comando=sys.argv,
                python=sys.version, executavel=sys.executable, plataforma=platform.platform(),
                dependencias=versoes(), metadados_instalacao={p: importlib.metadata.version(p) for p in versoes()},
                gerado=pd.Timestamp.now().isoformat(), dias=len(dias), avaliacao=int((dias.year >= 2020).sum()),
                calendario_sha256=assinatura(dias), inicio=dias[0], fim=dias[-1],
                aquecimento=2019, fontes={str(p.resolve()): sha(p) for p in arquivos},
                codigo={str(p): sha(p) for p in codigo})
