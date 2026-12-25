"""Decomposição pareada de entradas e saídas, sem nova escolha de horário."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd

from barras.dados import DATABASE
from .fontes import recorte, manifesto, futuro, sha
from .experimento import dd
from .rever_h43 import ORIGEM, RESTRITO

ATRASOS = (5,10,15,20,25,30)
FAMILIA = ["original","restrito","original_b3","atualizado","atualizado_b3"]


def leituras(pasta, restrito=False):
    pref = "restrito" if restrito else "H43"
    return [pasta / f"{pref}_{a}.csv" for a in (5,10)]


def diario(caminhos, dias, aberturas, info):
    armazenados = []
    for arq in caminhos:
        info["fontes"][str(arq.resolve())] = sha(arq)
        d = pd.read_csv(arq,parse_dates=["data"]).set_index("data",verify_integrity=True)
        if not d.index.equals(dias) or d.indeterminada.any():
            raise ValueError("Dados incomparáveis ou execução indeterminada")
        armazenados.append(d)
    a,b = armazenados
    pd.testing.assert_frame_equal(a[["P","B","disponivel"]],b[["P","B","disponivel"]])
    if not a.P.abs().equals(a.B.abs()) or not a.P.isin([-1,0,1]).all():
        raise ValueError("Lado sem controle")
    if ((a.P!=0) & ~a.disponivel).any():
        raise ValueError("Ordem sem sinal")
    d = a[["P","B","disponivel","motivo","z","x","A","n"]].copy()
    d["tipo"] = np.select([~a.disponivel,a.P==0,a.P==a.B],
                          ["indisponivel","caixa","concordancia"],default="inversao")
    for t in range(5,61,5):
        d[f"abertura_{t}"] = aberturas[t]
    if not np.isfinite(aberturas.loc[a.disponivel]).all().all():
        raise ValueError("Abertura ausente no suporte, auditar antes da comparação")
    for t in ATRASOS:
        for fim,tag in [(35,"fixa"),(30+t,"duracao")]:
            for l in ["P","B"]:
                d[f"{tag}_{l}_{t}"] = ((aberturas[fim]-aberturas[t])*.2*d[l]-6*d[l].abs()).where(a.P!=0,0)
            d[f"{tag}_excesso_{t}"] = d[f"{tag}_P_{t}"]-d[f"{tag}_B_{t}"]
    for t,ref in [(5,a),(10,b)]:
        for l in ["P","B"]:
            np.testing.assert_array_equal(d[f"duracao_{l}_{t}"],ref[f"{l}_6"])
    for l in ["P","B","excesso"]:
        d[f"entrada_{l}"] = d[f"fixa_{l}_10"] - d[f"fixa_{l}_5"]
        d[f"saida_{l}"] = d[f"duracao_{l}_10"] - d[f"fixa_{l}_10"]
        d[f"atraso_{l}"] = d[f"duracao_{l}_10"] - d[f"duracao_{l}_5"]
        np.testing.assert_allclose(d[f"entrada_{l}"] + d[f"saida_{l}"], d[f"atraso_{l}"])
    return d


def estat(d, nome, suporte):
    linhas = []
    for tag in ["duracao","fixa"]:
        for t in ATRASOS:
            p,b,e = (d[f"{tag}_{l}_{t}"] for l in ("P","B","excesso"))
            n = int(d.P.ne(0).sum())
            linhas.append(dict(cadastro=nome,suporte=suporte,regra=tag,atraso=t,
                         entrada=f"11:{t:02}",saida=("12:00" if t==30 else f"11:{t+30:02}") if tag=="duracao" else "11:35",
                         dias=len(d),operacoes=n,inversoes=d.tipo.eq("inversao").sum(),
                         P=p.sum(),B=b.sum(),excesso=e.sum(),DD=dd(p),sem10=p.sum()-p.nlargest(10).sum(),
                         ganho_op=p.sum()/n if n else np.nan, equilibrio=p.sum()/n+6 if n else np.nan,
                         P_base=p.sum()+4*n, P_severo=p.sum()-2*n))
    return linhas


def decompor(d, nome, suporte):
    out = []
    g = d[d.P!=0]
    for recorte, grupos in [("total",[("total",g)]), ("ano",g.groupby(g.index.year)),
                             ("lado",g.groupby("P")),("tipo",g.groupby("tipo"))]:
        for chave,h in grupos:
            linha = dict(cadastro=nome,suporte=suporte,recorte=recorte,grupo=chave,op=len(h))
            for l in ["P","B","excesso"]:
                for k in ("duracao_"+l+"_5","duracao_"+l+"_10","fixa_"+l+"_10","entrada_"+l,"saida_"+l,"atraso_"+l):
                    linha[k] = h[k].sum()
            v = h.atraso_P
            linha.update(sem_10_piores_deltas=v.sum()-v.nsmallest(10).sum(),
                         sem_10_melhores_deltas=v.sum()-v.nlargest(10).sum(),
                         melhora=(v>0).sum(),piora=(v<0).sum(),igual=(v==0).sum(),mediana=v.median())
            out.append(linha)
    return out


def medias_boot(x, mascara, anos, bloco, replicas=5000):
    """Calendário inteiro no sorteio. Divisão pelo suporte comum sorteado."""
    rng = np.random.default_rng(20261225)
    valores = np.column_stack([np.where(mascara[:,None],x,0),mascara])
    tot = np.zeros((replicas,valores.shape[1]))
    for ano in np.unique(anos):
        a = valores[anos==ano]
        n = len(a)
        tam = np.minimum(bloco, n-np.arange(0,n,bloco))
        ini = rng.integers(n,size=(replicas,len(tam)))
        acumulado = np.vstack([np.zeros(a.shape[1]),a[np.arange(n+bloco)%n].cumsum(axis=0)])
        for j in range(0,replicas,200):
            k = ini[j:j+200]
            tot[j:j+200] += (acumulado[k+tam]-acumulado[k]).sum(axis=1)
    if (tot[:,-1]<=0).any():
        raise ValueError("Réplica sem suporte")
    return tot[:,:-1]/tot[:,[-1]]


def intervalos(livros, comuns):
    labels, x = [], []
    for k in FAMILIA:
        d = livros[k]
        for l in ("P","excesso"):
            for t in ATRASOS:
                labels.append((k,l,str(t)))
                x.append(d[f"duracao_{l}_{t}"].values)
            for componente in ("entrada","saida","atraso"):
                labels.append((k,l,componente))
                x.append(d[f"{componente}_{l}"].values)
    x = np.column_stack(x)
    a = comuns.to_numpy()
    media = x[a].mean(axis=0)
    r = []
    for bloco in [10,5,20]:
        boots = medias_boot(x,a,comuns.index.year.to_numpy(),bloco)
        se = boots.std(axis=0,ddof=1)
        ok = np.ptp(boots,axis=0)>0
        maximo = np.max(abs((boots[:,ok]-media[ok])/se[ok]),axis=1)
        crit = np.quantile(maximo,.95)
        for i,(cad,l,t) in enumerate(labels):
            margem = crit*se[i] if ok[i] else np.nan
            r.append(dict(cadastro=cad,metrica=l,contraste=t,dias=a.sum(),bloco=bloco,
                   replicas=5000,semente=20261225,familia=ok.sum(),critico=crit,soma=media[i]*a.sum(),
                   media=media[i],erro=se[i],LI=media[i]-margem,LS=media[i]+margem))
    return pd.DataFrame(r)


def pares(x,y,nome,aberturas):
    ok = x.disponivel & y.disponivel
    detalhes = pd.DataFrame(dict(original=x.P,alternativa=y.P,comum=ok),index=x.index)
    detalhes["classe"] = np.select([~ok,(x.P==0)&(y.P==0),x.P==y.P,x.P==0,y.P==0],
        ["sem_comparacao","caixa","mantida","entra","sai"],default="inverte")
    for t in (5,10):
        for l in ("P","excesso"):
            k = f"duracao_{l}_{t}"
            detalhes[f"orig_{l}_{t}"] = x[k]
            detalhes[f"alt_{l}_{t}"] = y[k]
            detalhes[f"delta_{l}_{t}"] = y[k]-x[k]
    detalhes.to_csv(aberturas/f"mudancas_{nome}.csv")
    cols = detalhes.columns[4:]
    saida = detalhes.groupby("classe")[cols].sum()
    saida["dias"] = detalhes.groupby("classe").size()
    return saida.assign(cadastro=nome).reset_index()


def rodar(args):
    pasta = args.saida
    pasta.mkdir(exist_ok=False,parents=True)
    dias = recorte()
    info = manifesto(args,dias)
    w, info["WIN"] = futuro(args.m5,"WIN",dias)
    dias = dias[dias.year>=2020]
    aberturas = pd.DataFrame({t:w.open.reindex(dias+pd.Timedelta(minutes=660+t)).to_numpy()
                               for t in range(5,61,5)},index=dias)
    caminhos = dict(original=leituras(ORIGEM),restrito=leituras(RESTRITO,True))
    for nome in ("sem_duplicidade","original_codigo","original_b3"):
        caminhos[nome] = leituras(args.original/nome)
    if args.novo:
        for nome in ("atualizado","restrito_atualizado","atualizado_codigo","atualizado_b3"):
            caminhos[nome] = leituras(args.novo/nome)
    livros = {k:diario(v,dias,aberturas,info) for k,v in caminhos.items()}
    disponiveis = pd.DataFrame({k:d.disponivel for k,d in livros.items()})
    comuns = disponiveis[[k for k in FAMILIA if k in livros]].all(axis=1)
    disponiveis.assign(comuns=comuns).to_csv(pasta/"cobertura.csv")
    res, dec, mudancas, anual = [],[],[],[]
    for nome,d in livros.items():
        d.to_csv(pasta/(nome+".csv"))
        mudancas.append(pares(livros["original"],d,nome,pasta))
        for suporte,ok in [("proprio",d.disponivel),("comum",comuns & d.disponivel),
                           ("par_original",livros["original"].disponivel & d.disponivel)]:
            res.extend(estat(d.loc[ok],nome,suporte))
            dec.extend(decompor(d.loc[ok],nome,suporte))
            for ano,g in d.loc[ok].groupby(d.loc[ok].index.year):
                anual.extend(dict(ano=ano,**r) for r in estat(g,nome,suporte))
    pd.DataFrame(anual).to_csv(pasta/"anual.csv",index=False)
    pd.concat(mudancas,ignore_index=True).to_csv(pasta/"mudancas.csv",index=False)
    pd.DataFrame(res).to_csv(pasta/"grade.csv",index=False)
    pd.DataFrame(dec).to_csv(pasta/"decomposicao.csv",index=False)
    if args.novo:
        intervalos(livros,comuns).to_csv(pasta/"intervalos.csv",index=False)
    info.update(dias_comuns=int(comuns.sum()),familia=[k for k in FAMILIA if k in livros])
    (pasta/"manifesto.json").write_text(json.dumps(info,indent=2,ensure_ascii=False,default=str),encoding="utf8")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--m5",type=Path,default=DATABASE)
    p.add_argument("--original",type=Path,default=Path("resultados/h43_revisionar_original_001"))
    p.add_argument("--novo",type=Path)
    p.add_argument("--saida",type=Path,required=True)
    rodar(p.parse_args())
