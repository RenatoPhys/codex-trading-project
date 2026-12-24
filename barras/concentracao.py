"""H38. Sobreposição do filtro K a sinais de WDO já escolhidos."""
from collections import defaultdict
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .auditoria import digest, read_json
from .fabrica import signal_grid, USES_WIN
from .lotes import Lotes, M5
from .tempos import agregar, OHLC

H28 = Path("resultados/h28_fabrica_v2")
FOCO = "h24_wdo_m120/impulso/1"
CUSTOS = (11, 16, 21, 26)
ANOS = tuple(range(2022, 2027))


def concentracao(precos, n=12):
    """Índice da última barra conhecida. Uma falha de grade invalida a janela."""
    idx = precos.index
    if (not idx.is_monotonic_increasing or not idx.is_unique or
            not idx.equals(idx.floor("5min")) or idx.tz is not None or n < 1):
        raise ValueError("Esperada grade M5 local ordenada e única.")
    if precos.attrs.get("ativo", "WDO") != "WDO":
        raise ValueError("K deve usar a série negociada de WDO.")
    c = precos.close
    q = c.diff().pow(2)
    # A primeira variação do bloco usa sua própria abertura.
    inicial = (c - precos.open).pow(2).shift(n - 1)
    soma, maior = inicial, inicial
    if n > 1:
        soma = inicial + q.rolling(n-1).sum()
        maior = np.maximum(inicial, q.rolling(n-1).max())
    inicio = idx.to_series().shift(n - 1)
    valido = ((inicio == idx - (n - 1)*M5) &
              (inicio >= idx.normalize() + pd.Timedelta(hours=9)))
    return (maior / soma.where(soma > 0)).where(valido).rename("K")


def permitir(k, estrito=False):
    return k.le(.30) | (k.isna() & (not estrito))


def livro_vazio():
    return np.empty((0, 7), dtype=np.int64)


def montar_eventos(engine, plano, nome, escolhas, barras, diario, win):
    """Uma única escolha congelada por ano. Preserva as ofertas antes do teto."""
    if set(escolhas) != set(ANOS):
        raise ValueError("Escolhas anuais incompletas.")
    blocos = defaultdict(list)
    for ano, chave in escolhas.items():
        if chave:
            blocos[chave].append(ano)
    originais = np.zeros(len(engine.index), dtype=np.int8)
    cortes = {}
    for chave, anos in blocos.items():
        spec = json.loads(chave)
        stop, alvo = spec.pop("stop"), spec.pop("target")
        restrito = dict(plano, estrategias={nome: {k: [v] for k, v in spec.items()}})
        params, eventos = next(signal_grid(engine, restrito, nome, win, bars=barras, daily=diario))
        if params != spec or not eventos.isin([-1, 0, 1]).all():
            raise ValueError("Sinais incompatíveis com a seleção.")
        for ano in anos:
            a,b = engine.index.searchsorted([pd.Timestamp(ano,1,1),pd.Timestamp(ano+1,1,1)])
            originais[a:b] = eventos.to_numpy()[a:b]
            cortes[ano] = (a, b, stop, alvo)
    return originais, cortes


def executar(engine, eventos, cortes, limite, liberar=None):
    """Veta no sinal antes do deslocamento e antes de disputar vagas."""
    if liberar is not None:
        eventos = np.where(liberar, eventos, 0).astype(np.int8)
    if not eventos.any():
        return livro_vazio()
    sides, expired = engine.prepare_sides(eventos)
    livros = []
    for stop, alvo in sorted({(s,t) for _,_,s,t in cortes.values()}):
        dados = np.zeros_like(sides)
        for a,b,s,t in cortes.values():
            if (s,t) == (stop, alvo):
                dados[a:b] = sides[a:b]
        if dados.any():
            livro, _ = engine.execute_arrays(dados, stop, alvo, limite, expired=expired)
            livros.append(livro)
    if not livros:
        return livro_vazio()
    tudo = np.concatenate(livros)
    return tudo[tudo[:,0].argsort()]


