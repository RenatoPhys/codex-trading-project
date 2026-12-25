"""IDs gerais dos blocos usados no ranking e no voto da H43, sem consultar o WIN."""
from pathlib import Path
import argparse
import pandas as pd
from .documentos_fca import priorizar

FONTE = Path("resultados/lab_defasagem_001/documentos_por_dia.parquet")
CACHE = Path("dados/h43_fca_001")
ANT = Path("resultados/h43_revisionar_original_001")
ORIGINAL = Path("resultados/lab_h42_h43_h40_h41_003")


def localizar(d, pasta):
    u = pd.read_csv(pasta/"H43_universo.csv",parse_dates=["treino_inicio","treino_fim"])
    u = u[u.selecionado]
    d = d[d.barras.eq(6)]
    x = d.merge(u,on=["emissor","ticker"])
    mes = x.data.dt.to_period("M").astype(str)
    x["etapa"] = "formacao"
    x.loc[mes==x.mes,"etapa"] = "voto"
    y = x[(x.data.between(x.treino_inicio,x.treino_fim))|(x.etapa=="voto")].copy()
    return y.assign(versao=pasta.name)


def fila(saida,origem,universos,anteriores,arquivo):
    saida.mkdir(parents=True,exist_ok=False)
    d = pd.read_parquet(origem)
    x = pd.concat([localizar(d[d.defasado],p) for p in universos],ignore_index=True)
    x.to_csv(saida/"por_cesta.csv",index=False)
    x=x.drop_duplicates(["data","ticker"]).sort_values(["data","ticker"])
    exp = saida/"exposicao.csv"
    x.to_csv(exp,index=False)
    if not len(x):
        return
    r,_ = priorizar(Path("dados/cvm_fca_001"),exp)
    r.to_csv(saida/"prioridade.csv",index=False)
    excluir=set()
    for arq in anteriores:
        excluir.update(pd.read_csv(arq,dtype=str).documento_geral)
    b=r[~r.documento_geral.isin(excluir)]
    print(len(r),"IDs,",len(b),"adicionais")
    if arquivo and len(b):
        b[["documento_geral","url"]].to_csv(CACHE/arquivo,index=False,mode="x")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--saida",type=Path,required=True)
    p.add_argument("--novo",type=Path)
    p.add_argument("--arquivo")
    args=p.parse_args()
    if args.novo:
        fila(args.saida,args.novo/"documentos_por_dia.parquet",
             [args.novo/k for k in ["atualizado","atualizado_codigo","atualizado_b3"]],[],args.arquivo)
    else:
        fila(args.saida,FONTE,[ORIGINAL,ANT/"original_b3",ANT/"original_codigo",ANT/"sem_duplicidade"],
             [CACHE/"prioridade.csv"],args.arquivo)
