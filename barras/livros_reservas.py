"""Simulação R1–R3 em M5. R2 preserva dois relógios independentes."""
import numpy as np
import pandas as pd

from .horizonte_volume import cobertura, executar, horario, resumir
from .auditoria import diagnostico


def organizar(sinal, p, regra, atraso, perna=None):
    t = sinal.copy()
    if perna is not None:
        # Em R2 a decisão antecede a abertura teórica em cinco minutos.
        # O campo disponivel_em da cobertura antiga representa a abertura.
        # Restaurar a hora do sinal na exportação, sem usar o preço da espera.
        previsto = t.index + horario(regra[2])
        if not (t.disponivel_em + pd.Timedelta(minutes=5)).eq(previsto).all():
            raise ValueError("Espera incorreta em R2.")
        t["candidata"] = t.lado if perna == "P" else 0
        t["controle"] = t.lado if perna == "B" else 0
        c = cobertura(t.assign(disponivel_em=previsto), p, regra, atraso)
        c["disponivel_em"] = t.disponivel_em
        falta = c.sinal_valido & ~t.disponivel_em.isin(p.index)
        c.loc[falta, "motivo"] = "falta_na_espera"
        c.loc[falta, "primeira_falta"] = t.disponivel_em[falta]
        c.loc[falta, ["elegivel", "sinal_valido"]] = False
    else:
        c = cobertura(t, p, regra, atraso)
    return t, c


def preparar(sinais, precos, plano):
    grades = {}
    for nome, regra in plano["regras"].items():
        perna = {"R2": "P", "R2_controle": "B"}.get(nome)
        for atraso in plano["atrasos_min"]:
            grades[nome, atraso] = organizar(sinais[nome], precos[regra[0]], regra, atraso, perna)
    m = pd.DataFrame(index=sinais["R1"].index)
    for atraso in plano["atrasos_min"]:
        for k in ("R1", "R2", "R3"):
            valido = grades[k, atraso][1].elegivel.copy()
            if k == "R2":
                valido &= grades["R2_controle", atraso][1].elegivel
            m[f"{k}_{atraso}"] = valido
    m["comum"] = m[["R1_0", "R2_0", "R3_0"]].all(axis=1) & (m.index >= plano["avaliacao"])
    return grades, m


def _horarios(d1, d2, m1, m2):
    """Δ intradiário em R2. O livro das 13h15 está zerado antes das 14h15."""
    d = d1.copy()
    d["controle"] = d2.controle
    d[["B", "status_B", "bruto_B"]] = d2[["B", "status_B", "bruto_B"]]
    d["motivo_controle"] = d2.motivo
    d["elegivel"] = d1.elegivel & d2.elegivel
    d["delta"] = d.P - d.B
    d["mudanca"] = np.select(
        [d.candidata.isna() | d.controle.isna(),
         d.candidata.eq(0) & d.controle.eq(0), d.candidata.eq(d.controle),
         d.candidata.eq(0), d.controle.eq(0)],
        ["indisponivel", "caixa_ambos", "mesmo_lado_outro_horario", "pulou", "adicionou"],
        default="inverteu")
    marcas = dict(P=m1["P"], B=m2["B"])
    marcas["delta"] = np.column_stack([marcas["P"], marcas["P"][:, -1:] - marcas["B"]])
    return d, marcas


def simular(k, grades, precos, plano, atraso):
    def livro(nome):
        regra = plano["regras"][nome]
        ativo = regra[0]
        t, c = grades[nome, atraso]
        ini = plano["avaliacao"]
        return executar(t.loc[ini:], c.loc[ini:], precos[ativo], regra, atraso,
                        plano["custo_centavos"][ativo])
    controle = livro("R2_controle") if k == "R2" else None
    for custo, d, ops, marcas in livro(k):
        if k == "R2":
            custo2, d2, ops2, marcas2 = next(controle)
            if custo != custo2 or not d.index.equals(d2.index):
                raise ValueError("Custos ou datas incompatíveis em R2.")
            d, marcas = _horarios(d, d2, marcas, marcas2)
            ops = pd.concat([ops, ops2])
        else:
            d["motivo_controle"] = d.motivo
        d["bruto_incremental"] = d.bruto_P - d.bruto_B
        d["custos_poupados"] = (d.controle.abs() - d.candidata.abs()) * custo / 100
        if k != "R2":
            iguais = d.elegivel & d.candidata.eq(d.controle)
            if not d.delta[iguais].eq(0).all():
                raise ValueError("Decisões idênticas em horário comum com resultado diferente.")
        pares = d[d.elegivel]
        if not (pares.delta == pares.bruto_incremental + pares.custos_poupados).all():
            raise ValueError("Custos e diferença dos livros não reconciliados.")
        if k == "R1":
            fora = pares.loc[pares.candidata.ne(pares.controle)]
            if not fora.candidata.eq(0).all() or not fora.delta.eq(-fora.B).all():
                raise ValueError("O filtro K deve apenas remover operações.")
        yield custo, d, ops, marcas


