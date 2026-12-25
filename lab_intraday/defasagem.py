"""H43. Sensibilidade pós-inferência ao uso do último FCA com valores mobiliários."""
import argparse
import json
from pathlib import Path
import zipfile

import pandas as pd

from barras.dados import DATABASE
from .amplitude import amplitude
from .cadastro import ler
from .experimento import executar, resumo
from .fontes import futuro, manifesto, recorte, sha


CHAVE = ["data", "ticker", "emissor"]


def indice(pasta):
    ativos, fontes = ler(pasta)
    linhas = []
    for arq in sorted(pasta.glob("fca_cia_aberta_????.zip")):
        with zipfile.ZipFile(arq) as z, z.open(arq.stem + ".csv") as f:
            linhas.append(pd.read_csv(f, sep=";", dtype=str, encoding="latin1"))
    g = pd.concat(linhas, ignore_index=True).rename(
        columns={"CNPJ_CIA": "emissor", "ID_DOC": "documento_geral"})
    if not g.documento_geral.is_unique:
        raise ValueError("Documento geral repetido")
    g["recebido_geral"] = pd.to_datetime(g.DT_RECEB)
    g["efetivo"] = pd.concat([g.recebido_geral + pd.Timedelta(days=1),
                              pd.to_datetime(g.DT_REFER)], axis=1).max(axis=1)
    g["ordem"] = g.DT_REFER.str.replace("-", "", regex=False).astype("int64")*10000 + g.VERSAO.astype(int)
    g["detalhado"] = g.documento_geral.isin(ativos.ID_DOC)
    return g, fontes


def marcar(a, g):
    # Cada dia só enxerga os documentos já recebidos e eficazes.
    g = g.sort_values(["emissor", "efetivo", "ordem"])
    g = g[g.ordem.eq(g.groupby("emissor").ordem.cummax())].copy()
    g = g.drop_duplicates(["emissor", "efetivo"], keep="last").sort_values("efetivo")
    diarias = a.groupby(CHAVE + ["documento"]).size().reset_index(name="barras").sort_values("data")
    d = pd.merge_asof(diarias, g[["emissor", "documento_geral", "recebido_geral",
                                   "efetivo", "detalhado"]], left_on="data", right_on="efetivo",
                      by="emissor", direction="backward")
    if d.duplicated(CHAVE).any() or not d.recebido_geral.lt(d.data).all():
        raise ValueError("Documento inexistente, trocado no dia ou recebido após o corte")
    d["defasado"] = d.documento.ne(d.documento_geral)
    if (d.defasado & d.detalhado).any():
        raise ValueError("Divergência com documento estruturado disponível")
    return d


