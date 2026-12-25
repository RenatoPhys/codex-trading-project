"""Atualização diária incremental dos Parquets de ações pelo MT5 da Rico."""

import csv
import logging
import os
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .acoes import SCHEMA, ler, salvar_csv, tempo, tratar
from .coletar_acoes import SERVIDOR, TEMPOS, acao, gravar_json
from .dados import DATABASE, OHLC

BASE = DATABASE.parent / "acoes_b3"
TERMINAL = r"C:\Program Files\MetaTrader 5\terminal64.exe"
D1 = 16408
LOG = logging.getLogger(__name__)


def corte(agora):
    """Relógio local de Brasília. Recuperação durante o pregão exclui o dia em curso."""
    if (agora.hour, agora.minute) < (21, 15):
        return agora.date() - timedelta(days=1)
    return agora.date()


def conferir_servidor(mt):
    terminal, conta = mt.terminal_info(), mt.account_info()
    if not terminal or not terminal.connected or not conta or conta.server != SERVIDOR:
        raise RuntimeError(f"É necessária uma sessão conectada à {SERVIDOR}.")


def buscar(mt, ativo, tf, inicio, fim):
    # O relógio de abertura gravado pelo acervo usa os segundos do servidor sem deslocamento.
    partes = []
    while inicio <= fim:
        ultimo = min(fim, inicio + timedelta(days=89))
        de = datetime.combine(inicio, datetime.min.time(), timezone.utc)
        ate = datetime.combine(ultimo, datetime.max.time(), timezone.utc).replace(microsecond=0)
        rates = mt.copy_rates_range(ativo, tf, de, ate)
        if rates is None:
            raise RuntimeError(f"{tempo(tf)} {mt.last_error()}")
        if len(rates):
            partes.append(rates)
        inicio = ultimo + timedelta(days=1)
    if not partes:
        return None
    col, stats = tratar(np.concatenate(partes), tf)
    if stats["invalidas"] or stats["repetidas_diferentes"]:
        raise ValueError(f"Barras inválidas ou conflitantes em {tempo(tf)}")
    return col


def consultar(mt, ativo, inicio, fim, anterior):
    diario = buscar(mt, ativo, D1, inicio, fim)
    if anterior and inicio <= anterior <= fim:
        if diario is None or diario["time"][-1] < np.datetime64(anterior):
            raise ValueError("D1 do servidor recuou em relação à base local")
    dados = {D1: diario}
    if diario is not None:
        for tf in TEMPOS:
            if tf == D1:
                continue
            col = buscar(mt, ativo, tf, inicio, fim)
            if col is None or not np.array_equal(np.unique(col["anomesdia"]), diario["anomesdia"]):
                raise ValueError(f"Pregões de {tempo(tf)} diferentes do D1")
            dados[tf] = col
    outra = buscar(mt, ativo, D1, inicio, fim)
    if (diario is None) != (outra is None) or (diario is not None and any(
            not np.array_equal(v, outra[k]) for k, v in diario.items())):
        raise ValueError("Cache do MT5 em sincronização")
    return dados if diario is not None else {}


def ler_csv(arquivo):
    with arquivo.open(encoding="utf-8-sig", newline="") as fp:
        return list(csv.DictReader(fp))


def temporario(path):
    # O prefixo oculta o arquivo em preparação dos leitores de datasets Arrow.
    return path.with_name("_diario_" + path.name + ".part")


def concluir(base):
    """Retoma trocas interrompidas, incluindo os catálogos, antes de uma nova consulta."""
    roteiro = base / "_controle/pendente.json"
    if roteiro.exists():
        for nome in ler(roteiro):
            destino = base / nome
            if not destino.resolve().is_relative_to(base.resolve()):
                raise ValueError("Caminho fora da base")
            tmp = temporario(destino)
            if tmp.exists():
                tmp.replace(destino)
            elif not destino.is_file():
                raise FileNotFoundError(destino)
        roteiro.unlink()


def acrescentar(arquivo, novas):
    """Conserva valores publicados. Distingue horários novos de revisões do provedor."""
    serie = arquivo.parent.stem
    novas = novas.replace_schema_metadata({"fonte": SERVIDOR, "serie": serie})
    revisadas = 0
    if arquivo.exists():
        with pq.ParquetFile(arquivo) as pf:
            local = pf.read(use_threads=False)
        if not novas.schema.equals(local.schema, check_metadata=True):
            raise ValueError(f"Origem ou formato inesperado em {arquivo}")
        t = local["time"].to_numpy()
        if len(t) == 0 or (t[1:] <= t[:-1]).any():
            raise ValueError(f"Ordenação inválida em {arquivo}")
        _, i, j = np.intersect1d(t, novas["time"].to_numpy(), assume_unique=True,
                                 return_indices=True)
        diferentes = np.zeros(len(i), dtype=bool)
        for k in OHLC:
            diferentes |= local[k].to_numpy()[i] != novas[k].to_numpy()[j]
        revisadas = int(diferentes.sum())
        if len(j) == len(novas):
            return None, revisadas
        faltam = np.ones(len(novas), dtype=bool)
        faltam[j] = False
        novas = novas.filter(faltam)
        dados = pa.concat_tables([local, novas]).sort_by("time")
    else:
        dados = novas
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    tmp = temporario(arquivo)
    pq.write_table(dados, tmp, compression="snappy", row_group_size=8192)
    with pq.ParquetFile(tmp) as pf:
        if not pf.read(use_threads=False).equals(dados, check_metadata=True):
            raise ValueError(f"Falha na releitura de {arquivo}")
    return novas, revisadas


