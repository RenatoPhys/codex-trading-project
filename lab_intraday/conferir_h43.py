"""Reconciliação dos diagnósticos de cadastro e dos dois relógios de H43."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd
from barras.dados import DATABASE, load_bars
from .fontes import recorte, sha
from .horario_h43 import ATRASOS, FAMILIA
from .rever_h43 import ORIGEM

DADOS = ["original","sem_duplicidade","original_codigo","original_b3","restrito",
         "atualizado","atualizado_codigo","atualizado_b3","restrito_atualizado"]


def curva_minutos(d):
    d = d.copy()
    d["cadastro"] = d.cadastro.replace({"adicional":"atualizado_b3","principal":"original"})
    if d.duplicated(["cadastro","data","regra","atraso"]).any():
        raise ValueError("Minutos duplicados")
    n = d.cadastro.nunique()
    g = d.groupby(["cadastro","data"])
    assert g.size().eq(30).all() and g.P.nunique().eq(1).all()
    assert (d.ordem == d.P.ne(0)).all()
    bruto = ((d.preco_saida-d.preco_entrada)*d.P/5).where(d.ordem,0)
    np.testing.assert_allclose(bruto-d.P.abs()*6,d.P_6)
    comum = d.groupby("data").cadastro.transform("nunique").eq(n)
    tabelas = []
    for suporte,amostra in [("comum",d[comum]),("proprio",d)]:
        for fonte,serie in [("todos",amostra),*amostra.groupby("fonte_minuto")]:
            g = serie.groupby(["cadastro","regra","atraso"])
            t = g.agg(dias=("data","size"),op=("ordem","sum"),P=("P_6","sum"),B=("B_6","sum"),
                      excesso=("excesso","sum"),entrada=("entrada_P","sum"),saida=("saida_P","sum"))
            t["P_op"] = t.P/t.op
            t["sem10"] = g.P_6.apply(lambda x:x.sum()-x.nlargest(10).sum())
            assert t.groupby("cadastro").op.nunique().eq(1).all()
            tabelas.append(t.reset_index().assign(fonte=fonte,suporte=suporte))
    return pd.concat(tabelas,ignore_index=True)


def verificar_m5(d,win,dias,nome):
    assert d.index.equals(dias)
    ops = d.P.ne(0)
    for j in range(5,61,5):
        abre = win.open.reindex(dias+pd.Timedelta(minutes=660+j)).to_numpy()
        np.testing.assert_array_equal(d[f"abertura_{j}"].to_numpy(),abre)
    for k in ATRASOS:
        for regra, fim in [("duracao",30+k),("fixa",35)]:
            for lado in ["P","B"]:
                n = d[lado]
                bruto = ((d[f"abertura_{fim}"]-d[f"abertura_{k}"])/5*n).where(ops,0)
                np.testing.assert_allclose(d[f"{regra}_{lado}_{k}"],bruto-abs(n)*6)
    return dict(cadastro=nome,datas=len(d),ops=ops.sum(),janelas=12,
                execucoes=int(ops.sum())*12,divergencias=0)


def exposicao(novo, b3, saida):
    v = pd.read_parquet(novo/"documentos_por_dia.parquet")
    ids = v[v.defasado].documento_geral.nunique()
    linhas = []
    for nome in DADOS[5:]:
        a = pd.read_csv(novo/nome/"H43_componentes.csv",parse_dates=["data"])
        a = a[~a.ausente & (a.data.dt.year>=2020)]
        dias = pd.read_csv(novo/nome/"H43_5.csv",parse_dates=["data"])
        x = a.merge(v[["data","ticker","emissor","defasado","documento_geral"]],
            on=["data","ticker","emissor"],how="left",validate="1:1").merge(
            dias[["data","P"]],on="data",validate="m:1")
        assert x.defasado.notna().all()
        x = x.merge(b3[["data","ticker","status"]],on=["data","ticker"],how="left",validate="1:1")
        assert x.status.notna().all()
        n = x[x.defasado]
        duplas = x[x.ticker.isin(["NATU3","NTCO3"])].groupby("data").size().eq(2)
        linhas.append(dict(cadastro=nome,blocos=len(x), defasados=len(n), documentos=n.documento_geral.nunique(),
                    ordens_com_defasagem=n[n.P!=0].data.nunique(),duplos_natura=duplas.sum(),
                    codigo_ausente=(x.status=="sem_codigo_unico").sum(),
                    classe_divergente=(x.status=="classe_divergente").sum(),
                    documentos_pendentes_universo=ids))
        n.groupby(["documento_geral","emissor","ticker"]).data.agg(["min","max","size"]).to_csv(
            saida/("pendencias_"+nome+".csv"))
    return pd.DataFrame(linhas)


def conferir(args):
    p, novo, saida = args.pasta, args.novo, args.saida
    saida.mkdir(exist_ok=False,parents=True)
    dias = recorte()
    dias = dias[dias.year>=2020]
    w = load_bars(args.m5/"WIN@N_t5.parquet",dias[0].date(),dias[-1].date())
    cobertura = pd.read_csv(p/"cobertura.csv",parse_dates=["data"]).set_index("data")
    tabela = pd.read_csv(p/"intervalos.csv")
    checks, hashes = [], {}
    visual = {}
    for k in DADOS:
        d = pd.read_csv(p/(k+".csv"),parse_dates=["data"]).set_index("data")
        checks.append(verificar_m5(d,w,dias,k))
        hashes[k] = sha(p/(k+".csv"))
        if k in FAMILIA:
            g = d[cobertura.comuns]
            for r in tabela[tabela.cadastro==k].itertuples():
                col = ("duracao_"+r.metrica+"_"+r.contraste if r.contraste.isdigit()
                       else r.contraste+"_"+r.metrica)
                assert r.dias==len(g) and np.isclose(r.soma,g[col].sum())
        visual[k] = d
    pd.DataFrame(checks).to_csv(saida/"conferencia.csv",index=False)
    df = pd.read_csv(args.minutos/"diarios.csv")
    tab = curva_minutos(df)
    tab.to_csv(saida/"minutos.csv",index=False)
    t = pd.read_parquet(args.b3/"diario.parquet")
    exposicao(novo,t,saida).to_csv(saida/"cobertura_documentos.csv",index=False)
    linhas = []
    for k in DADOS[1:]:
        original = visual["original"]
        g = visual[k]
        ok = g.disponivel & original.disponivel
        ins = (g.P!=0)&(original.P==0)&ok
        outs = (g.P==0)&(original.P!=0)&ok
        inv = (g.P!=0)&(g.P==-original.P)&ok
        dif = g.duracao_P_5-original.duracao_P_5
        assert np.isclose(dif[ok].sum(),dif[ins|outs|inv].sum())
        linhas.append(dict(cadastro=k,comuns=ok.sum(),mudancas=(ins|outs|inv).sum(),entradas=ins.sum(),
                       saidas=outs.sum(),inversoes=inv.sum(),novas=dif[ins].sum(),retiradas=dif[outs].sum(),
                       lados=dif[inv].sum(),delta_P=dif[ok].sum(),
                       efeito_cobertura=dif[~ok].sum()))
    pd.DataFrame(linhas).to_csv(saida/"comparacao_original.csv",index=False)
    m = dict(sha_diarios=hashes, entradas={str(f):sha(f) for f in [Path(__file__),p/"manifesto.json",
         novo/"manifesto.json",args.minutos/"diarios.csv", args.b3/"diario.parquet"]})
    (saida/"manifesto.json").write_text(json.dumps(m,indent=2),encoding="utf8")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--m5",type=Path,default=DATABASE)
    for nome in ["pasta","novo","minutos","b3","saida"]:
        p.add_argument("--"+nome,type=Path,required=True)
    conferir(p.parse_args())
