"""H43. Diagnóstico de atrasos no mesmo conjunto de datas por fonte e cadastro."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import zipfile

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.csv as pcsv

from barras.dados import validate_index, validate_prices
from barras.volume import assinatura, ler
from .fontes import recorte, sha
from .fragmentacao import ZIPS, _do_pregao


FITA = Path("resultados/lab_fita_002")
ORIGINAL = Path("resultados/lab_h42_h43_h40_h41_003/H43_5.csv")
RESTRITO = Path("resultados/lab_defasagem_001/restrito_5.csv")
CORTE = pd.Timestamp("2025-07-01")
REFERENCIAS = [5, 10, 35, 40]
MINUTOS = np.arange(1, 46)


def _trecho(arq, dia):
    """Avança por blocos completos de uma fita previamente validada em ordem temporal."""
    cabecalho = arq.readline()
    campos = cabecalho.strip().split(b";")
    coluna = campos.index(b"HoraFechamento")
    quando = campos.index(b"DataNegocio")
    data = dia.strftime("%Y-%m-%d").encode()
    partes = []
    while True:
        bloco = arq.read(2 << 20)
        if not bloco:
            break
        bloco += arq.readline()
        fim = bloco.rstrip().rsplit(b"\n", 1)[-1].split(b";")
        if fim[quando] == data and int(fim[coluna]) < 110100000:
            continue
        partes.append(bloco)
        if fim[quando] == data and int(fim[coluna]) >= 114600000:
            break
    if not partes:
        return None
    t = pcsv.read_csv(
        pa.BufferReader(cabecalho + b"".join(partes)),
        read_options=pcsv.ReadOptions(use_threads=False),
        parse_options=pcsv.ParseOptions(delimiter=";"),
        convert_options=pcsv.ConvertOptions(
            include_columns=["DataNegocio", "DataReferencia", "CodigoInstrumento",
                             "AcaoAtualizacao", "PrecoNegocio", "QuantidadeNegociada",
                             "HoraFechamento", "CodigoIdentificadorNegocio"],
            auto_dict_encode=True, decimal_point=","))
    return _do_pregao(t, dia)[0]


def _aberturas_b3(t, dia, contrato, cancelados):
    """Em empates de relógio, prevalece a ordem do arquivo da bolsa."""
    if t is None or not len(t):
        return pd.DataFrame()
    if (any(c.null_count for c in t.columns)
            or t["CodigoInstrumento"].unique().to_pylist() != [contrato]
            or t["DataReferencia"].unique().to_pylist() != [dia.date()]):
        raise ValueError(f"Fita inconsistente em {dia}")
    h, preco, q, ids, acao = (t[c].to_numpy() for c in (
        "HoraFechamento", "PrecoNegocio", "QuantidadeNegociada",
        "CodigoIdentificadorNegocio", "AcaoAtualizacao"))
    if (np.diff(h) < 0).any() or not np.isin(acao, [0, 2]).all():
        raise ValueError(f"Relógio ou ação de atualização inconsistente em {dia}")
    dentro = (h >= 110100000) & (h < 114600000) & (acao == 0)
    h, preco, q, ids = (v[dentro] for v in (h, preco, q, ids))
    if (not np.isfinite(preco).all() or (preco <= 0).any() or (preco % 5 != 0).any()
            or (q <= 0).any() or (h % 100000 >= 60000).any()
            or len(np.unique(ids)) != len(ids)):
        raise ValueError(f"Preço, quantidade, horário ou identificador inválido em {dia}")
    mm = h // 100000 % 100
    primeiro = ~pd.Index(mm).duplicated()
    manter = ~np.isin(ids, cancelados)
    oficiais = np.flatnonzero(manter)[~pd.Index(mm[manter]).duplicated()]
    inicio = dia + pd.Timedelta(hours=11)
    originais = pd.Series(preco[primeiro], index=inicio + pd.to_timedelta(mm[primeiro], unit="min"))
    x = pd.DataFrame(dict(open=preco[oficiais], primeiro_id=ids[oficiais],
                          hora_primeiro=h[oficiais], atraso_ms=h[oficiais] % 100000),
                     index=inicio + pd.to_timedelta(mm[oficiais], unit="min"))
    return x.join(originais.rename("sem_cancelar"), how="outer")


def _zip(registro):
    dia, contrato = registro["dia"], registro["contrato"]
    bruto = (ZIPS / registro["arquivo"]).read_bytes()
    if sha256(bruto).hexdigest() != registro["sha256"]:
        raise ValueError(f"ZIP mudou desde a auditoria de IDs em {dia}")
    with zipfile.ZipFile(io.BytesIO(bruto)) as arq:
        nome, = arq.namelist()
        with arq.open(nome) as f:
            t = _trecho(f, dia)
    return _aberturas_b3(t, dia, contrato, registro["cancelados"])


def _b3(dias, pasta, workers):
    inv = pd.read_csv(pasta / "inventario.csv", parse_dates=["dia"]).set_index("dia", verify_integrity=True)
    rev = pd.read_csv(pasta / "revisoes.csv", parse_dates=["dia"]).set_index("dia", verify_integrity=True)
    ev = pd.read_csv(pasta / "eventos.csv", parse_dates=["dia"])
    inv = inv.reindex(dias)
    inv["motivo_fonte"] = np.where(inv.arquivo.isna(), "sem_zip", "ok")
    for dia, item in inv[inv.falha.notna()].iterrows():
        if dia not in rev.index or rev.loc[dia, "sha256"] != item.sha256:
            raise ValueError(f"Revisões ausentes ou desatualizadas em {dia}")
        if rev.loc[dia, "status_final"] != "ok":
            inv.loc[dia, "motivo_fonte"] = "id_nao_conciliado"
    problemas = inv.ids_repetidos.gt(0) | inv.atualizacoes.gt(0)
    if (problemas & inv.falha.isna()).any():
        raise ValueError("Inventário de ZIPs não conciliado")
    pedidos = []
    for dia, item in inv[inv.motivo_fonte == "ok"].iterrows():
        atual = ev.loc[ev.dia == dia]
        if (not atual.acao.eq(2).all() or not atual.originais.eq(1).all()
                or (dia in rev.index and len(atual) != rev.loc[dia, "acoes_hoje"])):
            raise ValueError(f"Cancelamentos sem identificação em {dia}")
        pedidos.append(dict(item.to_dict(), dia=dia, cancelados=atual.id.to_numpy()))
    partes = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, resultado in enumerate(pool.map(_zip, pedidos), 1):
            partes.append(resultado)
            if i % 40 == 0 or i == len(pedidos):
                print(f"B3 com SHA e ID validados {i}/{len(pedidos)}", flush=True)
    return pd.concat(partes, verify_integrity=True), inv


def _conferir(caminho, m5, aud):
    """Quatro âncoras coincidentes e 45 aberturas são necessárias em qualquer atraso."""
    dias = aud.index
    if not caminho.index.is_unique or not m5.index.is_unique:
        raise ValueError("Horário duplicado")
    grade = dias.repeat(45) + pd.to_timedelta(660 + np.tile(MINUTOS, len(dias)), unit="min")
    longo = caminho.reindex(grade).copy().rename_axis("time")
    longo["minuto"] = np.tile(MINUTOS, len(dias))
    longo["data"] = grade.normalize()
    longo["open_m5"] = m5.open
    x = aud.copy()
    x["aberturas"] = longo.open.notna().groupby(longo.data).sum()
    x["m5_iguais"] = 0
    for i in REFERENCIAS:
        m = longo[longo.minuto == i].set_index("data")
        x[f"m1_{i}"] = m.open
        x[f"m5_{i}"] = m.open_m5
        x["m5_iguais"] += m.open.eq(m.open_m5).astype(int)
    x["motivo_painel"] = np.select(
        [x.motivo_fonte.ne("ok"), x.aberturas.ne(45), x.m5_iguais.ne(4)],
        [x.motivo_fonte, "caminho_incompleto", "aberturas_m5_diferentes_ou_ausentes"],
        default="verificado")
    x["verificado"] = x.motivo_painel.eq("verificado")
    longo = longo.join(x[["fonte_minuto", "contrato", "verificado"]], on="data")
    return longo, x


def preparar(pasta, fita, workers):
    if pasta.exists():
        raise FileExistsError(pasta)
    dias = recorte()
    dias = dias[dias.year >= 2020]
    posterior = dias[dias > CORTE]
    b3, inv = _b3(posterior, fita, workers)
    m1, m5 = ler("WIN", 1), ler("WIN")
    for m in [m1, m5]:
        validate_index(m)
        validate_prices(m, 5)
    if m1.index.max().normalize() < CORTE:
        raise ValueError("Cobertura M1 menor que a amostra congelada")
    nativos = m1.loc[m1.index.normalize() <= CORTE, ["open"]]
    aud = pd.DataFrame(dict(fonte_minuto="M1", motivo_fonte="ok", contrato="WIN@N"), index=dias)
    aud.loc[posterior, "fonte_minuto"] = "B3"
    aud.loc[posterior, ["motivo_fonte", "contrato"]] = inv[["motivo_fonte", "contrato"]]
    dados = pd.concat([nativos, b3], verify_integrity=True)
    longo, x = _conferir(dados, m5, aud)
    arquivos = [fita / n for n in ("inventario.csv", "revisoes.csv", "eventos.csv")]
    meta = dict(comando=sys.argv, fontes={str(a): sha(a) for a in arquivos},
                caminho_b3=str(ZIPS), m1_sha256=assinatura(m1), m5_sha256=assinatura(m5),
                m1=m1.attrs["fonte"], m5=m5.attrs["fonte"], corte=str(CORTE.date()))
    pasta.mkdir(parents=True, exist_ok=False)
    inv.to_csv(pasta / "b3.csv")
    longo.to_parquet(pasta / "aberturas.parquet")
    x.to_csv(pasta / "painel.csv")
    meta["arquivos"] = {a.name: sha(a) for a in pasta.iterdir() if a.is_file()}
    (pasta / "fontes.json").write_text(json.dumps(meta, indent=2), encoding="utf8")
    print(x.groupby(["fonte_minuto", "motivo_painel"]).size(), flush=True)


def executar(sinais, painel, aberturas, cadastro):
    """Mesmo suporte para todas as 30 combinações. Desfazer o preço de uma ponta por vez."""
    if (not painel.index.equals(sinais.index) or not painel.index.is_unique
            or not painel.index.is_monotonic_increasing or not aberturas.index.is_unique
            or not sinais[["P", "B"]].isin([-1, 0, 1]).all().all()
            or not sinais.P.ne(0).equals(sinais.B.ne(0))
            or (sinais.P.ne(0) & (~sinais.disponivel | sinais.indeterminada)).any()):
        raise ValueError("Calendário, posição ou controle incompatível")
    if not sinais.decisao[sinais.disponivel].eq(
            sinais.index[sinais.disponivel] + pd.Timedelta(hours=11)).all():
        raise ValueError("Esperada decisão às 11h")
    cobertura = sinais[["P", "B", "disponivel", "motivo"]].join(painel)
    cobertura["cadastro"] = cadastro
    cobertura["ordem"] = cobertura.P.ne(0)
    cobertura["incluido"] = cobertura.verificado & cobertura.disponivel
    cobertura["estado_painel"] = np.select(
        [~cobertura.disponivel, ~cobertura.verificado, cobertura.ordem],
        ["sem_estimativa", cobertura.motivo_painel, "operacao"], default="caixa")
    d = cobertura.loc[cobertura.incluido, ["cadastro", "fonte_minuto", "contrato", "P", "B",
                                           "ordem"]].copy()
    precos = aberturas.pivot(index="data", columns="minuto", values="open").loc[d.index, MINUTOS]
    if not np.isfinite(precos).all().all() or (precos <= 0).any().any():
        raise ValueError("Caminho com lacuna no painel verificado")
    if not np.array_equal(precos[REFERENCIAS].values,
                          painel.loc[d.index, [f"m5_{i}" for i in REFERENCIAS]].values):
        raise ValueError("Abertura de referência divergente")
    d["inversao"] = d.P.ne(d.B)
    d["custo"] = 6 * d.ordem
    por_dia = []
    for atraso in range(1, 16):
        for regra, fim in (("30min", atraso + 30), ("fixa_1135", 35)):
            x = d.copy()
            x["atraso"] = atraso
            x["regra"] = regra
            x["minutos_posicao"] = fim - atraso
            x["entrada"] = (d.index + pd.Timedelta(minutes=660 + atraso)).where(d.ordem)
            x["saida"] = (d.index + pd.Timedelta(minutes=660 + fim)).where(d.ordem)
            x["preco_entrada"] = precos[atraso].where(d.ordem)
            x["preco_saida"] = precos[fim].where(d.ordem)
            for lado in ["P", "B"]:
                x["bruto_" + lado] = (precos[fim] - precos[atraso]) * d[lado] / 5
                x[lado + "_6"] = x["bruto_" + lado] - d.custo
                x["entrada_" + lado] = (precos[5] - precos[atraso]) * d[lado] / 5
                x["saida_" + lado] = (precos[fim] - precos[35]) * d[lado] / 5
                esperado = sinais.loc[d.index, lado + "_6"] + x["entrada_" + lado] + x["saida_" + lado]
                if not x[lado + "_6"].eq(esperado).all():
                    raise ValueError(f"Divergência no saldo de referência em {cadastro}, {lado}")
            x["excesso"] = x.P_6 - x.B_6
            if not x.excesso.eq(2 * x.bruto_P * d.inversao).all():
                raise ValueError("Excesso incompatível com os lados")
            por_dia.append(x)
    return pd.concat(por_dia).rename_axis("data").reset_index(), cobertura


def resumir(diario, anual=False):
    colunas = ["cadastro", "fonte_minuto", "regra", "atraso"]
    if anual:
        diario = diario.assign(ano=diario.data.dt.year)
        colunas += ["ano"]
    tabela = []
    for chave, d in diario.groupby(colunas, sort=True):
        v = d.P_6.cumsum().to_numpy()
        dd = (np.maximum.accumulate(np.r_[0., v])[1:] - v).max()
        n = d.ordem.sum()
        inf = dict(zip(colunas, chave))
        inf.update(pregoes=len(d), operacoes=n, inversoes=d.inversao.sum(),
                   inicio=d.data.min(), fim=d.data.max(), DD_diario=dd,
                   P_operacao=d.P_6.sum()/n if n else np.nan,
                   excesso_operacao=d.excesso.sum()/n if n else np.nan,
                   P_inversoes=d.loc[d.inversao, "P_6"].sum())
        for c in ["bruto_P", "bruto_B", "P_6", "B_6", "excesso", "entrada_P", "saida_P",
                  "entrada_B", "saida_B", "custo"]:
            inf[c] = d[c].sum()
        tabela.append(inf)
    return pd.DataFrame(tabela)


def _reconciliar(arq, cadastro, sinais, painel, diario):
    """Compara os saldos com os diários M5 arquivados, inclusive fora do painel."""
    linhas, hashes = [], {}
    for atraso in [5, 10]:
        p = arq if atraso == 5 else arq.with_name(arq.name[:-6] + "_10.csv")
        if atraso == 10 and (not arq.name.endswith("_5.csv") or not p.exists()):
            continue
        hashes[str(p)] = sha(p)
        t = pd.read_csv(p, parse_dates=["data"]).set_index("data")
        if (not sinais[["P", "B", "disponivel"]].equals(t[["P", "B", "disponivel"]])
                or t.indeterminada.any()):
            raise ValueError(f"Sinais ou execução incompatíveis em {p}")
        t = t.join(painel[["fonte_minuto", "verificado"]])
        t = t.loc[t.P.ne(0)]
        m1 = diario.loc[(diario.atraso == atraso) & (diario.regra == "30min") & diario.ordem]
        cols = ["preco_entrada", "preco_saida", "P_6", "B_6"]
        pd.testing.assert_frame_equal(t.loc[t.verificado, cols], m1.set_index("data")[cols],
                                      check_dtype=False)
        for (fonte, dentro), g in t.groupby(["fonte_minuto", "verificado"]):
            linhas.append(dict(cadastro=cadastro, atraso=atraso, fonte_minuto=fonte,
                               no_painel=dentro, ordens=len(g), P_M5=g.P_6.sum(), B_M5=g.B_6.sum(),
                               excesso_M5=(g.P_6 - g.B_6).sum()))
    return pd.DataFrame(linhas), hashes


def estudar(args):
    if args.saida.exists():
        raise FileExistsError(args.saida)
    pasta = args.fontes
    meta = json.loads((pasta / "fontes.json").read_text(encoding="utf8"))
    for arq, codigo in meta["arquivos"].items():
        if sha(pasta / arq) != codigo:
            raise ValueError(f"Mudou a fonte {arq}")
    painel = pd.read_csv(pasta / "painel.csv", parse_dates=["data"]).set_index("data")
    minutos = pd.read_parquet(pasta / "aberturas.parquet")
    caminhos = {"principal": args.principal, "restrito": args.restrito}
    if args.adicional:
        caminhos["adicional"] = args.adicional
    if getattr(args, "fca", None):
        caminhos["atualizado"] = args.fca
    if getattr(args, "especie", None):
        caminhos["especie"] = args.especie
    diarios, disponibilidade, conciliacao, fontes = [], [], [], {}
    for nome, arq in caminhos.items():
        sinal = pd.read_csv(arq, parse_dates=["data", "decisao"]).set_index("data")
        d, c = executar(sinal, painel, minutos, nome)
        r, h = _reconciliar(arq, nome, sinal, painel, d)
        conciliacao.append(r)
        fontes.update(h)
        diarios.append(d)
        disponibilidade.append(c)
    diario, cobertura = pd.concat(diarios, ignore_index=True), pd.concat(disponibilidade)
    resumo = resumir(diario)
    anual = resumir(diario, anual=True)
    chaves = ["cadastro", "fonte_minuto", "regra", "atraso"]
    campos = ["pregoes", "operacoes", "P_6", "B_6", "excesso", "entrada_P", "saida_P"]
    pd.testing.assert_frame_equal(anual.groupby(chaves)[campos].sum(),
                                  resumo.set_index(chaves)[campos].sort_index())
    if not resumo.groupby(["cadastro", "fonte_minuto"])[["pregoes", "operacoes"]].nunique().eq(1).all().all():
        raise ValueError("Painel desbalanceado")
    manifesto = dict(comando=sys.argv, codigo_sha256=sha(Path(__file__)),
                     precos=str(pasta), dados=meta, sinais=fontes,
                     custo=6, ponto=.20, referencias=REFERENCIAS, dias=len(painel))
    args.saida.mkdir(parents=True, exist_ok=False)
    diario.to_csv(args.saida / "diarios.csv", index=False)
    pd.concat(conciliacao).to_csv(args.saida / "conciliacao_m5.csv", index=False)
    cobertura.to_csv(args.saida / "cobertura.csv")
    excl = cobertura.groupby(["cadastro", "fonte_minuto", "estado_painel"]).agg(
        pregoes=("P", "size"), ordens=("ordem", "sum"), ordens_incluidas=("ordem", "sum"))
    excl.loc[excl.index.get_level_values("estado_painel") != "operacao", "ordens_incluidas"] = 0
    excl.to_csv(args.saida / "exclusoes.csv")
    resumo.to_csv(args.saida / "resumo.csv", index=False)
    anual.to_csv(args.saida / "anual.csv", index=False)
    (args.saida / "manifesto.json").write_text(json.dumps(manifesto, indent=2), encoding="utf8")
    print(excl)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--fita", type=Path, default=FITA)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--principal", type=Path, default=ORIGINAL)
    p.add_argument("--restrito", type=Path, default=RESTRITO)
    p.add_argument("--adicional", type=Path)
    p.add_argument("--fca", type=Path)
    p.add_argument("--especie", type=Path)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--preparar", action="store_true")
    g.add_argument("--fontes", type=Path)
    args = p.parse_args()
    if args.preparar:
        preparar(args.saida, args.fita, args.workers)
    else:
        estudar(args)
