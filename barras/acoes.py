"""Publica séries de ações da Rico e do SQLite, sempre em escalas separadas."""

import argparse
import csv
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .coletar_acoes import SERVIDOR, TEMPOS, gravar_json
from .dados import DATABASE, OHLC

SCHEMA = pa.schema([("time", pa.timestamp("ns")), *[(x, pa.float64()) for x in OHLC],
                    ("tick_volume", pa.uint64()), ("spread", pa.int32()),
                    ("volume", pa.uint64()), ("anomesdia", pa.int32())])
HIST = "_historico_sqlite"


def ler(path):
    return json.loads(path.read_text(encoding="utf-8"))


def tempo(tf):
    return {16408: "D1", 16385: "H1"}.get(tf, f"M{tf}")


def tratar(raw, tf):
    """Preserva o relógio das barras B3 do terminal e detecta problemas antes dos casts."""
    ts = raw["time"].astype("datetime64[s]").astype(np.int64)
    cols = {key: raw[key] for key in ("open", "high", "low", "close", "tick_volume", "spread")}
    cols["volume"] = raw["volume" if "volume" in raw.dtype.names else "real_volume"]
    o, h, l, c = [cols[k] for k in OHLC]
    grade = {16408: 86400, 16385: 3600}.get(tf, tf * 60)
    ok = ((ts > 0) & (ts % grade == 0) & (l > 0) & np.isfinite(h)
          & (l <= np.minimum(o, c)) & (np.maximum(o, c) <= h)
          & (cols["volume"] >= 0) & (cols["tick_volume"] >= 0)
          & (cols["spread"] >= -(2**31)) & (cols["spread"] < 2**31))
    idx = np.flatnonzero(ok)
    if (np.diff(ts[idx]) < 0).any():
        idx = idx[np.argsort(ts[idx], kind="stable")]
    dup = np.flatnonzero(np.diff(ts[idx]) == 0)
    conflitos = int((raw[idx[dup]] != raw[idx[dup+1]]).sum())
    # Em caso de revisões na mesma fonte prevalece a última observação válida.
    idx = np.delete(idx, dup)
    resumo = dict(brutas=len(raw), invalidas=int((~ok).sum()), repetidas=len(dup),
                  repetidas_diferentes=conflitos, linhas=len(idx))
    if not len(idx):
        return None, resumo
    ts = ts[idx]
    col = {name: v[idx] for name, v in cols.items()}
    datas, pos = np.unique(ts // 86400, return_inverse=True)
    ymd = np.array([int(datetime.utcfromtimestamp(int(d)*86400).strftime("%Y%m%d"))
                    for d in datas], dtype="int32")
    col["time"] = ts.astype("datetime64[s]").astype("datetime64[ns]")
    col["anomesdia"] = ymd[pos]
    resumo.update(inicio=str(col["time"][0])[:10], fim=str(col["time"][-1])[:10],
                  pregoes=len(datas), spreads_negativos=int((col["spread"] < 0).sum()),
                  volumes_zerados=int((col["volume"] == 0).sum()))
    return col, resumo


def comparar(novo, antigo):
    t = novo["time"]
    v = antigo["time"]
    pos = np.searchsorted(t, v)
    ok = np.flatnonzero((pos < len(t)) & (t[pos.clip(max=len(t)-1)] == v))
    igual = np.ones(len(ok), dtype=bool)
    for k in OHLC:
        igual &= novo[k][pos[ok]] == antigo[k][ok]
    return dict(comuns=len(ok), ohlc_diferente=int((~igual).sum()),
                so_sqlite=len(v)-len(ok), anteriores=int((v < t[0]).sum()),
                posteriores=int((v > t[-1]).sum()))


def escrever(pasta, col, fonte):
    """Publica apenas arquivos conferidos. Uma retomada nunca sobrescreve dados distintos."""
    pasta.mkdir(parents=True, exist_ok=True)
    anos = col["anomesdia"] // 10000
    cortes = np.r_[0, np.flatnonzero(np.diff(anos)) + 1, len(anos)]
    tabela = pa.Table.from_pydict(col, schema=SCHEMA).replace_schema_metadata(
        {"fonte": fonte, "serie": pasta.stem})
    for i, j in zip(cortes[:-1], cortes[1:]):
        destino = pasta / f"{anos[i]}.parquet"
        parte = tabela.slice(int(i), int(j-i))
        tmp = destino.with_name("_" + destino.stem + ".part")
        existe = destino.exists()
        if not existe:
            pq.write_table(parte, tmp, compression="snappy", row_group_size=8192)
        with pq.ParquetFile(destino if existe else tmp) as pf:
            if not pf.read(use_threads=False).equals(parte, check_metadata=True):
                raise ValueError(f"Divergência no arquivo {destino}. Use uma nova pasta de saída.")
        if not existe:
            tmp.rename(destino)
    return len(cortes)-1


def processar(ativo, fontes, destino):
    catalogo, comparacoes = [], []
    d1 = {}
    for tf in TEMPOS:
        nome = f"{ativo}_t{tf}.parquet"
        chave = dict(ativo=ativo, tempo=tempo(tf), codigo=tf)
        principal = None
        for fonte, arquivo in fontes.items():
            if str(tf) not in arquivo:
                continue
            col, stats = tratar(arquivo[str(tf)], tf)
            linha = dict(**chave, fonte=fonte, caminho="", arquivos=0, **stats)
            catalogo.append(linha)
            if col is None:
                continue
            dias = np.unique(col["anomesdia"])
            if tf == 16408:
                d1[fonte] = dias
            if fonte in d1:
                linha["dias_so_d1"] = len(np.setdiff1d(d1[fonte], dias))
                linha["dias_sem_d1"] = len(np.setdiff1d(dias, d1[fonte]))
            pasta = destino / nome
            if fonte == SERVIDOR:
                principal = col
            elif principal is not None:
                teste = comparar(principal, col)
                comparacoes.append(dict(**chave, **teste))
                if not teste["so_sqlite"]:
                    # A cópia histórica integral continua no banco original.
                    continue
                pasta = destino / HIST / nome
            linha["arquivos"] = escrever(pasta, col, fonte)
            linha["caminho"] = pasta.relative_to(destino).as_posix()
    return dict(catalogo=catalogo, comparacoes=comparacoes)


def salvar_csv(path, linhas):
    campos = list(dict.fromkeys(k for r in linhas for k in r))
    tmp = path.with_suffix(".part")
    with tmp.open("w", encoding="utf-8-sig", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=campos)
        w.writeheader()
        w.writerows(linhas)
    tmp.replace(path)


def publicar(pasta, destino, lista, parcial=False, ativos=None):
    rico, sqlite = ler(pasta / "universo.json"), ler(pasta / "sqlite/sqlite.json")
    if rico["servidor"] != SERVIDOR:
        raise ValueError("Origem divergente.")
    revisao = ler(pasta / "revisao.json")
    planilha = set(pd.read_excel(lista, usecols=["codigo"]).codigo.str.strip())
    controle = destino / "_controle"
    controle.mkdir(parents=True, exist_ok=True)
    config = controle / "coleta.json"
    fontes = dict(mt5=rico, sqlite=sqlite)
    if config.exists():
        if ler(config) != fontes:
            raise ValueError("Destino de outra coleta. Escolha uma nova pasta para preservar a anterior.")
    else:
        if any(destino.glob("*_t*.parquet")) or (destino / HIST).exists():
            raise ValueError("Destino já contém séries sem identificação da coleta.")
        gravar_json(config, fontes)
    cache = pasta / "conferidos"
    cache.mkdir(exist_ok=True)
    pendentes, catalogo, comparacoes, universo = [], [], [], []
    todos = sorted(set(rico["ativos"]) | set(sqlite["ativos"]) | planilha)
    novos = 0
    for ativo in todos:
        if ativos and ativo not in ativos:
            continue
        paths = {}
        status = revisao.get(ativo, "")
        if ativo in rico["ativos"]:
            if not status:
                pendentes.append(ativo)
                continue
            if not status.startswith("sem retorno"):
                paths[SERVIDOR] = pasta / f"{ativo}.npz"
            elif (pasta / f"{ativo}.npz").exists():
                raise RuntimeError(f"Revise novamente {ativo}, já existe uma coleta local.")
        if ativo in sqlite["ativos"]:
            paths["SQLite"] = pasta / "sqlite" / f"{ativo}.npz"
        if not all(p.is_file() for p in paths.values()):
            pendentes.append(ativo)
            continue
        arquivo = cache / (ativo + ".json")
        identificador = [str(destino.resolve()), *[p.stat().st_mtime_ns for p in paths.values()]]
        resultado = ler(arquivo) if arquivo.exists() else {}
        if resultado.get("id") != identificador or any(
                r["arquivos"] and not (destino / r["caminho"]).exists()
                for r in resultado.get("catalogo", [])):
            with ExitStack() as pilha:
                abertas = {k: pilha.enter_context(np.load(v, allow_pickle=False))
                           for k, v in paths.items()}
                resultado = processar(ativo, abertas, destino)
            gravar_json(arquivo, dict(id=identificador, **resultado))
            novos += 1
            if novos % 20 == 0:
                print("Conferidos nesta execução", novos, ativo, flush=True)
        catalogo.extend(resultado["catalogo"])
        comparacoes.extend(resultado["comparacoes"])
        pub = [r for r in resultado["catalogo"] if r["arquivos"]]
        universo.append(dict(ativo=ativo, lista=int(ativo in planilha),
                             rico=int(ativo in rico["ativos"]), sqlite=int(ativo in sqlite["ativos"]),
                             descricao=rico["ativos"].get(ativo, ""), revisao_rico=status,
                             fontes=" / ".join(sorted({r["fonte"] for r in pub})),
                             inicio=min((r["inicio"] for r in pub), default=""),
                             fim=max((r["fim"] for r in pub), default="")))
    print("Novos", novos, "processados", len(universo), "pendentes", len(pendentes), pendentes[:10])
    if pendentes and not parcial:
        raise RuntimeError("Retome a coleta e a extração antes de fechar o catálogo.")
    if not ativos and not pendentes:
        verificar(destino, catalogo)
        salvar_csv(controle / "universo.csv", universo)
        salvar_csv(controle / "series.csv", catalogo)
        salvar_csv(controle / "sobreposicao.csv", comparacoes)


def verificar(destino, catalogo):
    """Confronta o inventário com os arquivos no disco, inclusive os de rodadas parciais."""
    pastas = {p for raiz in (destino, destino / HIST) for p in raiz.glob("*_t*.parquet")}
    series = {destino / r["caminho"]: r for r in catalogo if r["arquivos"]}
    if set(series) != pastas:
        raise ValueError(f"Pastas ausentes ou inesperadas {set(series) ^ pastas}")
    def conferir(item):
        pasta, r = item
        files = list(pasta.glob("*.parquet"))
        total = 0
        for f in files:
            with pq.ParquetFile(f) as pf:
                meta = pf.schema_arrow.metadata or {}
                if (pf.schema_arrow != SCHEMA or meta.get(b"fonte") != r["fonte"].encode()
                        or meta.get(b"serie") != pasta.stem.encode() or not f.stem.isdigit()):
                    raise ValueError(f"Formato inesperado em {f}")
                total += pf.metadata.num_rows
                for i in range(pf.metadata.num_row_groups):
                    stats = pf.metadata.row_group(i).column(8).statistics
                    if (stats is None or stats.min // 10000 != int(f.stem) or
                            stats.max // 10000 != int(f.stem)):
                        raise ValueError(f"Data incompatível em {f}")
        if len(files) != r["arquivos"] or total != r["linhas"]:
            raise ValueError(f"Arquivos ou linhas ausentes em {pasta}")

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(conferir, series.items()))
    print("Séries verificadas", len(series), "linhas", sum(r["linhas"] for r in series.values()))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("pasta", type=Path)
    cli.add_argument("--destino", type=Path, default=DATABASE.parent / "acoes_b3")
    cli.add_argument("--lista", type=Path, default=DATABASE.parent / "lista_acoes_b3.xlsx")
    cli.add_argument("--parcial", action="store_true")
    cli.add_argument("--ativos", nargs="+")
    args = cli.parse_args()
    publicar(args.pasta, args.destino, args.lista, args.parcial, args.ativos)
