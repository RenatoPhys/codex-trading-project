"""Contrastes descritivos V2–V5. Os cortes vêm só do treino de V2."""

from itertools import product

import numpy as np
import pandas as pd

LIVROS = ["P", "B", "delta", "bruto_P", "bruto_B"]


def _pares(sinais, diario):
    """Cada regra usa seu próprio calendário completo na avaliação."""
    colunas = LIVROS + (["placebo_liquido"] if "placebo_liquido" in diario else [])
    x = sinais.join(diario[colunas], how="inner", validate="one_to_one")
    validos = x.status.eq("valido") & np.isfinite(x[LIVROS + ["candidata", "controle"]]).all(axis=1)
    x = x.loc[validos].copy()
    if not np.allclose(x.P - x.B, x.delta, rtol=0, atol=1e-7):
        raise ValueError("Inconsistência entre os livros P, B e delta.")
    return x


def _resumo(x):
    mudou = x.candidata.ne(x.controle)
    return dict(pregoes=len(x), operacoes_P=x.candidata.ne(0).sum(),
                operacoes_B=x.controle.ne(0).sum(), mudancas=mudou.sum(),
                **x[LIVROS].sum(min_count=1).to_dict(),
                P_dia=x.P.mean(), delta_dia=x.delta.mean())


def _salvar(pasta, nome, linhas):
    pd.DataFrame(linhas).to_csv(pasta / (nome + ".csv"), index=False, mode="x")


def _periodos(x):
    yield "total", x
    yield from x.groupby(x.index.year)


def _atribuicao(x):
    # A contribuição bruta tem o sinal inverso ao bruto dos descartados.
    bruto = x.bruto_P - x.bruto_B
    custos = (x.bruto_B - x.B) - (x.bruto_P - x.P)
    if not np.allclose(bruto + custos, x.delta, rtol=0, atol=1e-7):
        raise ValueError("A atribuição de negócios descartados não fecha.")
    return dict(**_resumo(x), bruto_evitado=bruto.sum(min_count=1),
                custos_poupados=custos.sum(min_count=1), media_bruto_B=x.bruto_B.mean())


def _v2(pasta, sinais, pares):
    treino = sinais.loc["2019":"2021"]
    if "operavel" in treino:
        treino = treino.loc[treino.operavel]
    treino = treino.loc[treino.status.eq("valido") & treino.controle.isin([-1, 1])]
    treino = treino.loc[np.isfinite(treino[["D", "K"]]).all(axis=1)]
    x = pares.loc[pares.controle.ne(0)].copy()
    if not ((x.candidata == x.controle) | (x.candidata == 0)).all():
        raise ValueError("V2 só pode filtrar uma entrada do controle.")
    cortes = []
    for campo in ["D", "K"]:
        # Evitar arredondar 1/3 ao convertê-lo para um percentual de 0 a 100.
        a, b = (np.quantile(treino[campo].abs(), [1/3, 2/3], method="linear")
                if len(treino) else (np.nan, np.nan))
        cortes.append(dict(medida="abs_D" if campo == "D" else "K",
                           n_treino=len(treino), corte_1_3=a, corte_2_3=b,
                           criterio="controle ativo 2019–2021, linear, empate no tercil inferior"))
        # Sem treino, não buscar limites na avaliação. O grupo sem corte fica explícito.
        x["tercil_" + campo] = (np.searchsorted([a, b], x[campo].abs(), side="left") + 1
                                if len(treino) else "sem_treino")
    _salvar(pasta, "v2_tercis", cortes)
    geral, celulas = [], []
    tercis = [1, 2, 3] if len(treino) else ["sem_treino"]
    for periodo, y in _periodos(x):
        geral.append(dict(periodo=periodo, grupo="todos", **_atribuicao(y)))
        for grupo, retidos in [("retidos", True), ("descartados", False)]:
            z = y.loc[y.candidata.ne(0) == retidos]
            geral.append(dict(periodo=periodo, grupo=grupo, **_atribuicao(z)))
            if periodo != "total":
                continue
            for lado, d, k in product([-1, 1], tercis, tercis):
                g = z.loc[(z.controle == lado) & (z.tercil_D == d) & (z.tercil_K == k)]
                celulas.append(dict(grupo=grupo, lado_controle=lado, tercil_abs_D=d,
                                    tercil_K=k, **_atribuicao(g)))
    _salvar(pasta, "v2_atribuicao", geral)
    _salvar(pasta, "v2_celulas", celulas)


def _v3(pasta, x):
    linhas = []
    p, b = x.candidata, x.controle
    grupos = {"todos": x, "mudancas": x.loc[p != b], "troca_lado": x.loc[p*b < 0],
              "pulou": x.loc[(p == 0) & (b != 0)], "entrada_nova": x.loc[(p != 0) & (b == 0)],
              "acordo_operado": x.loc[(p == b) & (p != 0)], "caixa": x.loc[(p == b) & (p == 0)]}
    for grupo, g in grupos.items():
        ticks = g.distancia_ticks
        linhas.append(dict(grupo=grupo, **_resumo(g), distancia_media_ticks=ticks.mean(),
                           mediana_ticks=ticks.median(), p95_ticks=ticks.quantile(.95),
                           max_ticks=ticks.max(), media_A_menos_A0_ticks=(g.A - g.A0).mean()/5))
    _salvar(pasta, "v3_ancoras", linhas)


