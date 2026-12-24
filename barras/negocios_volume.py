"""Audita negócios locais sem estimar o agressor a partir de preços.

Usa uma única captura por data e fonte. Para a conferência principal
prefere os ZIPs B3 com ID e fração de segundo. Mantém os demais extratos
separados, inclusive nas datas em que as coberturas se sobrepõem.
"""

import argparse
import hashlib
import io
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pcsv
import pyarrow.parquet as pq

from .dados import DATABASE, OHLC


def agregar(dia, hora, preco, q, lado=None):
    """Horário em ms desde meia-noite, em ordem de fita. Não deduplica por preço."""
    if not len(hora) or (np.diff(hora) < 0).any():
        raise ValueError("Fita vazia ou ordem temporal insegura")
    if hora[0] < 0 or hora[-1] >= 86_400_000:
        raise ValueError("Dia incompatível")
    if not (np.isfinite(preco).all() and np.isfinite(q).all() and
            (preco > 0).all() and (q > 0).all()):
        raise ValueError("Preço ou quantidade inválida")
    blocos = hora // 300_000
    inicio = np.r_[0, np.flatnonzero(np.diff(blocos)) + 1]
    fim = np.r_[inicio[1:], len(hora)]
    marca = blocos[inicio] * 300_000
    posterior = np.searchsorted(hora, marca, side="right")
    # Quando todos os negócios caíram no exato instante da decisão, não
    # busque um preço no M5 seguinte. O arquivo pode ter precisão de 1 s.
    dentro = posterior < fim
    pos = np.minimum(posterior, len(hora) - 1)
    total = np.add.reduceat(q, inicio)
    dados = pd.DataFrame(dict(
        time=dia + pd.to_timedelta(marca, unit="ms"),
        open=preco[inicio], high=np.maximum.reduceat(preco, inicio),
        low=np.minimum.reduceat(preco, inicio), close=preco[fim-1],
        quantidade=total, vwap=np.add.reduceat(q * preco, inicio) / total,
        negocios=fim-inicio,
        primeiro_apos=np.where(dentro, preco[pos], np.nan),
        hora_apos=(dia + pd.to_timedelta(hora[pos], unit="ms")).where(dentro),
        compra=np.nan, venda=np.nan,
    ))
    if lado is not None:
        dados["compra"] = np.add.reduceat(q * (lado == 1), inicio)
        dados["venda"] = np.add.reduceat(q * (lado == -1), inicio)
    return dados


def sem_cancelados(ids, acoes):
    """Retira o original e o cancelamento somente se a relação for 1:1."""
    if ((acoes != 0) & (acoes != 2)).any():
        raise ValueError("Ação desconhecida")
    originais = ids[acoes == 0]
    revertidos = ids[acoes == 2]
    originais.sort()
    if (originais[1:] == originais[:-1]).any():
        raise ValueError("Negócio novo repetido")
    if len(np.unique(revertidos)) != len(revertidos):
        raise ValueError("Cancelamento repetido")
    excluir = np.isin(ids, revertidos)
    if excluir.sum() != 2 * len(revertidos):
        raise ValueError("Cancelamento sem negócio correspondente")
    return ~excluir


