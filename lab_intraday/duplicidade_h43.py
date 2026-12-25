"""Auditoria de códigos simultâneos na janela H43. Não recalcula ordens ou resultados."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .fontes import recorte, manifesto, sha

NATURA = ["NATU3", "NTCO3"]
BOLETINS = [
    "https://www.b3.com.br/pt_br/noticias/natura-co.htm",
    "https://ri.natura.com.br/noticias/natura-conclui-incorporacao-da-natura-co-e-voltara-a-ser-negociada-como-natu3/",
]


def pares(x, cols, extras=()):
    """Todas as combinações ordenadas de dois códigos distintos com chave coincidente."""
    y = x.loc[x.duplicated(cols, keep=False), ["ticker", *cols, *extras]]
    z = y.merge(y, on=cols, suffixes=("_1", "_2"))
    return z[z.ticker_1 < z.ticker_2].copy()


def sobrepostos(x, tempo, codigos):
    linhas, unicos = pd.factorize(x[tempo])
    col = codigos.get_indexer(x.ticker)
    if np.any(col < 0) or np.any(linhas < 0):
        raise ValueError("Código ou data sem chave")
    matriz = np.zeros((len(unicos), len(codigos)), np.float64)
    matriz[linhas, col] = 1
    return (matriz.T @ matriz).astype(int)


def examinar(a):
    """Exaustivo por horário e por seis pares de volumes, com contagens separadas de ticks."""
    if (a.duplicated(["ticker", "time"]).any() or
            not (a[["volume", "tick_volume"]] > 0).all().all()):
        raise ValueError("Barras sem unicidade ou sem volume positivo")
    minuto = a.time.dt.hour * 60 + a.time.dt.minute
    if not minuto.isin(range(630, 660, 5)).all() or not a.time.dt.floor("5min").equals(a.time):
        raise ValueError("Fora da janela H43")
    codigos = pd.Index(sorted(a.ticker.unique()))
    i, j = np.triu_indices(len(codigos), 1)
    t = sobrepostos(a, "time", codigos)
    ch = ["ticker_1", "ticker_2"]
    r = pd.DataFrame(dict(ticker_1=codigos[i], ticker_2=codigos[j], m5_comuns=t[i,j]))
    eq = pares(a, ["time", "volume", "tick_volume"])
    x = eq.groupby(ch).agg(m5_iguais=("time","size"), primeiro=("time","min"), ultimo=("time","max"))
    r = r.join(x, on=ch)
    a = a.sort_values(["ticker", "time"])
    b = a[a.groupby(["ticker","data"]).time.transform("size").eq(6)]
    y = b.iloc[::6][["ticker","data"]].reset_index(drop=True)
    for c in ("volume", "tick_volume"):
        y[[f"{c}_{k}" for k in range(6)]] = b[c].to_numpy().reshape(-1,6)
    comum = sobrepostos(y, "data", codigos)
    r["dias_comuns"] = comum[i,j]
    ticks = ["data", *(f"tick_volume_{k}" for k in range(6))]
    dias = pares(y, ticks, [f"volume_{k}" for k in range(6)])
    dias["volume_igual"] = np.logical_and.reduce([
        dias[f"volume_{k}_1"].eq(dias[f"volume_{k}_2"]) for k in range(6)]) if len(dias) else False
    dupla = pares(y, [*ticks, *(f"volume_{k}" for k in range(6))])
    duplicados = eq.groupby([*ch, eq.time.dt.normalize()]).size()
    assert len(dupla) == len(dias[dias.volume_igual]) == duplicados.eq(6).sum()
    r = r.join(dias.groupby(ch).size().rename("dias_tick_igual"), on=ch)
    r = r.join(dupla.groupby(ch).size().rename("dias_iguais"), on=ch)
    for k in ["dias_iguais", "dias_tick_igual", "m5_iguais"]:
        r[k] = r[k].fillna(0).astype(int)
    r["fracao_m5"] = r.m5_iguais/r.m5_comuns.replace(0, np.nan)
    r["fracao_blocos"] = r.dias_iguais/r.dias_comuns.replace(0, np.nan)
    return (r.sort_values(["dias_iguais","m5_iguais"], ascending=False),
            dias[[*ch, "data", "volume_igual"]].sort_values([*ch,"data"]))


def natura(a, vista, d):
    oficial = vista[vista.ticker.isin(NATURA)].set_index("data", verify_integrity=True)
    v = oficial[["ticker","nome","isin"]].reindex(d)
    esperado = np.where((d < "2019-12-18") | (d >= "2025-07-02"), "NATU3", "NTCO3")
    np.testing.assert_array_equal(esperado, v.ticker)
    partes = []
    for codigo in NATURA:
        z = a.loc[a.ticker.eq(codigo)].sort_values("time")
        partes.append(z.drop(columns=["data","ticker"]).set_index("time"))
        f = z.groupby("data").agg(m5=("time","size"), inicio=("open","first"),
                                  fim=("close","last"), fonte=("fonte","first"))
        f["voto"] = np.sign(f.fim - f.inicio).where(f.m5.eq(6))
        f["retorno"] = (f.fim/f.inicio - 1).where(f.m5.eq(6))
        v = v.join(f.add_suffix("_"+codigo))
    w = partes[0].join(partes[1], how="inner", lsuffix="_NATU3", rsuffix="_NTCO3")
    for k in ("open","close","volume","tick_volume"):
        w[k+"_igual"] = w[k+"_NATU3"].eq(w[k+"_NTCO3"])
    w["razao_open"] = w.open_NATU3/w.open_NTCO3
    w["razao_close"] = w.close_NATU3/w.close_NTCO3
    w["mesmo_sentido"] = np.sign(w.close_NATU3-w.open_NATU3).eq(
        np.sign(w.close_NTCO3-w.open_NTCO3))
    v["comuns"] = w.groupby(w.index.normalize()).size().reindex(d, fill_value=0)
    v["duplo"] = v.m5_NATU3.eq(6) & v.m5_NTCO3.eq(6)
    v["votos_iguais"] = v.voto_NATU3.eq(v.voto_NTCO3).where(v.duplo)
    return v, w


def exposicao(v, c, s):
    """Somente contagens de exposição. O boletim diário não precede uma ordem das 11h."""
    e = v.join(s[["P","B","disponivel","motivo","validos","A","x"]])
    for k in NATURA:
        a = c[c.ticker.eq(k)].set_index("data",verify_integrity=True)
        e["cesta_"+k] = e.index.isin(a.index)
        e["usado_"+k] = a.voto.reindex(e.index).notna()
        ok = a.voto.notna()
        np.testing.assert_array_equal(a.loc[ok,"voto"],v.loc[a.index[ok], "voto_"+k])
        e["diverge_"+k] = e["usado_"+k] & e.ticker.ne(k)
    e["duas_vagas"] = e.cesta_NATU3 & e.cesta_NTCO3
    e["dois_votos"] = e.usado_NATU3 & e.usado_NTCO3
    e["voto_repetido"] = e.dois_votos & e.votos_iguais.eq(True)
    e["ordem"] = e.P.ne(0)
    e["ordem_dupla"] = e.ordem & e.dois_votos
    e["ordem_nome_divergente"] = e.ordem & (e.diverge_NATU3 | e.diverge_NTCO3)
    duplo_valido = e.dois_votos & e.A.notna() & e.x.notna()
    e["ordem_treino_exposto"] = e.ordem & duplo_valido.shift(1).rolling(120, min_periods=1).sum().gt(0)
    return e


def conferir_pares(a, vista, r, livros):
    """Inspeciona todos os pares com seis contagens coincidentes em pelo menos um pregão."""
    lista = []
    for reg in r.loc[r.dias_tick_igual.gt(0)].itertuples():
        i,j = reg.ticker_1, reg.ticker_2
        dois = a[a.ticker.isin([i,j])].sort_values("time")
        b = dois[dois.ticker.eq(i)].merge(dois[dois.ticker.eq(j)], on=["time","data"],
                                          validate="1:1", suffixes=("_i","_j"))
        v = b.volume_i/b.volume_j
        x = b.open_i/b.open_j
        t = b.tick_volume_i.eq(b.tick_volume_j)
        assert len(b) == reg.m5_comuns
        assert (t & b.volume_i.eq(b.volume_j)).sum() == reg.m5_iguais
        g = b.groupby("data")
        completos = g.size().loc[lambda n: n.eq(6)].index
        votos = (np.sign(g.close_i.last() - g.open_i.first()) ==
                 np.sign(g.close_j.last() - g.open_j.first())).loc[completos]
        assert len(completos) == reg.dias_comuns
        linhas = pd.Index(b.data.unique())
        b3_i = linhas.isin(vista.loc[vista.ticker.eq(i), "data"])
        b3_j = linhas.isin(vista.loc[vista.ticker.eq(j), "data"])
        linha = dict(ticker_1=i,ticker_2=j,fonte_1="|".join(b.fonte_i.unique()),
                     fonte_2="|".join(b.fonte_j.unique()),inicio=b.time.min(),fim=b.time.max(),
                     m5=len(b),tick_igual=t.sum(),ambos_iguais=reg.m5_iguais,
                     dias=len(linhas),dias_completos=len(completos),votos_iguais=votos.sum(),
                     preco_min=x.min(),preco_med=x.median(),preco_max=x.max(),
                     volume_min=v.min(),volume_med=v.median(),volume_max=v.max(),
                     b3_so_1=(b3_i & ~b3_j).sum(),b3_so_2=(b3_j & ~b3_i).sum(),
                     b3_ambos=(b3_i & b3_j).sum(),b3_nenhum=(~b3_i & ~b3_j).sum())
        for nome,(c,s) in livros.items():
            z = c.loc[c.ticker.isin([i,j]) & c.data.dt.year.ge(2020)]
            vagas = z.groupby("data").ticker.nunique().eq(2)
            juntos = vagas.index[vagas]
            usou = z[z.voto.notna()].groupby("data").ticker.nunique().eq(2)
            ativos = usou.index[usou]
            linha["meses_"+nome] = juntos.to_period("M").nunique()
            linha["votos_"+nome] = len(ativos)
            linha["ordens_"+nome] = s.loc[ativos,"P"].ne(0).sum()
        lista.append(linha)
    return pd.DataFrame(lista)


def rodar(args):
    out = args.saida
    out.mkdir(exist_ok=False,parents=True)
    d = recorte()
    info = manifesto(args,d)
    a = pd.read_parquet(args.acoes, columns=["time","ticker","open","close","volume","tick_volume","fonte"])
    a["data"] = a.time.dt.normalize()
    if not a.data.isin(d).all():
        raise ValueError("Dados fora do recorte")
    vista = pd.read_parquet(args.vista)
    r, iguais = examinar(a)
    r.to_csv(out/"pares.csv",index=False)
    iguais.to_csv(out/"blocos_coincidentes.csv", index=False)
    info.update(m5=len(a), codigos=a.ticker.nunique(), pares=len(r), boletins=BOLETINS)
    v,w = natura(a,vista,d)
    v.to_csv(out/"natura_dias.csv")
    w.to_csv(out/"natura_barras.csv")
    v.groupby(v.ticker.ne(v.ticker.shift()).cumsum()).agg(
        codigo=("ticker","first"), isin=("isin","first"), pregoes=("ticker","size"),
        m5_NATU3=("m5_NATU3","sum"),m5_NTCO3=("m5_NTCO3","sum"),
        dias_duplos=("duplo","sum"), barras_duplas=("comuns","sum"),
        inicio=("ticker",lambda a:a.index.min()), fim=("ticker",lambda a:a.index.max())
    ).to_csv(out/"periodos.csv",index=False)
    mensais, livros = [], {}
    for nome, comp, sinais in [("principal",args.principal/"H43_componentes.csv",args.principal/"H43_sinais.csv"),
                               ("restrita",args.defasagem/"componentes_restritos.csv",
                                args.defasagem/"sinais_restritos.csv")]:
        for path in (comp,sinais):
            info["fontes"][str(path.resolve())] = sha(path)
        c = pd.read_csv(comp, parse_dates=["data"],usecols=["data","ticker","voto","emissor"])
        s = pd.read_csv(sinais, parse_dates=["data"]).set_index("data",verify_integrity=True)
        livros[nome] = c,s
        e = exposicao(v,c,s).loc["2020":]
        e.to_csv(out/f"exposicao_{nome}.csv")
        e.loc[e.ordem_nome_divergente].to_csv(out/f"ordens_expostas_{nome}.csv")
        cols = ["duas_vagas","dois_votos","voto_repetido","ordem","ordem_dupla","ordem_nome_divergente",
                "usado_NATU3","usado_NTCO3","ordem_treino_exposto"]
        mensais.append(e[cols].groupby(e.index.to_period("M")).sum().assign(versao=nome))
    pd.concat(mensais).rename_axis("mes").to_csv(out/"mensal.csv")
    conferir_pares(a,vista,r,livros).to_csv(out/"investigados.csv",index=False)
    (out/"manifesto.json").write_text(json.dumps(info,ensure_ascii=False,default=str,indent=2),encoding="utf8")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--acoes",type=Path,default=Path("dados/acoes_tickers.parquet"))
    p.add_argument("--vista",type=Path,default=Path("resultados/h43_b3_002/vista.parquet"))
    p.add_argument("--principal",type=Path,default=Path("resultados/lab_h42_h43_h40_h41_003"))
    p.add_argument("--defasagem",type=Path,default=Path("resultados/lab_defasagem_001"))
    p.add_argument("--saida",type=Path,required=True)
    rodar(p.parse_args())