def politicas(precos, traj, efeitos, liberar, estrito, nativo):
    """Carrega a seleção da H28 em vez de selecionar novas vencedoras usando K."""
    engine = Lotes(precos["WDO"], "WDO", trajectory=traj)
    diario = engine.bars.groupby(engine.index.normalize()).agg(OHLC)
    escolhas = efeitos.loc[(efeitos.versao == traj) & (efeitos.selecao == "refeita") &
                           (efeitos.custo_total == 21) & (efeitos.ano != "Total")]
    escolhas = escolhas.pivot(index="politica", columns="ano", values="parametros").fillna("")
    escolhas.columns = escolhas.columns.astype(int)
    for pasta in sorted(Path("resultados/fabrica").glob("h*")):
        if not pasta.is_dir() or not pasta.name[1:3].isdigit() or not 16 <= int(pasta.name[1:3]) <= 26:
            continue
        plano = read_json(pasta/"plano.json")
        meta = read_json(pasta/"origem.json")
        if (plano["ativo"] != "WDO" or plano["execucao"] != "abertura" or
                digest(engine.bars) != meta["dados_sha256"]):
            raise ValueError(f"Fonte ou execução diferente em {pasta}")
        mins = plano.get("minutos", 5)
        completo = agregar(engine.bars, mins)
        contexto = agregar(engine.bars, mins, auditar_extremos=True)
        win = None
        if USES_WIN & plano["estrategias"].keys():
            if digest(precos["WIN"]) != meta["referencia_win"]["dados_sha256"]:
                raise ValueError("Referência WIN divergente.")
            win = agregar(precos["WIN"], mins)
        for nome in plano["estrategias"]:
            barras = contexto if nome in ("varre_canal", "exaustao_dia") else completo
            for limite in plano["limites"]:
                ident = f"{pasta.name}/{nome}/{limite or 'livre'}"
                cfg = escolhas.loc[ident].to_dict()
                eventos, cortes = montar_eventos(engine, plano, nome, cfg, barras, diario, win)
                orig = executar(engine, eventos, cortes, limite)
                alt = executar(engine, eventos, cortes, limite, liberar)
                pares = {"K60": alt}
                if traj == "maxima":
                    pares["K60_estrito"] = (alt if np.array_equal(estrito[eventos != 0], liberar[eventos != 0])
                                               else executar(engine, eventos, cortes, limite, estrito))
                if ident == FOCO:
                    pares["K120"] = executar(engine, eventos, cortes, limite, nativo)
                    pares["K60_descarte"] = orig[liberar[orig[:,0]-1]]
                    pares["K120_descarte"] = orig[nativo[orig[:,0]-1]]
                yield ident, cfg, eventos, orig, pares


def detalhes(precos, book, k):
    a,b,lado,px,saida,ambigua,bruto = book.T
    idx = precos.index
    saltos = np.r_[0, np.cumsum(np.diff(idx.asi8) != M5.value)]
    return pd.DataFrame(dict(sinal=idx.take(a-1), entrada=idx.take(a), saida=idx.take(b),
                K=k.to_numpy()[a-1], lado=lado, preco_entrada=precos.open.to_numpy()[a],
                preco_saida=px/2, motivo=np.array(["fim_dia","stop","alvo"])[saida],
                ambigua=ambigua.astype(bool), lacuna=saltos[b]!=saltos[a],
                bruto=bruto, liquido_21=bruto-21))


def marcas(precos, book, primeiro):
    """Somar fluxos por M5, inclusive stops intrabar e várias posições em paralelo."""
    n = len(precos)-primeiro
    bruto = np.zeros(n, dtype=np.int64)
    entradas = np.zeros(n, dtype=np.int64)
    if len(book):
        a,b,lado,px,_,_,total = book.T
        if (np.any(a < primeiro) or np.any(a > b) or len(np.unique(a)) != len(book) or
                np.any(precos.index.take(a) - M5 != precos.index.take(a-1))):
            raise ValueError("Entrada, ordem ou alinhamento M5 incorretos.")
        op = precos.open.to_numpy()[primeiro:]
        c = precos.close.to_numpy()[primeiro:]
        a,b = a-primeiro,b-primeiro
        # Um lote novo recebe fechamento menos abertura, um encerrado
        # troca o último fechamento pelo preço de saída, inclusive no mesmo M5.
        entradas[a] = 1
        pos = np.zeros(n, dtype=np.int64)
        pos[a] = lado
        np.add.at(pos, b, -lado)
        bruto[1:] = pos.cumsum()[:-1] * np.diff(c) * 10
        bruto[a] += ((c[a] - op[a])*lado*10).astype(np.int64)
        np.add.at(bruto, b, ((px/2 - c[b])*lado*10).astype(np.int64))
        if bruto.sum() != total.sum() or not np.array_equal(total,(px/2-op[a])*lado*10):
            raise ValueError("Fluxo bruto não reconciliado.")
    return bruto, entradas


def dd(fluxo):
    curva = fluxo.cumsum()
    return int((np.maximum.accumulate(curva.clip(min=0)) - curva).max()) if len(curva) else 0
