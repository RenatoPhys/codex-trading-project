"""H38. Recalcular os livros do WDO com e sem veto de concentração."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import platform

import numpy as np
import pandas as pd

from .auditoria import diagnostico, digest
from .concentracao import (ANOS, CUSTOS, FOCO, H28, concentracao, dd, detalhes,
                           marcas, permitir, politicas)
from .concentracao_fixos import livros_fixos, RESERVAS, VOLUME
from .dados import DATABASE, load_bars
from .lotes import Lotes
from .volume import INICIO, FIM, calendario

H34 = Path("resultados/volume/h24_001/operacoes.csv")
PROTOCOLO = Path("historico/2026-12-24/concentracao_plano.md")


class Relogio:
    """Relaciona marcas com pregões, sem comprimir os dias em caixa."""
    def __init__(self, idx):
        datas = idx.normalize()
        self.fins = np.flatnonzero(~datas.duplicated(keep="last"))
        self.dias = datas.take(self.fins).rename("data")
        self.cortes = {"Total": (slice(None), slice(None))}
        for y in ANOS:
            lim = [pd.Timestamp(y,1,1),pd.Timestamp(y+1,1,1)]
            self.cortes[str(y)] = (slice(*datas.searchsorted(lim)),slice(*self.dias.searchsorted(lim)))

    def diario(self, fluxo):
        return np.diff(fluxo.cumsum()[self.fins],prepend=0)


def descrever(tempo, fluxos):
    bruto, entradas = fluxos
    linhas = {}
    for custo in CUSTOS:
        f = bruto - custo*entradas
        d = tempo.diario(f)
        for ano, (s,t) in tempo.cortes.items():
            saldo = int(d[t].sum())
            if saldo != f[s].sum():
                raise ValueError("Fluxo M5 divergente do diário.")
            n = int(entradas[s].sum())
            g = int(bruto[s].sum())
            linhas[ano,custo] = dict(operacoes=n,bruto=g,liquido=saldo,dd=dd(f[s]),
                                      equilibrio=g/n if n else np.nan, pior=int(d[t].min()))
    return linhas


def comparar(tempo, original, filtrado, linhas, nome, caminho, modo, b=None):
    ref = descrever(tempo, original) if b is None else b
    p = descrever(tempo, filtrado)
    for (ano,custo), a in ref.items():
        f = p[ano,custo]
        delta = f["liquido"]-a["liquido"]
        poupados = custo*(a["operacoes"]-f["operacoes"])
        if delta != f["bruto"]-a["bruto"]+poupados:
            raise ValueError("Erro de atribuição.")
        linha = dict(politica=nome, cenario=caminho, filtro=modo, ano=ano, custo=custo,
                     pregoes=len(tempo.dias[tempo.cortes[ano][1]]),
                     **{k+"_sem": v for k,v in a.items()}, **{k+"_com": v for k,v in f.items()},
                     delta=delta, delta_dd=f["dd"]-a["dd"], ganho_bruto=f["bruto"]-a["bruto"],
                     custos_poupados=poupados)
        linhas.append(linha)
    antes, depois = (tempo.diario(g-21*n) for g,n in (original,filtrado))
    return pd.DataFrame({"B":antes,"P":depois,"delta":depois-antes}, index=tempo.dias)


def validar_ref(ident, base, orig, tempo, arq, diario):
    for key, m in base.items():
        x = arq.loc[(ident,*key)]
        if (m["operacoes"],m["bruto"],m["liquido"],m["dd"]) != (x.operacoes,x.bruto,x.liquido,x.dd_m5):
            raise ValueError(f"H28 divergente em {ident}, {key}.")
    if not diario.index.equals(tempo.dias):
        raise ValueError("Datas da H28 divergentes.")
    np.testing.assert_array_equal(tempo.diario(orig[0]-21*orig[1]),diario[ident].values)


def eventos_auditados(p, ev, orig, depois, k):
    idx = p.index
    pos = np.flatnonzero(ev)
    t = pd.DataFrame(dict(sinal=idx.take(pos),lado=ev[pos],K=k.to_numpy()[pos],
                          sem=np.isin(pos+1,orig[:,0]), com=np.isin(pos+1,depois[:,0])))
    t["disponivel"] = t.sinal + pd.Timedelta(minutes=5)
    t["veto"] = t.K.gt(.30)
    t["estado"] = np.select([t["sem"] & t["com"], t["sem"], t["com"]],
                             ["mantida","removida","nova"], default="fora_dos_dois")
    if t["sem"].sum()!=len(orig) or t["com"].sum()!=len(depois) or (t.veto & t["com"]).any():
        raise ValueError("Decisão e admissão divergentes.")
    return t


def estudo_fabrica(precos, k, nativo, linhas, destino):
    p = precos["WDO"]
    inicio = p.index.searchsorted(pd.Timestamp(2022,1,1))
    tempo = Relogio(p.index[inicio:])
    ef = pd.read_csv(H28/"efeitos.csv", dtype={"ano":str})
    ef = ef.loc[ef.politica.str.match(r"h(1[6-9]|2[0-6])_") & (ef.selecao == "refeita")]
    masks = permitir(k).to_numpy(), permitir(k,True).to_numpy(), permitir(nativo).to_numpy()
    colecao, ofertas, out, detalhes_h24 = {}, [], [], []
    for traj in ("maxima", "minima"):
        arq = ef.loc[ef.versao==traj].set_index(["politica","ano","custo_total"],verify_integrity=True)
        diario = pd.read_csv(H28/f"diario_{traj}_refeita.csv", index_col=0, parse_dates=[0])
        for numero, (nome, cfg, ev, book, pares) in enumerate(politicas(precos, traj, ef, *masks),1):
            if numero % 40 == 0:
                print(traj,numero,flush=True)
            orig = marcas(p,book,inicio)
            b = descrever(tempo, orig)
            validar_ref(nome,b,orig,tempo,arq,diario)
            eventos = eventos_auditados(p,ev,book,pares["K60"],k)
            eventos["politica"] = nome
            eventos["cenario"] = traj
            if not eventos.empty:
                ofertas.append(eventos)
            if nome == FOCO:
                eventos["K120"] = nativo.reindex(eventos.sinal).to_numpy()
                eventos["aceita_K120"] = eventos.disponivel.isin(p.index.take(pares["K120"][:,0]))
                eventos.to_csv(destino/f"h24_sinais_{traj}.csv",index=False)
                detalhes_h24.append(detalhes(p,book,k).assign(cenario=traj,filtro="sem"))
            for modo, alt in pares.items():
                if modo == "K60_estrito" and alt is pares["K60"]:
                    fluxos = anterior
                else:
                    fluxos = marcas(p,alt,inicio)
                if modo == "K60":
                    anterior = fluxos
                x = comparar(tempo,orig,fluxos,linhas,nome,traj,modo,b)
                if traj == "maxima" and modo == "K60":
                    colecao[nome]=x
                if nome == FOCO:
                    out.append(x.assign(cenario=traj,filtro=modo))
                    if modo in ("K60","K120"):
                        detalhes_h24.append(detalhes(p,alt,k).assign(cenario=traj,filtro=modo))
        if numero != 203 or set(arq.index.get_level_values(0)) != set(colecao):
            raise ValueError("Conjunto de políticas incompleto.")
    t = pd.concat(ofertas,ignore_index=True)
    t.to_csv(destino/"sinais.csv",index=False)
    pd.concat(out).to_csv(destino/"h24_diario.csv")
    ef.loc[(ef.custo_total==21)&(ef.ano!="Total"),
           ["versao","politica","ano","parametros"]].to_csv(destino/"escolhas.csv",index=False)
    df = pd.concat(detalhes_h24,ignore_index=True)
    df["K120"] = nativo.reindex(df.sinal).to_numpy()
    df.to_csv(destino/"h24_operacoes.csv",index=False)
    h24_volume(df, destino)
    return colecao, t


def h24_volume(df,destino):
    # H34 foi uma atribuição com entradas congeladas. Não criar substitutas aqui.
    original = df.loc[(df.cenario=="maxima") & (df.filtro=="sem")].reset_index(drop=True)
    a = pd.read_csv(H34, parse_dates=["entrada","saida","sinal"]).sort_values("entrada").reset_index(drop=True)
    campos = ["entrada","saida","sinal","lado","preco_entrada","preco_saida","bruto","motivo"]
    pd.testing.assert_frame_equal(original[campos],a[campos],check_dtype=False,check_exact=True)
    if not a.comparavel.all() or len(a)!=239:
        raise ValueError("Atribuição H34 não reconciliada.")
    original["volume_ok"] = a.decisao.eq("conservar")
    original["K60_ok"] = original.K.le(.30)
    original["K120_ok"] = original.K120.le(.30)
    original["razao_volume"] = a.razao
    original.to_csv(destino/"h24_cruzamento.csv",index=False)
    original.groupby(["volume_ok","K60_ok","K120_ok"]).agg(operacoes=("lado","size"),
        bruto=("bruto","sum"),liquido=("liquido_21","sum")).to_csv(destino/"h24_grupos.csv")

def fluxo_fixo(p, dias, trades):
    # Uma coluna para custo na entrada, uma por fechamento e uma para abertura de saída.
    n = int((trades.saida - trades.entrada).iloc[0]/pd.Timedelta(minutes=5))
    grades = pd.DatetimeIndex(trades.entrada).repeat(n)+pd.to_timedelta(
        np.tile(np.arange(n),len(trades))*5,unit="min")
    finais = p.close.reindex(grades).to_numpy().reshape(len(trades),n)
    caminho = np.column_stack([trades.preco_entrada, finais, trades.preco_saida])
    g = np.diff(caminho)*10*trades.lado.to_numpy()[:,None]
    np.testing.assert_array_equal(g.sum(axis=1),trades.bruto)
    idx = dias.get_indexer(trades.entrada.dt.normalize())
    if (idx<0).any() or not pd.Index(idx).is_unique:
        raise ValueError("Datas inconsistentes.")
    bruto = np.zeros((len(dias),n+2),dtype=int)
    entradas = np.zeros_like(bruto)
    bruto[idx,1:] = g.astype(int)
    entradas[idx,0] = 1
    return bruto, entradas, idx


def estudo_fixos(p, k, linhas, destino):
    ofertas, familia = [], {}
    for nome,dias,trades in livros_fixos(p):
        bruto,ent,idx = fluxo_fixo(p,dias,trades)
        tempo = Relogio(dias.repeat(bruto.shape[1]))
        t = trades.assign(K=k.reindex(trades.sinal).to_numpy(),politica=nome)
        t["conservada"] = permitir(t.K)
        t["liquido_21"] = t.bruto-21
        ofertas.append(t)
        orig = bruto.ravel(),ent.ravel()
        for estrito in [False,True]:
            mascara = np.zeros(len(dias),bool)
            mascara[idx] = permitir(t.K,estrito).to_numpy()
            alt = tuple((a*mascara[:,None]).ravel() for a in (bruto,ent))
            modo = "K60_estrito" if estrito else "K60"
            x = comparar(tempo,orig,alt,linhas,nome,"fixo",modo)
            if not estrito:
                familia[nome] = x
    trades = pd.concat(ofertas,ignore_index=True)
    trades.to_csv(destino/"fixos_operacoes.csv",index=False)
    return familia, trades


def evidencias(colecao, destino, nome):
    d = pd.concat(colecao,axis=1)
    # Dias disponíveis para cada livro e interseção usada na inferência.
    d.columns = [f"{k}|{l}" for k,l in d.columns]
    d.to_csv(destino/f"{nome}_diario.csv")
    x = d.dropna().filter(regex=r"\|(P|delta)$")
    r = diagnostico(x)
    r.index.name = "serie"
    r.insert(0,"pregoes",len(x))
    r.to_csv(destino/f"{nome}_incerteza.csv")
    resumo = pd.DataFrame(index=list(colecao))
    for y in ["P","delta"]:
        m = r.loc[r.index.str.endswith("|"+y)].copy()
        m.index = m.index.str.split("|",regex=False).str[0]
        for chave in ("liquido","media_dia","li95_dia_b10","sem_melhor_ano","sem_10_melhores"):
            resumo[chave+"_"+y] = m[chave]
    resumo["pregoes_comuns"] = len(x)
    return resumo


def consolidar(linhas, familia, fixos, eventos, ordens, destino):
    geral = pd.DataFrame(linhas)
    geral.loc[geral.politica==FOCO].to_csv(destino/"h24.csv", index=False)
    geral.loc[geral.ano!="Total"].to_csv(destino/"anual.csv",index=False)
    total = geral.loc[geral.ano=="Total"].drop(columns="ano")
    total.to_csv(destino/"cenarios.csv",index=False)
    ajuste = pd.concat([evidencias(familia,destino,"fabrica"),evidencias(fixos,destino,"fixos")])
    diagnostico(familia[FOCO][["P","delta"]]).to_csv(destino/"h24_incerteza.csv",index_label="serie")
    a = eventos[eventos.cenario=="maxima"]
    b = ordens.rename(columns={"conservada":"com"}).assign(sem=True)
    mudancas = pd.concat([a[["politica","K","sem","com"]],b[["politica","K","sem","com"]]])
    mudancas["removida"] = mudancas["sem"] & ~mudancas["com"]
    mudancas["nova"] = ~mudancas["sem"] & mudancas["com"]
    mudancas["sem_k"] = mudancas.K.isna() & mudancas["sem"]
    mudancas["mantida"] = mudancas["sem"] & mudancas["com"]
    mudancas["eliminou_sinal"] = mudancas.K.gt(.30)
    cont = mudancas.groupby("politica").agg(ofertas=("sem","size"),mantidas=("mantida","sum"),
             admitidas=("nova","sum"),removidas=("removida","sum"),
             sem_janela=("sem_k","sum"),vetos=("eliminou_sinal","sum"))
    principal = total.loc[(total.filtro=="K60") & (total.custo==21)&(total.cenario!="minima")].set_index("politica")
    if len(principal)!=209 or not principal.index.is_unique:
        raise ValueError("Universo inesperado.")
    principal = principal.join(cont.reindex(principal.index,fill_value=0)).join(ajuste)
    if ((principal.mantidas+principal.admitidas!=principal.operacoes_com) |
            (principal.mantidas+principal.removidas!=principal.operacoes_sem)).any():
        raise ValueError("Contagem de operações divergente.")
    for custo in (11,16,26):
        sub = total.loc[(total.filtro=="K60") & (total.custo==custo)&(total.cenario!="minima")].set_index("politica")
        for k in ["liquido_sem","liquido_com","delta"]:
            principal[f"{k}_{custo}"] = sub[k]
    principal["situacao"] = np.select([
        principal.operacoes_sem.eq(0), (principal.removidas+principal.admitidas).eq(0),
        principal.operacoes_com.eq(0), principal.liquido_P.le(0), principal.liquido_delta.le(0),
        ~(principal.li95_dia_b10_delta.gt(0) & principal.li95_dia_b10_P.gt(0))],
        ["sem operações","sem mudança","zerou operações","líquido não positivo",
         "sem ganho incremental","inconclusivo"],default="revisar risco")
    principal.to_csv(destino/"comparacao.csv",index_label="politica")
    print("H24",principal.loc[FOCO,["liquido_sem","liquido_com","delta","dd_sem","dd_com"]].to_dict())
    print("Totais",principal.situacao.value_counts().to_dict())


def hash_arq(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def executar(destino):
    if destino.exists():
        raise FileExistsError("Escolha nova pasta para preservar a rodada anterior.")
    precos = {a:Lotes(load_bars(DATABASE/f"{a}@N_t5.parquet",INICIO,FIM),a).bars for a in ("WDO","WIN")}
    p = precos["WDO"]
    k,nativo = concentracao(p),concentracao(p,24)
    r1 = pd.read_csv(RESERVAS/"decisoes.csv",parse_dates=["barra_sinal"])
    r1 = r1[(r1.regra=="R1") & (r1.status=="valido")]
    np.testing.assert_allclose(k.reindex(r1.barra_sinal).values,r1.K.values,rtol=1e-12,equal_nan=True)
    destino.mkdir(parents=True,exist_ok=False)
    linhas = []
    fam, eventos = estudo_fabrica(precos,k,nativo,linhas,destino)
    fixos,ordens = estudo_fixos(p,k,linhas,destino)
    consolidar(linhas,fam,fixos,eventos,ordens,destino)
    arqs = [PROTOCOLO, H34,H28/"efeitos.csv", H28/"diario_maxima_refeita.csv",
            H28/"diario_minima_refeita.csv",RESERVAS/"decisoes.csv"]
    for pasta in (VOLUME,RESERVAS):
        arqs += [pasta/n for n in ("plano.json","origem.json","operacoes.csv","diario.csv","resumo.csv")]
    arqs += [p for p in Path("resultados/fabrica").glob("h*/plano.json")
             if p.parent.name[1:3].isdigit() and 16 <= int(p.parent.name[1:3]) <= 26]
    arqs += [p.with_name("origem.json") for p in arqs if p.parent.parent.name=="fabrica"]
    codigos = sorted(Path("barras").glob("*.py"))
    datas = fam[FOCO].index
    meta = dict(criado=datetime.now().astimezone().isoformat(),base_git="6a1a41fa99e35098e098325034ca3072657cea8d",
                ambiente=[platform.python_version(),pd.__version__,np.__version__],
                protocolo=str(PROTOCOLO), comando=f"python -m barras.estudo_concentracao --salvar {destino}",
                OHLC={a:digest(q) for a,q in precos.items()}, janela_m5=12, K_max=.30, H24_adicional=24,
                instante="Fechamento M5 do sinal",custos=CUSTOS,primario=21,
                sem_janela="Preservar no principal. Vetar no estrito.",semente=20261223, replicas=5000,
                blocos=[10,5,20], datas_fora_calendario=datas.difference(calendario()).astype(str).tolist(),
                datas_sem_preco=calendario()[calendario().year>=2022].difference(datas).astype(str).tolist(),
                hashes={str(path):hash_arq(path) for path in arqs+codigos})
    (destino/"origem.json").write_text(json.dumps(meta,indent=2,ensure_ascii=False),encoding="utf8")
    h = {path.name:hash_arq(path) for path in sorted(destino.iterdir())}
    (destino/"sha256.json").write_text(json.dumps(h,indent=2),encoding="utf8")


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--salvar",required=True,type=Path)
    executar(cli.parse_args().salvar)