def _v4(pasta, x, rolagens):
    ativos = x.loc[x.controle.ne(0)]
    lideres = []
    for estado, lado, lider in product(["acordo", "desacordo"], [-1, 1], ["WIN", "WDO", "empate"]):
        g = ativos.loc[(ativos.candidata.ne(ativos.controle) == (estado == "desacordo"))
                       & (ativos.candidata == lado) & (ativos.lider == lider)]
        lideres.append(dict(estado=estado, lado_candidata=lado, lider=lider, **_resumo(g)))
    _salvar(pasta, "v4_lider", lideres)

    dispersao = []
    for grupo, g in [("todos", x), ("operados", ativos)]:
        for ativo in ("WIN", "WDO"):
            a = g["A_" + ativo]
            dispersao.append(dict(grupo=grupo, ativo=ativo, pregoes=a.count(), media=a.mean(),
                                  desvio_amostral=a.std(), mediana=a.median(), p05=a.quantile(.05),
                                  p95=a.quantile(.95), intervalo_interquartil=a.quantile(.75)-a.quantile(.25)))
    _salvar(pasta, "v4_dispersao", dispersao)

    if rolagens is None:
        rolagens = pd.DataFrame(index=x.index, columns=["WIN", "WDO"])
    r = rolagens[["WIN", "WDO"]].reindex(x.index).astype("boolean")
    categorias = r.apply(lambda col: col.map({True: "sim", False: "nao"}).fillna("desconhecida"))
    grupos = x.groupby([categorias.WIN, categorias.WDO], dropna=False)
    _salvar(pasta, "v4_rolagem", [
        dict(rolagem_WIN=win, rolagem_WDO=wdo, **_resumo(g)) for (win, wdo), g in grupos
    ] or [dict(rolagem_WIN="sem_pares", rolagem_WDO="sem_pares", **_resumo(x))])

    placebo = []
    if "placebo_liquido" not in x:
        x["placebo_liquido"] = np.nan
    for periodo, y in _periodos(x):
        z = y.loc[np.isfinite(y.placebo_liquido) & y.placebo.notna()]
        dif = z.placebo_liquido - z.B
        ganho = z.P - z.placebo_liquido
        placebo.append(dict(periodo=periodo, pregoes_antes=len(y), sem_placebo=len(y)-len(z),
                            **_resumo(z), mudancas_placebo=z.placebo.ne(z.controle).sum(),
                            placebo_liquido=z.placebo_liquido.sum(min_count=1),
                            delta_placebo=dif.sum(min_count=1), delta_placebo_dia=dif.mean(),
                            ganho_sobre_placebo=ganho.sum(min_count=1),
                            ganho_sobre_placebo_dia=ganho.mean()))
    _salvar(pasta, "v4_placebo", placebo)


def _v5(pasta, sinais, x):
    if x.empty:
        return
    linhas = []
    for grupo, g in [("retidos", x.loc[x.candidata != 0]),
                     ("descartados", x.loc[(x.candidata == 0) & (x.controle != 0)]),
                     ("sem_sinal", x.loc[x.controle == 0])]:
        linhas.append(dict(grupo=grupo, **_atribuicao(g), contratos=g.total.sum(min_count=1),
                           negocios=g.n.sum(min_count=1), mediana_contratos=g.total.median(),
                           mediana_negocios=g.n.median(), mediana_fracao=g.fracao.median()))
    _salvar(pasta, "v5_grupos", linhas)
    meses = []
    for mes, y in sinais.groupby(sinais.index.to_period("M")):
        g = x.loc[x.index.isin(y.index)]
        meses.append(dict(mes=str(mes), calendario=len(y), com_total=y.total.gt(0).sum(),
                          cobertura_95=y.fracao.between(.95, 1).sum(),
                          decisoes_validas=y.status.eq("valido").sum(), pares=len(g),
                          fracao_pares=len(g)/len(y), contratos_pares=g.total.sum(min_count=1),
                          negocios_pares=g.n.sum(min_count=1)))
    _salvar(pasta, "v5_cobertura", meses)


def contrastes(pasta, decisoes, diarios, rolagens=None):
    """Salva diagnósticos no estresse sem atraso, sem juntar os livros."""
    for regra in ("V2", "V3", "V4", "V5"):
        if regra not in diarios or regra not in decisoes:
            continue
        sinais = decisoes[regra]
        avaliacao = sinais.loc["2022-01-01":"2026-12-21"]
        x = _pares(avaliacao, diarios[regra])
        if regra == "V2":
            _v2(pasta, sinais, x)
        elif regra == "V3":
            _v3(pasta, x)
        elif regra == "V4":
            _v4(pasta, x, rolagens)
        else:
            _v5(pasta, avaliacao, x)
