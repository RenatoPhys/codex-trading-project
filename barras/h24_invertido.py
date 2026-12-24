"""H39 · Filtro de concentração estritamente acima de 30% no impulso da H24."""
import argparse
import json
import platform
from pathlib import Path

import numpy as np
import pandas as pd

from .auditoria import diagnostico, digest, read_json
from .concentracao import (CUSTOS, M5, concentracao, dd, detalhes, executar, marcas,
                           montar_eventos)
from .dados import DATABASE, load_bars
from .estudo_concentracao import Relogio, descrever, hash_arq
from .lotes import Lotes
from .tempos import agregar
from .volume import INICIO, FIM

H24 = Path("resultados/fabrica/h24_wdo_m120")
H38 = Path("resultados/concentracao/wdo_001")
PLANO = Path("historico/2026-12-24/h39_plano.md")
MODOS = ("sem_K", "K60", "K120")


def concentrado(k):
    return (k.gt(.30) & np.isfinite(k)).fillna(False).to_numpy(dtype=bool)


def fontes():
    p = Lotes(load_bars(DATABASE/"WDO@N_t5.parquet", INICIO, FIM), "WDO").bars
    if digest(p) != read_json(H24/"origem.json")["dados_sha256"]:
        raise ValueError("OHLC divergente da H24.")
    plano = read_json(H24/"plano.json")
    if plano["ativo"] != "WDO" or plano["minutos"] != 120 or plano["limites"] != [1]:
        raise ValueError("Plano diferente da H24.")
    anual = pd.read_csv(H24/"anual.csv").query("estrategia=='impulso' and extra==0")
    fixos = anual.set_index("ano").parametros.to_dict()
    motor = Lotes(p,"WDO")
    ev, cortes = montar_eventos(motor,plano,"impulso",fixos,agregar(p,120),None,None)
    return p, ev, cortes, fixos


