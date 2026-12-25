"""Reexaminar H43 sem alterar os sinais ou as fontes da pesquisa inicial."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd

from barras.dados import DATABASE
from .amplitude import amplitude
from .b3_h43 import comparar
from .cadastro import ler, intervalos, mapa
from .defasagem import indice, marcar
from .experimento import executar, resumo
from .fontes import recorte, sha, futuro, manifesto

ORIGEM = Path("resultados/lab_h42_h43_h40_h41_003")
RESTRITO = Path("resultados/lab_defasagem_001")
CHAVE = ["data","ticker"]


def anexar(base, g, documentos):
    """Exige que a identificação do arquivo individual coincida com o índice geral."""
    if documentos.ID_Documento.isin(base.ID_DOC).any():
        raise ValueError("Anexo já estruturado")
    geral = g.rename(columns={"emissor":"CNPJ_CIA", "documento_geral":"ID_DOC"})
    complemento = documentos[list(base.columns[:18])].merge(
        geral[["ID_DOC","DT_RECEB","CNPJ_CIA","DT_REFER","VERSAO"]],
        left_on="ID_Documento",right_on="ID_DOC",how="left",validate="m:1")
    if not (complemento.CNPJ_Companhia.eq(complemento.CNPJ_CIA)
            & complemento.Data_Referencia.eq(complemento.DT_REFER)
            & complemento.Versao.eq(complemento.VERSAO)).all():
        raise ValueError("Identidade divergente")
    return pd.concat([base,complemento],ignore_index=True)


def juntar(base, vinculo):
    if base.duplicated(["time","ticker"]).any():
        raise ValueError("Barras repetidas")
    x = base.drop(columns=["emissor"],errors="ignore").merge(vinculo,on=CHAVE,how="inner",validate="m:1")
    assert (x.recebido<x.data).all()
    return x


def anterior(a,b,dias):
    """Para t usa somente a fotografia do pregão imediatamente anterior."""
    if not dias.is_monotonic_increasing or not dias.is_unique:
        raise ValueError("Calendário fora de ordem")
    anterior = pd.Series(dias[1:],index=dias[:-1])
    previa = b.loc[b.data.isin(dias[:-1])].copy()
    previa["referencia"] = previa.data
    previa["data"] = previa.data.map(anterior)
    d = a[[*CHAVE,"classe","emissor"]].drop_duplicates()
    s = comparar(d,previa)
    ok = s.referencia.isna() | (s.referencia < s.data)
    if not ok.all():
        raise ValueError("Cotação de referência futura")
    s["codigo_ok"] = s["isin"].notna()
    s["classe_ok"] = s.status.isin(["coincide","pn_sem_subclasse"])
    return s


def simular(a, win, dias, saida):
    saida.mkdir(exist_ok=False)
    s, ranking, cesta = amplitude(win,dias,a)
    s.to_csv(saida/"H43_sinais.csv")
    ranking[ranking.selecionado].to_csv(saida/"H43_universo.csv",index=False)
    cesta.to_csv(saida/"H43_componentes.csv",index=False)
    res = []
    for minuto in (5,10):
        d = executar(win,s.loc["2020":],"WIN",minuto)
        d.to_csv(saida/f"H43_{minuto}.csv")
        res.append(resumo(d,saida.name,"WIN",minuto))
    tab = pd.concat(res,ignore_index=True)
    tab.to_csv(saida/"resumo.csv",index=False)
    print(tab.query("ano=='Total' and custo==6")[["estudo","atraso","disponiveis","op_P","P","excesso","DD"]].to_string(index=False),flush=True)
    return tab


def rodar(args):
    saida = args.saida
    saida.mkdir(parents=True,exist_ok=False)
    dias = recorte()
    meta = manifesto(args,dias)
    win,meta["WIN"] = futuro(args.m5,"WIN",dias)
    original = pd.read_parquet(args.original)
    original["data"] = original.time.dt.normalize()
    b = pd.read_parquet(args.b3)
    nom = "atualizado" if args.documentos else "original"
    if args.documentos:
        base, fontes = ler(args.cvm)
        fontes.to_csv(saida/"fontes_cvm.csv", index=False)
        g,_ = indice(args.cvm)
        novos = pd.read_csv(args.documentos,dtype=str)
        revisado = anexar(base,g,novos)
        f = intervalos(revisado)
        f.to_csv(saida/"sessoes_fca.csv",index=False)
        v, amb = mapa(f,dias)
        amb.to_csv(saida/"ambiguas.csv",index=False)
        barras = pd.read_parquet(args.tickers)
        barras["data"] = barras.time.dt.normalize()
        a = juntar(barras,v)
        chaves = ["data","ticker","emissor","classe","documento"]
        velho = original.groupby(chaves,observed=True).size().rename("barras_orig").reset_index()
        atual = a.groupby(chaves,observed=True).size().rename("barras_novas").reset_index()
        dif = velho.merge(atual,on=CHAVE,how="outer",suffixes=("_orig","_nova"),validate="1:1")
        dif["estado"] = np.select([dif.barras_novas.isna(),dif.barras_orig.isna(),
             dif.emissor_orig.ne(dif.emissor_nova),dif.classe_orig.ne(dif.classe_nova),
             dif.documento_orig.ne(dif.documento_nova)],
             ["perdeu","ganhou","mudou_emissor","mudou_classe","mudou_documento"],default="inalterado")
        dif.groupby("estado").agg(tickers=("ticker","nunique"),blocos=("ticker","size"),
                                  barras_orig=("barras_orig","sum"),barras_novas=("barras_novas","sum")).to_csv(saida/"alteracoes.csv")
        dif[dif.estado.ne("inalterado")].to_csv(saida/"vinculos_alterados.csv",index=False)
        g["detalhado"] = g.documento_geral.isin(revisado.ID_DOC)
        diag = marcar(a,g)
        diag.to_parquet(saida/"documentos_por_dia.parquet",index=False)
        a = a.merge(diag[[*CHAVE,"defasado"]],on=CHAVE,validate="m:1")
        a.to_parquet(saida/"acoes_atualizadas.parquet",compression="zstd",index=False)
        meta["novos_anexos"] = int(novos.ID_Documento.nunique())
        for corte in pd.to_datetime(["2022-05-02","2024-06-03","2025-07-11"]):
            curto = revisado[pd.to_datetime(revisado.DT_RECEB)<corte]
            sub,_ = mapa(intervalos(curto),dias[dias<=corte])
            def ordenar(x):
                return x.sort_values(CHAVE).reset_index(drop=True)
            pd.testing.assert_frame_equal(ordenar(sub),ordenar(v[v.data<=corte]))
    else:
        a = original
    s = anterior(a,b,dias)
    s.to_parquet(saida/"b3_anterior.parquet",index=False)
    s.groupby(["status","ticker","classe","classe_b3"],dropna=False).agg(
         inicio=("data","min"),fim=("data","max"),datas=("data","size")).to_csv(saida/"b3_por_ticker.csv")
    a = a.merge(s[[*CHAVE,"codigo_ok","classe_ok"]],on=CHAVE,how="left",validate="m:1")
    if a.codigo_ok.isna().any():
        raise ValueError("Junção incompleta")
    salvar = lambda mask,n: simular(a.loc[mask,["ticker","emissor","time","open","close"]],win,dias,saida/n)
    linhas = []
    if args.documentos:
        linhas.append(salvar(a.emissor.notna(),nom))
        linhas.append(salvar(~a.defasado,"restrito_atualizado"))
    else:
        linhas.append(salvar(a.ticker.ne("NATU3")|a.codigo_ok,"sem_duplicidade"))
    linhas.append(salvar(a.codigo_ok,nom+"_codigo"))
    linhas.append(salvar(a.classe_ok,nom+"_b3"))
    pd.concat(linhas,ignore_index=True).to_csv(saida/"resumo.csv",index=False)
    (saida/"manifesto.json").write_text(json.dumps(meta,indent=2,ensure_ascii=False,default=str),encoding="utf8")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--m5",type=Path,default=DATABASE)
    p.add_argument("--original",type=Path,default=Path("dados/acoes_historicas.parquet"))
    p.add_argument("--tickers",type=Path,default=Path("dados/acoes_tickers.parquet"))
    p.add_argument("--cvm",type=Path,default=Path("dados/cvm_fca_001"))
    p.add_argument("--b3",type=Path,default=Path("resultados/h43_b3_002/vista.parquet"))
    p.add_argument("--documentos",type=Path)
    p.add_argument("--saida",type=Path,required=True)
    rodar(p.parse_args())