def b3(raw, dia, info, corrigir=False):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if len(z.namelist()) != 1:
            raise ValueError("ZIP exige exatamente uma fita")
        conteudo = z.read(z.namelist()[0])
    tab = pcsv.read_csv(
        pa.BufferReader(conteudo),
        read_options=pcsv.ReadOptions(block_size=8 << 20, use_threads=False),
        parse_options=pcsv.ParseOptions(delimiter=";"),
        convert_options=pcsv.ConvertOptions(
            include_columns=["DataReferencia", "CodigoInstrumento", "AcaoAtualizacao",
                             "PrecoNegocio", "QuantidadeNegociada", "HoraFechamento",
                             "CodigoIdentificadorNegocio"], auto_dict_encode=True, decimal_point=","),
    )
    del conteudo
    info["linhas"] = len(tab)
    codigos = tab["CodigoInstrumento"].unique().to_pylist()
    if len(codigos) != 1 or tab["DataReferencia"].unique().to_pylist() != [dia.date()]:
        raise ValueError("Contrato múltiplo ou data incompatível")
    info["contrato"] = codigos[0]
    info["nulos"] = sum(c.null_count for c in tab.columns)
    if info["nulos"]:
        raise ValueError("Campo obrigatório nulo")
    acoes = tab["AcaoAtualizacao"].to_numpy()
    info["atualizacoes"] = int((acoes != 0).sum())
    if corrigir:
        ok = sem_cancelados(tab["CodigoIdentificadorNegocio"].to_numpy(), acoes)
        tab = tab.filter(pa.array(ok))
        info["ids_repetidos"] = info["atualizacoes"]
    else:
        ids = tab["CodigoIdentificadorNegocio"].to_numpy().copy()
        ids.sort()
        info["ids_repetidos"] = int((ids[1:] == ids[:-1]).sum())
        del ids
        if info["ids_repetidos"] or info["atualizacoes"]:
            raise ValueError("ID repetido ou ação diferente de zero, dia em quarentena")
    h = tab["HoraFechamento"].to_numpy()
    hora = (h // 10_000_000 * 3_600_000 + h // 100_000 % 100 * 60_000 + h % 100_000)
    return agregar(dia, hora, tab["PrecoNegocio"].to_numpy(),
                   tab["QuantidadeNegociada"].to_numpy())


def consolidado(raw, dia, info):
    tab = pq.ParquetFile(pa.BufferReader(raw)).read(
        columns=["Ativo", "data_trade", "Preço", "Quantidade", "Tipo"], use_threads=False)
    info["linhas"] = len(tab)
    codigos = tab["Ativo"].unique().to_pylist()
    if len(codigos) != 1:
        raise ValueError("Contrato múltiplo")
    info["contrato"] = codigos[0]
    info["nulos"] = sum(c.null_count for c in tab.columns)
    if info["nulos"]:
        raise ValueError("Campo obrigatório nulo")
    hora = tab["data_trade"].to_numpy().astype("datetime64[ms]").astype(np.int64)
    hora -= dia.value // 1_000_000
    preco, q = (tab[c].to_numpy() for c in ["Preço", "Quantidade"])
    lado = None
    if pa.types.is_integer(tab["Tipo"].type):
        info["fonte"] = "MT5"
        # COPY_TICKS_ALL também registra cotações. LAST=8, VOLUME=16.
        # BUY=32, SELL=64. Ambos os bits simultâneos são ambíguos.
        flags = tab["Tipo"].to_numpy()
        manter = (flags & 24) != 0
        info["cotacoes"] = int((~manter).sum())
        if info["cotacoes"]:
            hora, preco, q, flags = (x[manter] for x in [hora, preco, q, flags])
        bits = flags & 96
        lado = (bits == 32).astype(np.int8) - (bits == 64)
    elif "Comprador" in tab["Tipo"].unique().to_pylist():
        info["fonte"] = "Profit"
        tipo = tab["Tipo"].combine_chunks().dictionary_decode()
        lado = (pc.equal(tipo, "Comprador").to_numpy(zero_copy_only=False).astype(np.int8)
                - pc.equal(tipo, "Vendedor").to_numpy(zero_copy_only=False))
        # Exportação na ordem inversa da fita, inclusive dentro do segundo.
        hora, preco, q, lado = (x[::-1] for x in [hora, preco, q, lado])
    else:
        info["fonte"] = "B3_sem_ID"
    info["zeros"] = int((q == 0).sum())
    info["negativos"] = int((q < 0).sum())
    return agregar(dia, hora, preco, q, lado)


def processar(tarefa, corrigir=False):
    ativo, dia, arq = tarefa
    zipado = arq.suffix == ".zip"
    info = dict(ativo=ativo, dia=dia, fonte="B3" if zipado else "Parquet",
                arquivo=arq.name, falha="")
    try:
        raw = arq.read_bytes()
        info["sha256"] = hashlib.sha256(raw).hexdigest()
        dados = b3(raw, dia, info, corrigir) if zipado else consolidado(raw, dia, info)
        if not info["contrato"].startswith(ativo):
            raise ValueError("Ativo incompatível")
        dados["contrato"] = info["contrato"]
        dados["fonte"] = info["fonte"]
        info["negocios"] = len(dados) and dados.negocios.sum()
        return info, dados
    except Exception as erro:
        info["falha"] = str(erro)
        return info, None


def coletar(pasta, workers):
    pasta.mkdir(exist_ok=False, parents=True)
    for ativo, subpasta in [("WDO", "tick data WDO"), ("WIN", "tick data")]:
        base = DATABASE.parents[1] / subpasta
        zips = sorted(base.joinpath("b3").glob("*.zip"))
        pqs = sorted(base.joinpath(f"{ativo}.parquet").glob("anomesdia=*/*.parquet"))
        tarefas = [(ativo, pd.to_datetime(p.stem[:10], format="%d-%m-%Y"), p) for p in zips]
        tarefas += [(ativo, pd.to_datetime(p.parent.name[-8:], format="%Y%m%d"), p)
                    for p in pqs]
        if len({(d, p.suffix) for _, d, p in tarefas}) != len(tarefas):
            raise ValueError("Mais de uma fita por dia e fonte")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            registros, barras = [], []
            for i, (info, dados) in enumerate(pool.map(processar, reversed(tarefas)), 1):
                registros.append(info)
                if dados is not None:
                    barras.append(dados)
                elif sum(bool(r["falha"]) for r in registros) <= 10:
                    print(info["arquivo"], info["falha"], flush=True)
                if i % 100 == 0 or i == len(tarefas):
                    print(ativo, i, "/", len(tarefas), "falhas",
                          sum(bool(r["falha"]) for r in registros), flush=True)
                if i == len(pqs):
                    pd.DataFrame(registros).to_csv(pasta/f"{ativo}_particoes.csv", index=False)
                    pd.concat(barras).sort_values("time").to_csv(
                        pasta/f"{ativo}_consolidado.csv", index=False)
            pd.DataFrame(registros).to_csv(pasta/f"{ativo}_fontes.csv", index=False)
            fita = pd.concat(barras).sort_values("time")
            fita[fita.fonte == "B3"].to_csv(pasta/f"{ativo}_b3.csv", index=False)
            dias_b3 = [r["dia"] for r in registros if r["fonte"] == "B3"]
            principal = fita[(fita.fonte == "B3") | ~fita.time.dt.normalize().isin(dias_b3)]
            if principal.time.duplicated().any():
                raise ValueError("Interseção de fontes")
            principal.to_csv(pasta/f"{ativo}_m5.csv", index=False)


def csv_mt5(arq):
    data = pd.to_datetime(arq.stem[-10:], format="%d-%m-%Y")
    raw = arq.read_bytes()
    info = dict(arquivo=arq.name, data=data, sha256=hashlib.sha256(raw).hexdigest())
    if len(raw) < 64:
        return dict(info, falha="sem linhas")
    tab = pcsv.read_csv(
        pa.BufferReader(raw), read_options=pcsv.ReadOptions(use_threads=False),
        convert_options=pcsv.ConvertOptions(include_columns=["time", "volume", "flags"]))
    h = tab["time"].to_numpy().astype("datetime64[s]").astype(np.int64) - data.value//10**9
    f = tab["flags"].to_numpy()
    manter = (h >= 14*3600) & (h < 14*3600+1800) & ((f & 24) != 0)
    q, bits = tab["volume"].to_numpy()[manter], f[manter] & 96
    return dict(info, n=len(q), total=q.sum(), compra=q[bits == 32].sum(),
                venda=q[bits == 64].sum(), falha="")


def extras(pasta, workers):
    existentes = pd.read_csv(pasta/"WIN_particoes.csv", parse_dates=["dia"])
    datas = set(existentes.loc[existentes.fonte == "MT5", "dia"])
    arquivos = [a for a in (DATABASE.parents[1]/"tick data"/"mt5").glob("*.csv")
                if pd.to_datetime(a.stem[-10:], format="%d-%m-%Y") not in datas]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        x = pd.DataFrame(pool.map(csv_mt5, arquivos)).sort_values("data")
    x.to_csv(pasta/"WIN_mt5_suplementar.csv", index=False, mode="x")
    print(x.groupby(x.data.dt.year)[["n", "total", "compra", "venda"]].sum())


def recuperar(pasta, saida, ativo, workers):
    """Segunda passada somente nos ZIPs com atualizações, mantendo o diagnóstico bruto."""
    inventario = pd.read_csv(pasta/f"{ativo}_fontes.csv", parse_dates=["dia"])
    afetados = inventario[(inventario.fonte == "B3") & (inventario.atualizacoes > 0)]
    base = DATABASE.parents[1]/("tick data" if ativo == "WIN" else "tick data WDO")/"b3"
    def corrigir(linha):
        info, dados = processar((ativo, linha.dia, base/linha.arquivo), corrigir=True)
        if info["sha256"] != linha.sha256:
            raise ValueError("O arquivo bruto mudou desde a extração")
        return info, dados
    brutos = [pd.read_csv(pasta/f"{ativo}_m5.csv", parse_dates=["time"])]
    logs = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for info, dados in pool.map(corrigir, afetados.itertuples()):
            logs.append(info)
            if dados is not None:
                brutos.append(dados)
    pd.DataFrame(logs).to_csv(saida/f"{ativo}_cancelamentos.csv", index=False)
    return pd.concat(brutos).set_index("time", verify_integrity=True).sort_index()


def comparar(fita, m5):
    """Deixa lacunas identificáveis e avalia OHLC e contratos separadamente."""
    f = fita.join(m5[OHLC+["volume"]].astype(float), rsuffix="_m5", validate="1:1")
    f = f.rename(columns={"open_m5": "abertura_m5"})
    f["sem_m5"] = f.abertura_m5.isna()
    for c in OHLC:
        nome = "abertura_m5" if c == "open" else c + "_m5"
        f["dif_" + c] = (f[c] - f[nome]).abs()
    f["dif_volume"] = (f.volume - f.quantidade).abs()
    f["ohlc_igual"] = f[["dif_"+c for c in OHLC]].eq(0).all(axis=1)
    f["volume_igual"] = f.dif_volume.eq(0)
    f["compativel"] = f.ohlc_igual & f.volume_igual
    f["razao_volume"] = f.quantidade / f.volume.where(f.volume > 0)
    return f


def vwap_win(f):
    """A comparação de VWAP exige 24 M5 idênticos e um único contrato no dia."""
    x = f.between_time("10:00", "12:00", inclusive="left").copy()
    x["pv"] = x.vwap * x.quantidade
    y = x.groupby(x.index.normalize()).agg(
        fonte=("fonte", "first"), contrato=("contrato", "first"),
        barras=("quantidade", "size"), quantidade=("quantidade", "sum"),
        negocios=("negocios", "sum"), pv=("pv", "sum"), compativel=("compativel", "all"),
        contratos=("contrato", "nunique"), fontes=("fonte", "nunique"))
    y["compativel"] &= (y.barras == 24) & (y.contratos == 1) & (y.fontes == 1)
    y["vwap"] = y.pop("pv") / y.quantidade
    return y.rename_axis("data")


def rolamentos(f, dias):
    d = f.groupby(f.index.normalize()).agg(
        fonte=("fonte", "first"), contrato=("contrato", "first"),
        compativeis=("compativel", "sum"), barras=("fonte", "size"))
    efetivo = d.contrato.where(~d.contrato.str.contains("@", regex=False))
    d["anterior"] = efetivo.reindex(dias).shift(1)
    d["rolagem"] = efetivo.ne(d.anterior).astype(float).where(
        efetivo.notna() & d.anterior.notna())
    return d.rename_axis("data")


def agressao(f):
    bloco = f.between_time("14:00", "14:30", inclusive="left")
    x = bloco.groupby(bloco.index.normalize()).agg(
        fonte=("fonte", "first"), contrato=("contrato", "first"),
        barras=("quantidade", "size"), total=("quantidade", "sum"),
        n=("negocios", "sum"), compra=("compra", lambda v: v.sum(min_count=1)),
        venda=("venda", lambda v: v.sum(min_count=1)), reconciliado=("compativel", "all"))
    x["fracao"] = (x.compra + x.venda) / x.total
    x["ambos_lados"] = (x.compra > 0) & (x.venda > 0)
    x["atingiu_95"] = x.fracao >= .95
    x["completo"] = x.barras == 6
    return x.rename_axis("data")


def auditar(pasta, workers):
    from .volume import ler, calendario
    saida = pasta/"reconciliacao"
    saida.mkdir(exist_ok=False)
    rolagens, entradas, mensal, resumo, dif = [], [], [], [], []
    for ativo in ["WDO", "WIN"]:
        m5 = ler(ativo)
        fita = recuperar(pasta, saida, ativo, workers)
        f = comparar(fita, m5)
        f.to_csv(saida/f"{ativo}_m5.csv")
        horarios = ["11:30", "11:35", "15:00", "15:05"] if ativo == "WDO" else [
            "12:00", "12:05", "14:30", "14:35"]
        entradas.append(f[f.index.strftime("%H:%M").isin(horarios)].assign(ativo=ativo))
        rolagens.append(rolamentos(f, calendario()).assign(ativo=ativo))
        if ativo == "WIN":
            vwap_win(f).to_csv(saida/"vwap_win.csv")
            original = pd.read_csv(pasta/"WIN_consolidado.csv", parse_dates=["time"])
            # O consolidado Profit ou MT5 precisa de auditoria de lado mesmo em
            # datas nas quais o controle de quantidade prefere a fita da bolsa.
            for nome, z in [("principal", f), ("consolidado", comparar(
                    original.set_index("time"), m5))]:
                v5 = agressao(z)
                v5.to_csv(saida/f"v5_{nome}.csv")
                v5.groupby([v5.index.to_period("M").rename("mes"), "fonte"]).agg(
                    dias=("n", "size"), completos=("completo", "sum"), negocios=("n", "sum"),
                    quantidade=("total", "sum"), ambos=("ambos_lados", "sum"),
                    fracao_media=("fracao", "mean"), cobertura95=("atingiu_95", "sum"),
                    reconciliados=("reconciliado", "sum")).to_csv(saida/f"v5_{nome}_mensal.csv")
        d = f.loc[~f.compativel, ["fonte", "contrato", "sem_m5", "dif_volume",
                                 *["dif_"+c for c in OHLC]]]
        dif.append(d.assign(ativo=ativo))
        for (mes, fonte), z in f.groupby([f.index.to_period("M"), "fonte"]):
            dias = z.index.normalize().unique()
            r = dict(ativo=ativo, fonte=fonte, mes=str(mes), dias=len(dias),
                     contratos="|".join(z.contrato.unique()), barras=len(z),
                     negocios=z.negocios.sum(), sem_m5=z.sem_m5.sum(),
                     m5_sem_ticks=len(m5.index[m5.index.normalize().isin(dias)].difference(z.index)),
                     volume_igual=z.volume_igual.sum(), ohlc_igual=z.ohlc_igual.sum(),
                     compativeis=z.compativel.sum(), razao_mediana=z.razao_volume.median())
            for c in [*OHLC, "volume"]:
                delta = z["dif_"+c]
                r[c+"_abs_max"] = delta.max()
                r[c+"_abs_medio"] = delta.mean()
                r[c+"_fracao"] = delta.dropna().eq(0).mean()
            mensal.append(r)
        for fonte, z in f.groupby("fonte"):
            resumo.append(dict(ativo=ativo, fonte=fonte, inicio=z.index.min(), fim=z.index.max(),
                               dias=len(z.index.normalize().unique()), barras=len(z),
                               volume_igual=z.volume_igual.sum(), ohlc_igual=z.ohlc_igual.sum(),
                               compativeis=z.compativel.sum(), razao_mediana=z.razao_volume.median()))
    pd.concat(rolagens).to_csv(saida/"rolagens.csv")
    pd.concat(entradas).to_csv(saida/"entradas.csv")
    pd.concat(dif).to_csv(saida/"diferencas.csv")
    pd.DataFrame(mensal).to_csv(saida/"mensal.csv", index=False)
    pd.DataFrame(resumo).to_csv(saida/"resumo.csv", index=False)
    print(pd.DataFrame(resumo).to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    tarefa = parser.add_mutually_exclusive_group(required=True)
    tarefa.add_argument("--coletar", type=Path)
    tarefa.add_argument("--extras", type=Path)
    tarefa.add_argument("--conferir", type=Path)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.coletar:
        coletar(args.coletar, args.workers)
    elif args.extras:
        extras(args.extras, args.workers)
    else:
        auditar(args.conferir, args.workers)