def preparar(base, ativo, dados, existentes):
    pendentes, linhas = [], []
    adicionadas = revisadas = 0
    for tf, col in dados.items():
        nome = f"{ativo}_t{tf}.parquet"
        anterior = existentes.get((ativo, tf))
        if anterior and anterior["caminho"] != nome:
            raise ValueError(f"Caminho divergente para {nome}")
        tabela = pa.Table.from_pydict(col, schema=SCHEMA)
        anos = col["anomesdia"] // 10000
        for ano in np.unique(anos):
            arquivo = base / nome / f"{ano}.parquet"
            if not arquivo.exists() and anterior and (
                    int(anterior["inicio"][:4]) == ano or int(anterior["fim"][:4]) == ano):
                raise ValueError(f"Ano ausente na base local de {nome}")
            novas, divergencias = acrescentar(arquivo, tabela.filter(anos == ano))
            revisadas += divergencias
            if novas is not None:
                adicionadas += len(novas)
                pendentes.append(arquivo)
        if adicionadas or not anterior:
            linhas.append(resumir(base / nome, ativo, tf, set(pendentes)))
        else:
            linhas.append(anterior)
    if pendentes:
        if len({(r["inicio"], r["fim"], int(r["pregoes"])) for r in linhas}) != 1:
            raise ValueError("Cobertura divergente entre os tempos após a atualização")
    return pendentes, linhas, adicionadas, revisadas


def resumir(pasta, ativo, tf, alterados):
    arquivos = sorted(set(pasta.glob("*.parquet")) | {p for p in alterados if p.parent == pasta})
    datas = set()
    n = negativos = zerados = 0
    for arquivo in arquivos:
        with pq.ParquetFile(temporario(arquivo) if arquivo in alterados else arquivo) as pf:
            if (pf.schema_arrow.metadata or {}).get(b"fonte") != SERVIDOR.encode():
                raise ValueError(f"Origem divergente em {arquivo}")
            tab = pf.read(columns=["anomesdia", "spread", "volume"], use_threads=False)
        n += len(tab)
        datas.update(tab["anomesdia"].unique().to_pylist())
        negativos += int((tab["spread"].to_numpy() < 0).sum())
        zerados += int((tab["volume"].to_numpy() == 0).sum())
    return dict(ativo=ativo, tempo=tempo(tf), codigo=tf, fonte=SERVIDOR, caminho=pasta.name,
                arquivos=len(arquivos), brutas=n, invalidas=0, repetidas=0, repetidas_diferentes=0,
                linhas=n, inicio=datetime.strptime(str(min(datas)), "%Y%m%d").date().isoformat(),
                fim=datetime.strptime(str(max(datas)), "%Y%m%d").date().isoformat(),
                pregoes=len(datas), spreads_negativos=negativos, volumes_zerados=zerados,
                dias_so_d1=0, dias_sem_d1=0)