def apurar():
    p, eventos, cortes, fixos = fontes()
    k = {nome:concentracao(p, n) for nome,n in [("K60",12),("K120",24)]}
    pos = np.flatnonzero(eventos)
    sinais = pd.DataFrame(dict(sinal=p.index.take(pos),disponivel=p.index.take(pos)+M5,
                               lado=eventos[pos],**{m:v.to_numpy()[pos] for m,v in k.items()}))
    arq = pd.read_csv(H38/"h24_sinais_maxima.csv",parse_dates=["sinal","disponivel"])
    pd.testing.assert_frame_equal(sinais,arq.rename(columns={"K":"K60"})[sinais.columns],
                                  check_dtype=False,rtol=1e-12,atol=1e-14)
    if not sinais.disponivel.equals(pd.Series(p.index.take(pos+1))):
        raise ValueError("Alinhamento com a próxima abertura M5 divergente.")
    inicio = p.index.searchsorted(pd.Timestamp(2022,1,1))
    tempo = Relogio(p.index[inicio:])
    resultados, fluxos, escolhas, livros = {}, {}, [], []
    for nome in MODOS:
        mascara = None if nome=="sem_K" else concentrado(k[nome])
        livro = executar(Lotes(p,"WDO"),eventos,cortes,1,mascara)
        for traj in ("maxima","minima"):
            outro = executar(Lotes(p,"WDO",trajectory=traj),eventos,cortes,1,mascara)
            np.testing.assert_array_equal(outro,livro)
        dados = detalhes(p,livro,k["K60"]).rename(columns={"K":"K60"})
        dados["K120"] = k["K120"].to_numpy()[livro[:,0]-1]
        dados["modo"] = nome
        if nome=="sem_K":
            base = livro
            original = pd.read_csv(H24/"operacoes.csv",parse_dates=["entrada","saida"])
            original = original[original.estrategia=="impulso"].sort_values("entrada").reset_index(drop=True)
            col = ["entrada","saida","lado","preco_entrada","preco_saida","motivo","ambigua","bruto"]
            pd.testing.assert_frame_equal(dados[col],original[col],check_dtype=False,check_exact=True)
        else:
            if not dados[nome].gt(.30).all():
                raise ValueError("Entrada sem K estritamente acima de 30%.")
            congelado = base[mascara[base[:,0]-1]]
            novas = ~np.isin(livro[:,0],base[:,0])
            escolhas.append(dict(modo=nome,sinais=len(pos),sem_K_valido=int(sinais[nome].isna().sum()),
                iguais_030=int(sinais[nome].eq(.30).sum()),sinais_passam=int(mascara[pos].sum()),
                originais_vetadas=len(base)-len(congelado),novas=int(novas.sum()),
                mudancas_por_vaga=len(congelado)-int((~novas).sum()),
                bruto_descarte=int(congelado[:,6].sum()),operacoes_descarte=len(congelado)))
        aceitas = np.isin(pos+1,livro[:,0])
        sinais[nome+"_execucao"] = np.select(
            [aceitas, np.ones(len(pos),bool) if mascara is None else mascara[pos]],
            ["executada","ocupada"],default="vetada")
        livros.append(dados)
        fluxos[nome] = marcas(p,livro,inicio)
        for (ano,custo), r in descrever(tempo,fluxos[nome]).items():
            ref = resultados.get(("sem_K",ano,custo),r)
            r.update(modo=nome,ano=ano,custo=custo,delta=r["liquido"]-ref["liquido"],
                     economia=(ref["operacoes"]-r["operacoes"])*custo,
                     delta_bruto=r["bruto"]-ref["bruto"],delta_dd=r["dd"]-ref["dd"],
                     lucro_dd=r["liquido"]/r["dd"] if r["dd"] else np.nan)
            if r["delta"] != r["economia"]+r["delta_bruto"]:
                raise ValueError("Atribuição inconsistente.")
            resultados[nome,ano,custo] = r
    resumo = pd.DataFrame(resultados.values())
    diarios = []
    for custo in CUSTOS:
        d = pd.DataFrame({m:tempo.diario(g-custo*n) for m,(g,n) in fluxos.items()}, index=tempo.dias)
        for m in MODOS:
            if d[m].sum()!=resultados[m,"Total",custo]["liquido"]:
                raise ValueError("Curvas e livros divergentes.")
        diarios.append(d.assign(custo=custo))
    diario = pd.concat(diarios)
    x = diario.loc[diario.custo==21,list(MODOS)].copy()
    for m in MODOS[1:]:
        x[m+"_delta"] = x[m]-x.sem_K
    diag = diagnostico(x.drop(columns="sem_K"))
    ops = pd.concat(livros,ignore_index=True)
    # Diagnóstico separado, preservando todas as datas na avaliação principal.
    lacunas = pd.DatetimeIndex(ops.loc[ops.lacuna,"entrada"]).normalize().unique()
    sem_falha = ~p.index[inicio:].normalize().isin(lacunas)
    risco = []
    for nome,(g,n) in fluxos.items():
        dia = x[nome]
        z = (g-21*n)[sem_falha]
        risco.append(dict(modo=nome,sem_melhor_ano=int(dia.sum()-dia.groupby(dia.index.year).sum().max()),
            sem_10_melhores=int(dia.sum()-dia.nlargest(10).sum()),
            sem_lacuna=int(z.sum()),dd_sem_lacuna=dd(z),dias_excluidos=len(lacunas),
            anos_positivos=int((dia.groupby(dia.index.year).sum()>0).sum()),
            dias_operados=ops.loc[ops.modo==nome,"entrada"].dt.normalize().nunique()))
    arquivos = [H24/n for n in ("origem.json","anual.csv","plano.json","operacoes.csv")]
    arquivos += [H38/"h24_sinais_maxima.csv",PLANO,*sorted(Path("barras").glob("*.py"))]
    meta = dict(ambiente=[platform.python_version(),pd.__version__,np.__version__],
            premissas="Impulso H24, 1 contrato, K > 0,30, testes separados, grade M5 de 12 ou 24 barras.",
            escolhas={a:json.loads(s) for a,s in fixos.items()},pregoes=len(x),precos=digest(p),
            referencia="H24 original, trajetórias máxima e mínima conferidas nos três livros.",
            lacunas=lacunas.strftime("%Y-%m-%d").tolist(), custos=CUSTOS,
            semente=20261223, replicas=5000, blocos=[10,5,20],
            sha256={str(f):hash_arq(f) for f in arquivos})
    return dict(resumo=resumo,operacoes=ops,sinais=sinais,diario=diario.reset_index(),
                diagnostico=diag.rename_axis("serie").reset_index(),
                risco=pd.DataFrame(risco),admissao=pd.DataFrame(escolhas)), meta


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    opt=cli.add_mutually_exclusive_group(required=True)
    opt.add_argument("--salvar",type=Path)
    opt.add_argument("--replay",type=Path)
    args=cli.parse_args()
    out=args.salvar or args.replay
    if args.salvar and out.exists():
        cli.error("Escolha uma pasta nova.")
    tabelas,meta=apurar()
    if args.salvar:
        out.mkdir(parents=True,exist_ok=False)
        for n,t in tabelas.items():
            t.to_csv(out/(n+".csv"),index=False,mode="x")
        (out/"origem.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding="utf8")
        h = {p.name:hash_arq(p) for p in out.iterdir()}
        (out/"sha256.json").write_text(json.dumps(h,indent=2),encoding="utf8")
    else:
        for nome,h in read_json(out/"sha256.json").items():
            if hash_arq(out/nome)!=h:
                raise ValueError(f"Arquivo alterado em {nome}.")
        if read_json(out/"origem.json") != json.loads(json.dumps(meta)):
            raise ValueError("Fontes ou ambiente diferentes.")
        for n,t in tabelas.items():
            datas=t.select_dtypes(include=["datetime"]).columns.tolist()
            antigo=pd.read_csv(out/(n+".csv"),float_precision="round_trip",parse_dates=datas or None)
            pd.testing.assert_frame_equal(antigo,t,check_dtype=False,check_exact=True)
    print(tabelas["resumo"].query("ano=='Total' and custo==21").to_string(index=False))
    print(tabelas["admissao"].to_string(index=False))
    print(tabelas["risco"].to_string(index=False))


if __name__=="__main__":
    main()
