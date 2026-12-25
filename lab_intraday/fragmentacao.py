"""H42. Auditoria local da fita WIN e contagem condicionada por volume e preço."""
import argparse
import hashlib
import io
import json
import shutil
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.csv as pcsv

from barras.dados import DATABASE, OHLC, validate_index, validate_prices
from barras.negocios_volume import agregar, comparar, processar, sem_cancelados
from barras.volume import calendario, ler


ORIGEM = Path("resultados/volume/fontes_ticks_001")
ZIPS = DATABASE.parents[1] / "tick data" / "b3"
CAMPOS = ["fonte", "contrato", "compativel", "quantidade", "negocios", *OHLC]


def _hash(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _prefixo(dia, contrato, h, ids, acao, preco, q, inicio, corte):
    """Corta antes de validar IDs para não usar correções de fora do prefixo."""
    fim = np.searchsorted(h, corte, side="left")
    ok = sem_cancelados(ids[:fim], acao[:fim])
    ok &= h[:fim] >= inicio
    horas = h[:fim][ok]
    if not len(horas):
        raise ValueError("Bloco ausente")
    ms = horas // 10_000_000 * 3_600_000 + horas // 100_000 % 100 * 60_000 + horas % 100_000
    x = agregar(dia, ms, preco[:fim][ok], q[:fim][ok])
    return x.set_index("time").assign(contrato=contrato, fonte="B3")


def _do_pregao(t, dia):
    # Um mesmo arquivo por DataReferencia pode carregar registros de DataNegocio anterior.
    manter = pa.compute.equal(t["DataNegocio"], dia.date())
    removidos = len(t) - pa.compute.sum(manter).as_py()
    return (t.filter(manter) if removidos else t), removidos


def _revisar(registro):
    raw = (ZIPS / registro.arquivo).read_bytes()
    if hashlib.sha256(raw).hexdigest() != registro.sha256:
        raise ValueError("ZIP diferente do inventário: " + registro.arquivo)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        nome, = z.namelist()
        t = pcsv.read_csv(
            pa.BufferReader(z.read(nome)), read_options=pcsv.ReadOptions(use_threads=False),
            parse_options=pcsv.ParseOptions(delimiter=";"),
            convert_options=pcsv.ConvertOptions(
                include_columns=["DataReferencia", "DataNegocio", "CodigoInstrumento", "AcaoAtualizacao",
                                 "PrecoNegocio", "QuantidadeNegociada", "HoraFechamento",
                                 "CodigoIdentificadorNegocio"],
                auto_dict_encode=True, decimal_point=","))
    dia, contrato = registro.dia, registro.contrato
    if (any(c.null_count for c in t.columns) or len(t) != registro.linhas or
            t["CodigoInstrumento"].unique().to_pylist() != [contrato] or
            t["DataReferencia"].unique().to_pylist() != [dia.date()]):
        raise ValueError("Campos diferentes do inventário: " + registro.arquivo)
    if (t["AcaoAtualizacao"].to_numpy() != 0).sum() != registro.atualizacoes:
        raise ValueError("Ações inconsistentes: " + registro.arquivo)
    t, removidos = _do_pregao(t, dia)
    h, ids, acao, preco, q = (t[c].to_numpy() for c in
                              ["HoraFechamento", "CodigoIdentificadorNegocio",
                               "AcaoAtualizacao", "PrecoNegocio", "QuantidadeNegociada"])
    if (np.diff(h) < 0).any():
        raise ValueError("Relógio inconsistente: " + registro.arquivo)
    info = dict(dia=dia, contrato=contrato, arquivo=registro.arquivo, sha256=registro.sha256,
                atualizacoes=int(registro.atualizacoes), ids_repetidos=int(registro.ids_repetidos),
                outras_datas=removidos, acoes_hoje=int((acao != 0).sum()),
                ate_15h=int(((acao != 0) & (h < 150000000)).sum()))
    # HoraFechamento qualifica o evento registrado, não a chegada ao assinante.
    eventos = []
    for i in np.flatnonzero(acao != 0):
        anteriores = np.flatnonzero((ids == ids[i]) & (acao == 0))
        hora = int(h[anteriores[0]]) if len(anteriores) == 1 else None
        eventos.append(dict(dia=dia, contrato=contrato, id=int(ids[i]), acao=int(acao[i]),
                            originais=len(anteriores), hora_original=hora,
                            hora_evento=int(h[i]), conhecido_15h=h[i] < 150000000,
                            na_janela=hora is not None and 143000000 <= hora < 150000000))
    partes = []
    for nome, inicio, corte in [("15h", 143000000, 150000000), ("15h45", 150000000, 154500000)]:
        try:
            partes.append(_prefixo(dia, contrato, h, ids, acao, preco, q, inicio, corte))
            info["status_" + nome] = "ok"
        except ValueError as exc:
            info["status_" + nome] = str(exc)
    try:
        reconstruida = _prefixo(dia, contrato, h, ids, acao, preco, q, 0, 240000000)
        info["status_final"] = "ok"
    except ValueError as exc:
        info["status_final"] = str(exc)
        reconstruida = None
    return info, eventos, partes, reconstruida


def _compacta(t):
    return t[CAMPOS].sort_index().rename_axis("time")


def auditar(saida, workers=2):
    """Reaproveita a coleta reconciliada. Abre os ZIPs novos e os com revisões ou IDs repetidos."""
    saida = Path(saida)
    saida.mkdir(exist_ok=False, parents=True)
    base = ORIGEM / "reconciliacao"
    fontes = [ORIGEM/"WIN_fontes.csv", ORIGEM/"WIN_m5.csv", base/"WIN_m5.csv",
              base/"WIN_cancelamentos.csv", ORIGEM/"WIN_consolidado.csv"]
    shutil.copyfile(base/"WIN_cancelamentos.csv", saida/"WIN_cancelamentos.csv")
    f = pd.read_csv(base/"WIN_m5.csv", parse_dates=["time"]).set_index("time", verify_integrity=True)
    brutos = pd.read_csv(ORIGEM/"WIN_fontes.csv", parse_dates=["dia"]).query("fonte == 'B3'")
    win = ler("WIN")
    validate_index(win)
    validate_prices(win, 5)
    dias = calendario()
    novos, extras = [], []
    for p in sorted(ZIPS.glob("*.zip")):
        dia = pd.to_datetime(p.name[:10], format="%d-%m-%Y")
        if dia not in dias or p.name in set(brutos.arquivo):
            continue
        if dia in set(brutos.dia):
            raise ValueError("Mais de um ZIP WIN na mesma data")
        info, add = processar(("WIN", dia, p))
        if add is None and info.get("atualizacoes", 0) > 0:
            _, add = processar(("WIN", dia, p), corrigir=True)
        if add is not None:
            extras.append(comparar(add.set_index("time"), win))
        novos.append(info)
    if novos:
        brutos = pd.concat([brutos, pd.DataFrame(novos)], ignore_index=True)
        f = pd.concat([f, *extras], verify_integrity=True).sort_index()
    if brutos.dia.duplicated().any():
        raise ValueError("Inventário B3 duplicado")
    brutos.sort_values("dia").to_csv(saida/"inventario.csv", index=False)
    revisoes = brutos.loc[brutos.falha.notna() & brutos.falha.ne("")].sort_values("dia")
    antiga = _compacta(f)
    partes, log, eventos, finais = [], [], [], []
    with ThreadPoolExecutor(max_workers=workers) as executor:
        for i, (info, ev, rec, fim) in enumerate(executor.map(_revisar, revisoes.itertuples()), 1):
            partes.extend(rec)
            log.append(info)
            eventos.extend(ev)
            if fim is not None:
                finais.append(fim)
            if i % 10 == 0 or i == len(revisoes):
                print("Revisões WIN", i, "/", len(revisoes), flush=True)
    out = pd.DataFrame(log)
    out["presente_original"] = out.dia.isin(antiga.index.normalize())
    out.to_csv(saida/"revisoes.csv", index=False)
    pd.DataFrame(eventos).to_csv(saida/"eventos.csv", index=False)
    estavel = antiga.loc[~antiga.index.normalize().isin(revisoes.dia)]
    corrigida = _compacta(comparar(pd.concat(finais, verify_integrity=True), win))
    final = pd.concat([estavel, corrigida], verify_integrity=True).sort_index()
    final.to_csv(saida/"WIN_m5.csv")
    # Apenas a janela de decisão e a de conferência. A segunda nunca alimenta a primeira.
    prefixo = final.between_time("14:30", "15:40")
    estavel = prefixo.loc[~prefixo.index.normalize().isin(revisoes.dia)]
    refeito = _compacta(comparar(pd.concat(partes, verify_integrity=True), win))
    temporal = pd.concat([estavel, refeito], verify_integrity=True).sort_index()
    temporal.to_csv(saida/"WIN_15h.csv")
    a, b = prefixo.align(temporal)
    diff = a.compare(b, result_names=("final", "prefixo"))
    diff.columns = ["_".join(c) for c in diff.columns]
    diff.to_csv(saida/"alteracoes.csv")
    linhas = []
    for ver, frame in [("bruta", pd.read_csv(ORIGEM/"WIN_m5.csv",
                                               parse_dates=["time"]).set_index("time")),
                       ("original", pd.read_csv(base/"WIN_m5.csv",
                                                 parse_dates=["time"]).set_index("time")),
                       ("final", final), ("prefixo", temporal)]:
        for fonte, grupo in frame.groupby("fonte"):
            bloco = grupo.between_time("14:30", "14:55")
            compat = bloco.compativel.groupby(bloco.index.normalize()).sum() if "compativel" in bloco else None
            linhas.append(dict(versao=ver, fonte=fonte, inicio=grupo.index.min(), fim=grupo.index.max(),
                               dias=grupo.index.normalize().nunique(), barras=len(grupo), bloco=len(bloco),
                               seis_compativeis=int(compat.eq(6).sum()) if compat is not None else None))
    pd.DataFrame(linhas).to_csv(saida/"versoes.csv", index=False)
    meta = dict(fontes={str(p): _hash(p) for p in fontes}, zips=str(ZIPS),
                novos=novos, corte=str(dias[-1]), codigo=_hash(Path(__file__)),
                reproducao=f'python -m lab_intraday.fragmentacao --saida "{saida}" --workers {workers}')
    (saida/"manifesto.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf8")


def _ler_fita(fita):
    if isinstance(fita, pd.DataFrame):
        f = fita.copy()
        if "time" in f:
            f = f.set_index("time")
    else:
        f = pd.read_csv(fita, usecols=["time", *CAMPOS], parse_dates=["time"]).set_index("time")
    validate_index(f)
    if not f.index.equals(f.index.floor("5min")):
        raise ValueError("Fita fora da grade M5")
    return f


def _grade(dias, inicio, tamanho):
    return pd.DatetimeIndex(dias.repeat(tamanho) + pd.to_timedelta(
        np.tile(inicio + 5 * np.arange(tamanho), len(dias)), unit="min"), name="time")


def _motivo(situacoes):
    return np.select([x for x, _ in situacoes], [nome for _, nome in situacoes], default="")


def _lados(s, d):
    opera = (abs(s) >= 1) & np.isfinite(s) & (d != 0) & np.isfinite(d)
    return np.where(opera, np.sign(s), 0).astype(int), np.where(opera, np.sign(d), 0).astype(int)


def _informes(fita, dias):
    """Somente para explicação posterior. Códigos de revisão não entram no modelo."""
    rev = pd.DataFrame(index=dias, columns=["revisoes", "ids_repetidos", "revisoes_15h"])
    if not isinstance(fita, pd.DataFrame):
        pasta = Path(fita).parent
        for p in [pasta/"inventario.csv", pasta.parent/"WIN_fontes.csv"]:
            if p.exists():
                arq = pd.read_csv(p, parse_dates=["dia"]).query("fonte == 'B3'").set_index("dia")
                rev["revisoes"] = arq.atualizacoes
                rev["ids_repetidos"] = arq.ids_repetidos
                break
        if (pasta/"revisoes.csv").exists():
            arq = pd.read_csv(pasta/"revisoes.csv", parse_dates=["dia"]).set_index("dia")
            rev["revisoes_15h"] = arq.ate_15h
            rev.loc[rev.revisoes.eq(0), "revisoes_15h"] = 0
    return rev


def negocios(win, dias, fita):
    """Sinal às 15h e placebo na interseção temporal. Uma linha por pregão inclusive sem fonte."""
    from .regressao import ols

    validate_index(win)
    t = _grade(dias, 870, 6)
    w, f = win.reindex(t), _ler_fita(fita).reindex(t)
    m = len(dias)

    def matriz(x):
        return np.asarray(x).reshape(m, 6)

    def todo(x):
        return matriz(x).all(axis=1)

    q, n = [matriz(pd.to_numeric(f[k], errors="coerce").astype(float))
            for k in ("quantidade", "negocios")]
    validos = np.isfinite(q) & np.isfinite(n) & (q >= n) & (q == np.floor(q)) & (n == np.floor(n)) & (n > 0)
    contrato = matriz(f.contrato.fillna(""))
    fonte = matriz(f.fonte.fillna(""))
    motivo = _motivo([
        (todo(f.fonte.isna()), "sem_fita"),
        (~todo(f.fonte.notna()), "fita_incompleta"),
        (~todo(fonte == fonte[:, :1]), "fontes_misturadas"),
        (~todo(fonte == "B3"), "fonte_nao_B3"),
        (~todo(f.contrato.fillna("").str.fullmatch(r"WIN[FGHJKMNQUVXZ][0-9]{2}")), "sem_vencimento"),
        (~todo(contrato == contrato[:, :1]), "troca_vencimento"),
        (~todo(validos), "contagem_invalida"),
        (~todo(w[OHLC + ["volume"]].notna().all(axis=1)), "win_incompleto"),
        (~todo(w[OHLC].eq(f[OHLC]).all(axis=1)), "ohlc_divergente"),
        (~todo(q == matriz(w.volume)), "volume_divergente"),
        (~todo(f.compativel.eq(True)), "incompativel"),
    ])
    janela = motivo == ""
    r = np.diff(matriz(w.close.astype(float)), axis=1,
                prepend=matriz(w.open.astype(float))[:, :1])
    amplitude = matriz(w.high.astype(float) - w.low.astype(float))
    z_bruto = np.full((m, 6), np.nan)
    treino = np.zeros((m, 6), int)
    falha = np.full((m, 6), "", object)
    for j in range(6):
        x = np.column_stack([np.ones(m), np.log(np.where(janela, q[:, j], np.nan)),
                             np.log1p(amplitude[:, j]), np.log1p(abs(r[:, j]))])
        y = np.log(np.where(janela, n[:, j], np.nan))
        z_bruto[:, j], treino[:, j], _, falha[:, j] = ols(x, y, 60, 40)
    z = z_bruto.clip(-3, 3)
    d = r.sum(axis=1)
    denom = np.linalg.norm(r, axis=1)
    razao = _motivo([(motivo == x, x) for x in np.unique(motivo) if x] +
                    [((falha == x).any(axis=1), x) for x in np.unique(falha) if x])
    # D = 0 e caminho imóvel são condições de caixa, mesmo com regressão estimável.
    estimavel = (razao == "") & np.isfinite(z).all(axis=1)

    def livro(residuos, placebo=False):
        ok = estimavel & np.isfinite(residuos).all(axis=1)
        s = np.divide((residuos * r).sum(axis=1), denom, where=ok & (denom > 0),
                      out=np.full(m, np.nan))
        p, b = _lados(s, d)
        status = np.select([razao != "", ~ok, denom == 0, d == 0, p == 0],
                           [razao, "sem_residuo_anterior" if placebo else "sem_residuo",
                            "soma_quadratica_zero", "deslocamento_zero", "abaixo_corte"], "sinal")
        return pd.DataFrame(dict(P=p, B=b, decisao=dias + pd.Timedelta(hours=15), disponivel=ok,
                                 motivo=status, contrato=contrato[:, 0], janela=janela, D=d, S=s,
                                 norma=denom, treino=treino[:, 0]), index=dias)

    sinais = livro(z)
    placebo = livro(np.vstack([np.full((1, 6), np.nan), z[:-1]]), True)
    rev = _informes(fita, dias)
    detalhes = pd.DataFrame(dict(time=t, data=dias.repeat(6), N=n.ravel(), Q=q.ravel(),
                                  A=amplitude.ravel(), r=r.ravel(), z=z.ravel(), z_bruto=z_bruto.ravel(),
                                  treino=treino.ravel(), contrato=contrato.ravel(), fonte=fonte.ravel(),
                                  contribuicao=(r*z).ravel(), motivo_regressao=falha.ravel(),
                                  exclusao=motivo.repeat(6))).join(rev, on="data")
    cobertura = sinais.join(rev).assign(mes=dias.strftime("%Y-%m"), fonte=fonte[:, 0])
    cobertura["revisao"] = np.select([rev.revisoes.gt(0), rev.ids_repetidos.gt(0),
                                       rev.revisoes.eq(0)],
                                      ["cancelamento", "id_duplicado", "sem_acao"], default="sem_log")
    campos = ["mes", "contrato", "fonte", "motivo", "revisao"]
    cobertura = cobertura.groupby(campos, dropna=False, as_index=False).agg(
        dias=("janela", "size"), janelas=("janela", "sum"), disponiveis=("disponivel", "sum"),
        operacoes=("P", lambda x: x.ne(0).sum()))
    return sinais, placebo, detalhes, cobertura


def vencimento(win, dias, fita):
    """Confere separadamente o caminho B3 após a decisão. Nunca filtra as entradas."""
    f = _ler_fita(fita)
    contrato = f.contrato.reindex(dias + pd.Timedelta(minutes=870)).fillna("").to_numpy()
    antes = pd.Series(contrato).shift().fillna("").to_numpy()
    valido = pd.Series(contrato).str.fullmatch(r"WIN[FGHJKMNQUVXZ][0-9]{2}").to_numpy()
    anterior = pd.Series(antes).str.fullmatch(r"WIN[FGHJKMNQUVXZ][0-9]{2}").to_numpy()
    res = pd.DataFrame(dict(contrato=contrato, rolagem=np.where(valido & anterior,
                                                                contrato != antes, np.nan)), index=dias)
    t = _grade(dias, 900, 9)
    c, w = f.reindex(t), win.reindex(t)
    certo = (c.fonte.eq("B3") & c.contrato.eq(contrato.repeat(9)) & c.open.gt(0)).to_numpy()
    ok = certo.reshape(-1, 9) & valido[:, None]
    abre = c.open.to_numpy().reshape(-1, 9)
    iguais = ok & (abre == w.open.to_numpy().reshape(-1, 9))
    comp = (c.compativel.eq(True) & c.quantidade.eq(w.volume) &
            c[OHLC].eq(w[OHLC]).all(axis=1)).to_numpy().reshape(-1, 9) & ok
    for j in range(9):
        res[f"open_15{5*j:02}"] = abre[:, j]
    for atraso in (5, 10):
        i = atraso // 5
        res[f"ok_{atraso}"] = ok[:, i:i+7].all(axis=1)
        res[f"aberturas_iguais_{atraso}"] = iguais[:, i:i+7].all(axis=1)
        res[f"compativel_{atraso}"] = comp[:, :i+7].all(axis=1)
        res[f"entrada_{atraso}"] = abre[:, i]
        res[f"saida_{atraso}"] = abre[:, i+6]
    return res


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--workers", type=int, default=2)
    args = p.parse_args()
    auditar(args.saida, args.workers)