def diagnostico(args):
    pasta = args.saida
    pasta.mkdir(exist_ok=False, parents=True)
    dias = recorte()
    avaliacao = dias[dias.year >= 2020]
    info = manifesto(args, dias)
    g, fontes = indice(args.cvm)
    fontes.to_csv(pasta/"fontes.csv", index=False)
    g.to_csv(pasta/"indice.csv", index=False)
    a = pd.read_parquet(args.acoes, columns=["time", "ticker", "emissor", "open", "close", "documento"])
    a["data"] = a.time.dt.normalize()
    d = marcar(a, g)
    for corte in pd.to_datetime(["2021-01-04", "2024-05-20", "2026-08-03"]):
        teste = marcar(a[a.data <= corte], g[g.recebido_geral < corte])
        pd.testing.assert_frame_equal(teste.sort_values(CHAVE).reset_index(drop=True),
            d[d.data <= corte].sort_values(CHAVE).reset_index(drop=True))
    d.to_parquet(pasta/"documentos_por_dia.parquet", index=False)
    a = a.merge(d[CHAVE+["documento_geral", "defasado"]], on=CHAVE, validate="m:1")
    a[["time", "ticker", "emissor", "documento", "documento_geral", "defasado"]].to_parquet(
        pasta/"marcacao.parquet", index=False, compression="zstd")
    a.groupby([a.data.dt.year, "defasado"]).agg(barras=("time", "size"),
        tickers=("ticker", "nunique"), emissores=("emissor", "nunique")).to_csv(pasta/"cobertura.csv")
    win, info["WIN"] = futuro(args.m5, "WIN", dias)
    h, u, c = amplitude(win, dias, a)
    x, ux, cx = amplitude(win, dias, a[~a.defasado])
    ux.to_csv(pasta/"ranking_restrito.csv", index=False)
    ux[ux.selecionado.eq(True)].to_csv(pasta/"universo_restrito.csv", index=False)
    cx.to_csv(pasta/"componentes_restritos.csv", index=False)
    x.to_csv(pasta/"sinais_restritos.csv")
    ce = c.merge(d[CHAVE + ["defasado", "documento", "documento_geral"]], on=CHAVE,
                 how="left", validate="1:1")
    if ce.loc[~ce.ausente, "defasado"].isna().any():
        raise ValueError("Bloco sem cadastro")
    ce = ce.loc[~ce.ausente].copy()
    ce["defasado"] = ce.defasado.astype(bool)
    ce.to_csv(pasta/"exposicao_principal.csv", index=False)
    e = ce.groupby("data").agg(blocos=("ticker", "size"), defasados=("defasado", "sum"))
    e = e.reindex(avaliacao, fill_value=0)
    e["operacao"] = h.P.ne(0)
    e["disponivel"] = h.disponivel
    e["disponivel_restrito"] = x.disponivel
    e["operacao_restrita"] = x.P.ne(0)
    e["menos_36_sem_reselecao"] = (e.blocos >= 36) & (e.blocos - e.defasados < 36)
    e["exposta"] = e.defasados > 0
    e.to_csv(pasta/"exposicao_dia.csv")
    e.groupby(e.index.year).sum().to_csv(pasta/"exposicao_anual.csv")
    print("Barras, defasadas", len(a), a.defasado.sum(), flush=True)
    print(e.sum().to_string(), flush=True)
    print(e[e.operacao].sum().to_string(), flush=True)
    info.update(principal={}, confrontos_prefixos=["2021-01-04", "2024-05-20", "2026-08-03"],
                documentos=len(g), estruturados=int(g.detalhado.sum()), barras=len(a),
                barras_defasadas=int(a.defasado.sum()))
    tabelas = []
    for espera in [5, 10]:
        principal = executar(win, h.loc[avaliacao], "WIN", espera)
        restrito = executar(win, x.loc[avaliacao], "WIN", espera)
        arq = args.principal / f"H43_{espera}.csv"
        copia = pasta / f"principal_{espera}.csv"
        principal.to_csv(copia)
        if sha(arq) != sha(copia):
            raise ValueError("Diário principal não reproduzido")
        info["principal"][str(arq.resolve())] = sha(arq)
        restrito.to_csv(pasta/f"restrito_{espera}.csv")
        comuns = principal.disponivel & restrito.disponivel
        for nome, diario in [("principal", principal), ("restrito", restrito)]:
            for amostra, dados in [("calendario", diario), ("comuns", diario[comuns])]:
                if len(dados):
                    tabelas.append(resumo(dados, nome, "WIN", espera).assign(amostra=amostra))
        if espera == 5:
            pd.DataFrame(dict(comum=comuns, P=principal.P, P_restrito=restrito.P,
                                B=principal.B, B_restrito=restrito.B,
                                variacao_P=principal.P.ne(restrito.P) & comuns,
                                ambas=principal.P.ne(0) & restrito.P.ne(0),
                                inversao_P=principal.P.eq(-restrito.P) & principal.P.ne(0))).to_csv(
                                    pasta/"mudancas.csv")
            restrito.groupby(["estado", "motivo"]).size().to_csv(pasta/"motivos.csv")
    resumo_total = pd.concat(tabelas, ignore_index=True)
    resumo_total.to_csv(pasta/"resumo.csv", index=False)
    principais = resumo_total.query("ano == 'Total' and custo == 6")
    print(principais[["estudo", "amostra", "atraso", "pregoes", "disponiveis", "op_P", "P", "B",
                      "excesso", "DD", "inversoes", "indeterminadas"]].to_string(index=False))
    (pasta/"manifesto.json").write_text(json.dumps(info, ensure_ascii=False, indent=2,
                                                  default=str), encoding="utf-8")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--m5", type=Path, default=DATABASE)
    p.add_argument("--acoes", type=Path, default=Path("dados/acoes_historicas.parquet"))
    p.add_argument("--cvm", type=Path, default=Path("dados/cvm_fca_001"))
    p.add_argument("--principal", type=Path, required=True)
    p.add_argument("--saida", type=Path, required=True)
    diagnostico(p.parse_args())
