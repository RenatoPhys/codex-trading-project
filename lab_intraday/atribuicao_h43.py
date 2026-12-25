"""H43. Sensibilidade descritiva a dois cadastros já medidos, sem escolher parâmetros."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from barras.dados import DATABASE
from .amplitude import blocos, selecionar, participacao, estimar
from .experimento import executar
from .fontes import recorte, futuro, manifesto, sha

CHAVE = ["data", "emissor", "ticker"]
VERSOES = ("pp", "rp", "pr", "rr")


def escala(s):
    """Desvio residual de treino, preservando lacunas dentro dos 120 pregões."""
    valores = np.full(len(s), np.nan)
    for i in np.flatnonzero(s.disponivel):
        treino = s.iloc[max(0, i-120):i][["A", "x"]].dropna()
        if len(treino) < 80 or len(treino) != s.n.iat[i]:
            raise ValueError("Histórico diferente do ajuste original")
        erros = treino.A - s.alfa.iat[i] - s.beta.iat[i] * treino.x
        valores[i] = np.linalg.norm(erros) / np.sqrt(len(treino)-2)
    return pd.Series(valores, index=s.index)


def sinais(a, ajuste):
    """A de uma versão, ajuste da outra. O x e o relógio são comuns."""
    if not a.index.equals(ajuste.index) or not a.x.equals(ajuste.x):
        raise ValueError("Datas ou retornos do WIN incompatíveis")
    if not ajuste.escala.gt(0).all():
        raise ValueError("Escala insuficiente")
    z = (a.A - ajuste.alfa - ajuste.beta * a.x) / ajuste.escala
    opera = (z.abs() >= 1) & a.x.ne(0)
    return a[["decisao", "disponivel"]].assign(
        z=z, P=np.sign(z.where(opera, 0)).astype(int), B=np.sign(a.x.where(opera, 0)).astype(int))


def shapley(pp, rp, pr, rr):
    """Troca a amplitude primeiro e depois o ajuste, e repete na ordem inversa."""
    a = ((rp-pp) + (rr-pr)) / 2
    h = ((pr-pp) + (rr-rp)) / 2
    np.testing.assert_allclose(a+h, rr-pp, atol=1e-10)
    return a, h


def componentes(dias, acoes, documentos):
    """Reconstrói os blocos de ambas as versões e separa fonte incompleta de exclusão cadastral."""
    bruto = blocos(acoes, dias).reset_index()
    d = pd.read_parquet(documentos)
    if d.duplicated(CHAVE).any() or not d.recebido_geral.lt(d.data).all():
        raise ValueError("Cadastro sem unicidade ou anterioridade")
    b = bruto.merge(d[CHAVE+["defasado", "barras"]], on=CHAVE, validate="1:1", how="left")
    if not b.barras.eq(6).all() or not d.barras.eq(6).sum() == len(b):
        raise ValueError("Barras e blocos do cadastro não conferem")
    for nome, mascara in [("p", b.barras.eq(6)), ("r", ~b.defasado)]:
        f = b.loc[mascara].drop(columns=["barras", "defasado"]).set_index("data").sort_index()
        u = selecionar(f, dias)
        s, c = participacao(f, dias, u)
        c = c.merge(d[CHAVE + ["barras", "documento", "documento_geral", "defasado"]],
                    on=CHAVE, how="left", validate="1:1")
        c["faltam_barras"] = ~c.barras.eq(6)
        c["corte_cadastral"] = c.barras.eq(6) & c.defasado.eq(True)
        ausente = c.faltam_barras | (c.corte_cadastral & (nome == "r"))
        if not c.ausente.equals(ausente):
            raise ValueError("Classificação incompleta de ausências")
        yield s, c, u


def cestas(up, ur, avaliacao):
    """Compara emissores e classes separadamente, somente com cesta completa em ambos."""
    meses = avaliacao.to_period("M").unique()
    q = ["mes", "emissor"]
    campos = [*q, "ticker", "ordem", "blocos", "movimentos"]
    p, r = [u.loc[u.selecionado & u.mes.isin(meses), campos] for u in (up, ur)]
    c = p.merge(r, on=q, how="outer", suffixes=("_p", "_r"), validate="1:1")
    c["conjunto"] = c.ticker_p.notna() & c.ticker_r.notna()
    c["mesmo_par"] = c.ticker_p.eq(c.ticker_r)
    c["troca_classe"] = c.conjunto & ~c.mesmo_par
    e = c.groupby("mes").agg(n_p=("ticker_p", "count"), n_r=("ticker_r", "count"),
                            emissores_comuns=("conjunto", "sum"), pares_comuns=("mesmo_par", "sum"),
                            troca_classe=("troca_classe", "sum")).reindex(meses, fill_value=0)
    e.index.name = "mes"
    ambos = e.n_p.eq(40) & e.n_r.eq(40)
    e.loc[~ambos, ["emissores_comuns", "pares_comuns", "troca_classe"]] = np.nan
    e["jaccard_emissor"] = e.emissores_comuns / (80 - e.emissores_comuns)
    e["jaccard_par"] = e.pares_comuns / (80 - e.pares_comuns)
    c = c.loc[c.mes.isin(e.index[ambos])].copy()
    c["sai"] = c.ticker_r.isna()
    c["entra"] = c.ticker_p.isna()
    # Entrada e saída referem-se à mudança de cadastro, não à passagem do tempo.
    return e, c


def auditar_previa(base, defasagem, amostra, win, info, dias):
    caminhos = [base/"H43_sinais.csv", defasagem/"sinais_restritos.csv"]
    originais = [base/"H43_universo.csv", defasagem/"universo_restrito.csv"]
    livros = []
    for (s, c, u), path, cesta in zip(amostra, caminhos, originais):
        s = estimar(win, s)
        anterior = pd.read_csv(path, parse_dates=["data", "decisao"],
                               float_precision="round_trip").set_index("data")
        if not s.index.equals(dias):
            raise ValueError("O calendário não confere")
        pd.testing.assert_frame_equal(s, anterior, check_freq=False, check_dtype=False,
                                      rtol=1e-12, atol=1e-12)
        chaves = ["mes", "emissor", "ticker", "ordem", "blocos", "movimentos"]
        t = u.loc[u.selecionado, chaves].reset_index(drop=True)
        t["mes"] = t.mes.astype(str)
        pd.testing.assert_frame_equal(t, pd.read_csv(cesta)[chaves], check_dtype=False)
        s["escala"] = escala(s)
        for p in [path, cesta]:
            info["fontes"][str(p.resolve())] = sha(p)
        livros.append((s, c, u))
    return livros


def classificar(p, r):
    return np.select([p.eq(0) & r.eq(0), p.eq(r), p.eq(0), r.eq(0)],
                     ["caixa", "mesmo_lado", "so_restrita", "so_principal"], "opostos")


def contrafactuais(p, r, win, espera):
    """As colunas pp, rp, pr e rr usam respectivamente (A, ajuste) de principal ou restrita."""
    if not (p.disponivel & r.disponivel).all():
        raise ValueError("Contrafactual sem estimação comum")
    d = pd.DataFrame(index=p.index)
    for k, base in [("p", p), ("r", r)]:
        for nome in ["A", "alfa", "beta", "escala", "n", "validos"]:
            d[nome+"_"+k] = base[nome]
        d["margem_"+k] = base.z.abs() - 1
    d["x"] = p.x
    d["grupo"] = classificar(p.P, r.P)
    di = []
    for k, (atual, ajuste) in zip(VERSOES, [(p,p), (r,p), (p,r), (r,r)]):
        s = sinais(atual, ajuste)
        if k in ("pp", "rr"):
            np.testing.assert_allclose(s.z, atual.z, atol=1e-12)
            np.testing.assert_array_equal(s.P, atual.P)
            np.testing.assert_array_equal(s.B, atual.B)
        a = executar(win, s, "WIN", espera)
        if a.indeterminada.any():
            raise ValueError("Abertura indeterminada no contrafactual")
        e = pd.DataFrame(dict(operacoes=a.P.ne(0), mudancas=a.P.ne(p.P),
                              adicoes=a.P.ne(0) & p.P.eq(0), retiradas=a.P.eq(0) & p.P.ne(0),
                              viradas=a.P.ne(0) & a.P.eq(-p.P),
                              inversoes=a.P.ne(0) & a.P.eq(-a.B),
                              liquido=a.P_6, controle=a.B_6, excesso=a.P_6-a.B_6)).astype(float)
        di.append(e)
        d = d.join(a[["P", "B", "z", "preco_entrada", "preco_saida"]].add_suffix("_"+k))
    a, h = shapley(*di)
    d = pd.concat([d, *(t.add_suffix("_"+k) for t,k in zip(di, VERSOES)),
                   a.add_suffix("_A"), h.add_suffix("_ajuste")], axis=1)
    d["delta_A"] = d.A_r - d.A_p
    d["delta_z"] = d.z_rr - d.z_pp
    d["z_A"], d["z_ajuste"] = shapley(*(d["z_"+k] for k in VERSOES))
    d["latente"] = d.P_pp.eq(d.P_rr) & (d.P_rp.ne(d.P_pp) | d.P_pr.ne(d.P_pp))
    d["delta_liquido"] = d.liquido_rr - d.liquido_pp
    d["delta_excesso"] = d.excesso_rr - d.excesso_pp
    return d, list(di[0].columns)


def margem(d):
    linhas = []
    for grupo, g in [("todos", d), ("alterados", d.loc[d.P_pp.ne(d.P_rr)]),
                     ("estaveis", d.loc[d.P_pp.eq(d.P_rr)]), *d.groupby("grupo")]:
        for nome, v in [("principal", g.margem_p.abs()), ("restrita", g.margem_r.abs()),
                        ("minimo", np.minimum(g.margem_p.abs(), g.margem_r.abs())),
                        ("distancia_z", g.delta_z.abs())]:
            q = v.quantile([.1, .25, .5, .75, .9])
            linhas.append(dict(grupo=grupo, metrica=nome, n=len(g), q10=q.iloc[0], q25=q.iloc[1],
                               mediana=q.iloc[2], q75=q.iloc[3], q90=q.iloc[4]))
    return pd.DataFrame(linhas)


def agregar(d, campos, espera, nome, g):
    cols = [x+"_"+s for x in campos for s in (*VERSOES, "A", "ajuste")]
    cols += ["latente", "delta_liquido", "delta_excesso"]
    out = d[cols].groupby(g).sum()
    out["dias"] = d.groupby(g).size()
    return out.assign(espera=espera).rename_axis(nome).reset_index()


def sobreposicao(out, avaliacao, p, r, c, cr, u, ur, dia):
    meses, alteracoes = cestas(u, ur, avaliacao)
    alteracoes.to_csv(out/"pares_mensais.csv", index=False)
    m = alteracoes.groupby("emissor")[["sai", "entra", "troca_classe", "mesmo_par"]].sum()
    m["meses_diferentes"] = m.sai+m.entra+m.troca_classe
    parcelas = []
    for k, comp, sinal in [("p", c, p), ("r", cr, r)]:
        comp = comp[comp.data.isin(avaliacao)].copy()
        comp["estimavel"] = comp.data.map(sinal.disponivel)
        comp["dia_comum"] = comp.data.isin(dia.index)
        comp["peso_voto"] = comp.voto.fillna(0) / comp.data.map(sinal.validos).replace(0, np.nan)
        comp["altera_decisao"] = comp.data.isin(dia.index[dia.P_pp.ne(dia.P_rr)])
        if "corte_cadastral" not in comp:
            comp["corte_cadastral"] = np.nan
            comp["faltam_barras"] = np.nan
        cols = ["ausente", "faltam_barras", "corte_cadastral"]
        comp.loc[comp.ausente].to_csv(out/f"ausencias_{k}.csv", index=False)
        por_mes = comp.groupby("mes")[cols].sum(min_count=1)
        por_mes["blocos"] = comp.groupby("mes").voto.count()
        por_mes["dias_abaixo_36"] = sinal.validos.loc[avaliacao].lt(36).groupby(
            avaliacao.to_period("M")).sum()
        meses = meses.join(por_mes.add_suffix("_"+k))
        por_emissor = comp.groupby("emissor")[cols].sum(min_count=1)
        por_emissor["blocos"] = comp.groupby("emissor").voto.count()
        por_emissor["tickers"] = comp.groupby("emissor").ticker.agg(lambda x: "|".join(sorted(x.unique())))
        m = m.join(por_emissor.add_suffix("_"+k), how="outer")
        parcelas.append(comp.loc[comp.dia_comum, ["data", "emissor", "ticker", "voto", "peso_voto"]])
        regra = sinal.loc[avaliacao]
        x = regra.assign(mes=avaliacao.to_period("M")).groupby("mes").agg(
            dias_estimaveis=("disponivel", "sum"), dias_sem_cesta=("cesta", lambda z: z.eq(0).sum()))
        meses = meses.join(x.add_suffix("_"+k))
    votos = parcelas[0].merge(parcelas[1], on=["data", "emissor"], how="outer",
                              suffixes=("_p", "_r"), validate="1:1")
    votos["delta_A"] = votos.peso_voto_r.fillna(0) - votos.peso_voto_p.fillna(0)
    votos["abs_delta_A"] = votos.delta_A.abs()
    np.testing.assert_allclose(votos.groupby("data").delta_A.sum().reindex(dia.index),
                               dia.delta_A, atol=1e-12)
    afetados = votos[votos.data.isin(dia.index[dia.P_pp.ne(dia.P_rr)])]
    afetados.to_csv(out/"votos_nas_mudancas.csv", index=False)
    for nome, g in [("comuns", votos), ("alterados", afetados)]:
        m["abs_delta_A_"+nome] = g.groupby("emissor").abs_delta_A.sum()
    m.sort_values("meses_diferentes", ascending=False).to_csv(out/"emissores.csv")
    meses.to_csv(out/"sobreposicao.csv")


def carregar_versao(pasta, info, dias):
    def ler(arquivo, **kwargs):
        path = pasta/(arquivo+".csv")
        info["fontes"][str(path.resolve())] = sha(path)
        return pd.read_csv(path, float_precision="round_trip", **kwargs)
    s = ler("H43_sinais", parse_dates=["data", "decisao"]).set_index("data")
    if not s.index.equals(dias):
        raise ValueError("Calendário incompatível")
    s["escala"] = escala(s)
    if not all((pasta/(nome+".csv")).exists() for nome in ["H43_universo", "H43_componentes"]):
        return s, None, None
    u = ler("H43_universo")
    c = ler("H43_componentes", parse_dates=["data"])
    for df in (u, c):
        df["mes"] = pd.PeriodIndex(df.mes, freq="M")
    return s, c, u


def rodar(args):
    out = args.saida
    out.mkdir(exist_ok=False, parents=True)
    dias = recorte()
    avaliacao = dias[dias.year >= 2020]
    info = manifesto(args, dias)
    win, info["WIN"] = futuro(args.m5, "WIN", dias)
    for pasta in [args.principal, args.defasagem]:
        anterior = json.loads((pasta/"manifesto.json").read_text(encoding="utf8"))
        if info["WIN"]["sha256"] != anterior["WIN"]["sha256"]:
            raise ValueError("O WIN mudou")
        if sha(args.acoes) not in anterior["fontes"].values():
            raise ValueError("As ações de referência mudaram")
    if args.alternativa is not None:
        p, c, u = carregar_versao(args.principal, info, dias)
        r, cr, ur = carregar_versao(args.alternativa, info, dias)
        info["variante"] = str(args.alternativa)
    else:
        docs = args.defasagem/"documentos_por_dia.parquet"
        info["fontes"][str(docs.resolve())] = sha(docs)
        (p,c,u), (r,cr,ur) = auditar_previa(args.principal, args.defasagem,
            componentes(dias, args.acoes, docs), win, info, dias)
        info["variante"] = "restrita"
    comum = avaliacao[(p.disponivel & r.disponivel).loc[avaliacao]]
    if comum.empty:
        raise ValueError("Nenhuma data em comum")
    info["comuns"] = len(comum)
    tabelas = {}
    for espera in (5, 10):
        d, campos = contrafactuais(p.loc[comum], r.loc[comum], win, espera)
        referencia = args.principal/f"H43_{espera}.csv"
        alt = (args.alternativa/f"H43_{espera}.csv" if args.alternativa else
               args.defasagem/f"restrito_{espera}.csv")
        for v, path in [("pp", referencia), ("rr", alt)]:
            info["fontes"][str(path.resolve())] = sha(path)
            ref = pd.read_csv(path, parse_dates=["data"]).set_index("data").loc[comum]
            for antigo, novo in [("P", "P"), ("B", "B"), ("P_6", "liquido"), ("B_6", "controle")]:
                np.testing.assert_array_equal(ref[antigo], d[novo+"_"+v])
        d.to_csv(out/f"contrafactuais_{espera}.csv")
        for nome, chave in [("mes", comum.to_period("M")), ("ano", comum.year), ("grupo", d.grupo),
                            ("amostra", np.where(d.P_pp.ne(d.P_rr), "alterados", "estaveis")),
                            ("total", np.full(len(d), "todos"))]:
            tabelas.setdefault(nome, []).append(agregar(d, campos, espera, nome, chave))
        if espera == 5:
            margem(d).to_csv(out/"margens.csv", index=False)
            if c is not None and cr is not None:
                sobreposicao(out, avaliacao, p, r, c, cr, u, ur, d)
    for nome, frames in tabelas.items():
        pd.concat(frames).to_csv(out/(nome+".csv"), index=False)
    (out/"manifesto.json").write_text(json.dumps(info, indent=2, default=str,
                                                  ensure_ascii=False), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--m5", type=Path, default=DATABASE)
    parser.add_argument("--principal", type=Path, default=Path("resultados/lab_h42_h43_h40_h41_003"))
    parser.add_argument("--defasagem", type=Path, default=Path("resultados/lab_defasagem_001"))
    parser.add_argument("--acoes", type=Path, default=Path("dados/acoes_historicas.parquet"))
    parser.add_argument("--alternativa", type=Path, help="Outra pasta com sinais e diários H43 completos")
    parser.add_argument("--saida", type=Path, required=True)
    rodar(parser.parse_args())