def resumo_periodo(d, marcas, usar):
    r = resumir(d, marcas, usar)
    x = d.loc[usar]
    if len(x):
        r["bruto_incremental"] = x.bruto_incremental.sum()
        r["custos_poupados"] = x.custos_poupados.sum()
        r["ambos_caixa"] = (x.candidata.eq(0) & x.controle.eq(0)).sum()
        r["ambos_operam"] = (x.candidata.ne(0) & x.controle.ne(0)).sum()
        r["mesmo_lado_em_horas_distintas"] = x.mudanca.eq("mesmo_lado_outro_horario").sum()
        r["dias_com_mudanca"] = r["desacordos"] + r["mesmo_lado_em_horas_distintas"]
    return r


def avaliar(grades, mascaras, precos, plano, destino):
    def escrever(nome, df, index=True):
        df.to_csv(destino / (nome + ".csv"), index=index, mode="x")
    totais, anuais, diarios, ordens, principais, curvas = [], [], [], [], {}, []
    for k in ("R1", "R2", "R3"):
        ativo = plano["regras"][k][0]
        for atraso in plano["atrasos_min"]:
            for custo, d, ops, marcas in simular(k, grades, precos, plano, atraso):
                d["comum"] = mascaras.comum.reindex(d.index)
                d["regra"] = k
                if not d.elegivel.equals(mascaras.loc[d.index, f"{k}_{atraso}"]):
                    raise ValueError("Cobertura divergente daquela registrada antes da execução.")
                diarios.append(d)
                ordens.append(ops.assign(regra=k))
                if not atraso and custo == plano["estresse_centavos"][ativo]:
                    principais[k] = d
                for amostra, usar in [("par", d.elegivel), ("comum", d.elegivel & d.comum)]:
                    chave = dict(regra=k, amostra=amostra, atraso_min=atraso, custo_centavos=custo)
                    totais.append(dict(**chave, **resumo_periodo(d, marcas, usar)))
                    curvas.append(d.loc[usar, ["P", "B", "delta"]].cumsum().assign(**chave))
                    for ano in d.index.year.unique():
                        corte = usar & (d.index.year == ano)
                        anuais.append(dict(**chave, ano=ano, **resumo_periodo(d, marcas, corte)))
    diario = pd.concat(diarios)
    escrever("diario", diario)
    escrever("curvas", pd.concat(curvas))
    escrever("operacoes", pd.concat(ordens).sort_values(["regra", "entrada", "cenario_centavos"]))
    escrever("anual", pd.DataFrame(anuais), False)
    estresse = pd.concat(principais.values())
    validos = estresse[estresse.elegivel]
    escrever("mudancas", validos[~validos.mudanca.isin(["coincide", "caixa_ambos"])])
    grupos = []
    for nome, x in [("par", validos), ("comum", validos[validos.comum])]:
        grupos.append(x.groupby(["regra", "mudanca"]).agg(
            dias=("delta", "size"), P=("P", "sum"), B=("B", "sum"), delta=("delta", "sum"),
            bruto_incremental=("bruto_incremental", "sum"),
            custos_poupados=("custos_poupados", "sum")).reset_index().assign(amostra=nome))
    escrever("atribuicao", pd.concat(grupos), False)
    matriz = pd.DataFrame({k+"_"+v: d.loc[d.comum, v] for k, d in principais.items()
                           for v in ("P", "delta")})
    escrever("matriz", matriz)
    diag = diagnostico(matriz).rename_axis("serie")
    escrever("diagnostico", diag)
    resumo = pd.DataFrame(totais)
    for k, d in principais.items():
        selecao = (resumo.regra.eq(k) & resumo.amostra.eq("comum") & resumo.atraso_min.eq(0)
                   & resumo.custo_centavos.eq(d.custo_centavos.iloc[0]))
        for v in ("P", "delta"):
            for bloco in plano["blocos"]:
                resumo.loc[selecao, f"li95_{v}_b{bloco}"] = diag.at[k+"_"+v, f"li95_dia_b{bloco}"]
    escrever("resumo", resumo, False)
    return principais, resumo
