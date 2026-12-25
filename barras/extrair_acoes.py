"""Extrai as tabelas de ações do SQLite em modo somente leitura, uma por vez."""

import argparse
import json
import os
import re
import sys
from contextlib import closing
from pathlib import Path

# No Anaconda para Windows a DLL do sistema pode ser incompatível com _sqlite3.
# Priorize a biblioteca do próprio ambiente apenas durante a importação na CLI.
_bin = Path(sys.prefix) / "Library/bin"
if __name__ == "__main__" and os.name == "nt" and (_bin / "sqlite3.dll").is_file():
    _path = os.environ["PATH"]
    try:
        os.environ["PATH"] = str(_bin) + os.pathsep + _path
        import sqlite3
    finally:
        os.environ["PATH"] = _path
else:
    import sqlite3

import numpy as np

from .coletar_acoes import TEMPOS, gravar_json
from .dados import DATABASE

TIPO = np.dtype([("time", "S19"), ("open", "f8"), ("high", "f8"), ("low", "f8"),
                 ("close", "f8"), ("tick_volume", "i8"), ("spread", "i8"), ("volume", "i8")])
COLUNAS = ", ".join(TIPO.names)


def extrair(banco, pasta):
    banco = banco.resolve(strict=True)
    pasta.mkdir(parents=True, exist_ok=True)
    meta = dict(arquivo=banco.name, tamanho=banco.stat().st_size, mtime=banco.stat().st_mtime_ns)
    with closing(sqlite3.connect(banco.as_uri() + "?mode=ro", uri=True)) as con:
        con.execute("PRAGMA query_only = ON")
        con.execute("BEGIN")
        tabelas = {}
        for nome, in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
            partes = re.fullmatch(r"([A-Z0-9]+)_t([0-9]+)", nome)
            if not partes or int(partes[2]) not in TEMPOS:
                raise ValueError(f"Tabela inesperada {nome}")
            tabelas.setdefault(partes[1], []).append(partes[2])
        meta["ativos"] = tabelas
        config = pasta / "sqlite.json"
        if config.exists():
            if json.loads(config.read_text(encoding="utf-8")) != meta:
                raise ValueError("SQLite alterado. Use outra pasta temporária.")
        else:
            gravar_json(config, meta)
        total = 0
        for i, (ativo, tfs) in enumerate(tabelas.items(), 1):
            arquivo = pasta / (ativo + ".npz")
            if arquivo.exists():
                continue
            dados = {}
            for tf in tfs:
                # Conservar ordem de inserção entre duplicatas. Ordenar no tratamento.
                cursor = con.execute(f'SELECT {COLUNAS} FROM "{ativo}_t{tf}" ORDER BY rowid')
                linhas = np.fromiter(cursor, dtype=TIPO)
                total += len(linhas)
                if len(linhas):
                    dados[tf] = linhas
            tmp = arquivo.with_suffix(".part")
            with tmp.open("wb") as fp:
                np.savez(fp, **dados)
            tmp.replace(arquivo)
            if i % 20 == 0 or i == len(tabelas):
                print(f"{i}/{len(tabelas)} {ativo} novas linhas extraídas {total}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pasta", type=Path)
    parser.add_argument("--banco", type=Path, default=DATABASE.parent / "sqlite/acoes_b3.db")
    args = parser.parse_args()
    extrair(args.banco, args.pasta)