def atualizar(mt, base, fim):
    conferir_servidor(mt)
    controle = base / "_controle"
    concluir(base)
    config = ler(controle / "coleta.json")["mt5"]
    if config["servidor"] != SERVIDOR:
        raise RuntimeError("Base de outro servidor")
    checkpoint = controle / "ultimo_sucesso.json"
    ultimo = date.fromisoformat(ler(checkpoint)["corte"] if checkpoint.exists() else config["fim"])
    inicio = min(fim - timedelta(days=35), ultimo)
    series = ler_csv(controle / "series.csv")
    universo = {r["ativo"]: r for r in ler_csv(controle / "universo.csv")}
    indice = {(r["ativo"], int(r["codigo"])): r for r in series if r["fonte"] == SERVIDOR}
    reservados = {r["ativo"] for r in series if r["fonte"] != SERVIDOR
                  and r["caminho"] and "/" not in r["caminho"]}
    simbolos = {s.name: s for s in (mt.symbols_get() or []) if acao(s)}
    esperados = {s for s, tf in indice if tf == D1}
    if not simbolos or (esperados and not esperados.intersection(simbolos)):
        raise RuntimeError("Lista de ações da Rico indisponível")
    LOG.info("Consulta de %s até %s, %d símbolos", inicio, fim, len(simbolos))
    resultado = dict(inicio=inicio.isoformat(), corte=fim.isoformat(), servidor=SERVIDOR,
                     cadastrados=len(simbolos), com_pregoes=0, sem_pregoes=0, adicionadas=0,
                     alterados={}, divergencias_ohlc={}, erros={},
                     fora_do_servidor=sorted(esperados - simbolos.keys()),
                     reservados_sqlite=sorted(reservados.intersection(simbolos)))
    pendentes, mudancas = [], {}
    for numero, (ativo, s) in enumerate(sorted(simbolos.items()), 1):
        if ativo in reservados:
            continue
        conferir_servidor(mt)
        anterior = indice.get((ativo, D1))
        data = date.fromisoformat(anterior["fim"]) if anterior else None
        selecionado = mt.symbol_info(ativo).select
        try:
            if not selecionado and not mt.symbol_select(ativo, True):
                raise RuntimeError(f"Falha ao selecionar {ativo} {mt.last_error()}")
            for tentativa in range(3):
                try:
                    dados = consultar(mt, ativo, inicio, fim, data)
                    break
                except (ValueError, RuntimeError):
                    if tentativa == 2:
                        raise
                    time.sleep(1 + tentativa)
            conferir_servidor(mt)
            if not dados:
                resultado["sem_pregoes"] += 1
                continue
            resultado["com_pregoes"] += 1
            arquivos, linhas, n, revisadas = preparar(base, ativo, dados, indice)
            if revisadas:
                resultado["divergencias_ohlc"][ativo] = revisadas
            if n:
                pendentes.extend(arquivos)
                mudancas.update({(ativo, int(r["codigo"])): r for r in linhas})
                resultado["alterados"][ativo] = n
                resultado["adicionadas"] += n
                u = universo.setdefault(ativo, dict(ativo=ativo, lista=0, sqlite=0,
                                                     fontes=SERVIDOR, inicio="", fim=""))
                u.update(rico=1, descricao=s.description, revisao_rico="atualizado",
                         inicio=min(u["inicio"] or linhas[0]["inicio"], linhas[0]["inicio"]),
                         fim=max(u["fim"], linhas[0]["fim"]), fontes=u["fontes"] or SERVIDOR)
        except Exception as exc:
            resultado["erros"][ativo] = str(exc)
            LOG.exception("Falha em %s", ativo)
        finally:
            if not selecionado and not mt.symbol_select(ativo, False):
                LOG.warning("Não foi possível restaurar a seleção de %s", ativo)
            if numero % 50 == 0:
                LOG.info("%d/%d consultados, %d erros", numero, len(simbolos), len(resultado["erros"]))
    conferir_servidor(mt)
    if pendentes:
        for i, r in enumerate(series):
            if r["fonte"] == SERVIDOR:
                series[i] = mudancas.pop((r["ativo"], int(r["codigo"])), r)
        series.extend(mudancas.values())
        for nome, registros in [("series.csv", series), ("universo.csv", list(universo.values()))]:
            path = controle / nome
            salvar_csv(temporario(path), registros)
            pendentes.append(path)
        gravar_json(controle / "pendente.json", [p.relative_to(base).as_posix() for p in pendentes])
        concluir(base)
    if not resultado["erros"]:
        gravar_json(checkpoint, {"corte": max(ultimo, fim).isoformat()})
    return resultado


@contextmanager
def exclusividade(arquivo):
    import msvcrt
    with arquivo.open("a+b") as fp:
        fp.seek(0)
        msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            fp.seek(0)
            msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)


def main():
    agora = datetime.now()
    controle = BASE / "_controle"
    logs = controle / "atualizacoes"
    logs.mkdir(exist_ok=True)
    nome = agora.strftime("%Y%m%d_%H%M%S")
    logging.basicConfig(filename=logs / f"{nome}.log", encoding="utf-8", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    registro = dict(iniciada=agora.isoformat(timespec="seconds"), estado="em andamento")
    status = controle / "ultima_atualizacao.json"
    with exclusividade(logs / "execucao.lock"):
        gravar_json(status, registro)
        try:
            import MetaTrader5 as mt
            if not mt.initialize(TERMINAL, timeout=60000):
                raise RuntimeError(f"MT5 indisponível {mt.last_error()}")
            try:
                registro.update(atualizar(mt, BASE, corte(agora)))
            finally:
                mt.shutdown()
            registro["estado"] = "parcial" if registro["erros"] else "concluída"
        except Exception as exc:
            LOG.exception("Falha na atualização")
            registro.update(estado="falha", motivo=str(exc))
        registro["terminada"] = datetime.now().isoformat(timespec="seconds")
        gravar_json(logs / f"{nome}.json", registro)
        gravar_json(status, registro)
        LOG.info("Resultado %s", registro["estado"])
    return 0 if registro["estado"] == "concluída" else 1


if __name__ == "__main__":
    raise SystemExit(main())
