"""Sensibilidade descritiva a exigir apenas ON, PN ou UNT da véspera."""
import argparse
from pathlib import Path
import pandas as pd
from barras.dados import DATABASE
from .fontes import recorte, futuro
from .rever_h43 import simular
from .formacao_h43 import localizar


def compativel(d):
    a,b = d.especie_cvm.fillna(""),d.classe_b3.fillna("")
    return d.codigo_ok & (a.eq(b) | (a.str.startswith("PN") & b.str.startswith("PN")))


def executar(args):
    dias = recorte()
    win,_ = futuro(args.m5,"WIN",dias)
    a = pd.read_parquet(args.fonte/"acoes_atualizadas.parquet")
    b = pd.read_parquet(args.fonte/"b3_anterior.parquet")
    b["especie_ok"] = compativel(b)
    assert not (b.classe_ok & ~b.especie_ok).any()
    a = a.merge(b[["data","ticker","especie_ok"]],on=["data","ticker"],how="left",validate="m:1")
    assert not a.especie_ok.isna().any()
    simular(a[a.especie_ok],win,dias,args.saida)
    b[b.codigo_ok & ~b.especie_ok].groupby(["ticker","classe","classe_b3"]).data.agg(
        ["min","max","size"]).to_csv(args.saida/"divergencias.csv")
    v = pd.read_parquet(args.fonte/"documentos_por_dia.parquet")
    localizar(v[v.defasado],args.saida).to_csv(args.saida/"defasagem.csv",index=False)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fonte",type=Path,required=True)
    p.add_argument("--saida",type=Path,required=True)
    p.add_argument("--m5",type=Path,default=DATABASE)
    executar(p.parse_args())
