"""Detalhes de R2, preço impresso após a abertura e síntese da avaliação."""
import numpy as np
import pandas as pd

from .motor import point_cents, STEPS


def _r2(destino, d, calendario):
    dados = d.join(calendario, validate="one_to_one")
    dados.to_csv(destino / "r2_datas.csv")
    linhas = []
    for amostra, usar in [("par", dados.elegivel), ("comum", dados.comum)]:
        x = dados.loc[usar]
        for chave in ["grupo_calendario", "fixing", "fixing_formacao", "rolagem_proxy",
                      "rolagem_fita", "rolagem", "vencimento"]:
            rotulos = x[chave].astype("string").fillna("desconhecida")
            for rotulo, g in x.groupby(rotulos):
                linhas.append(dict(amostra=amostra, criterio=chave, grupo=rotulo,
                                   pregoes=len(g), operacoes_P=g.candidata.ne(0).sum(),
                                   operacoes_B=g.controle.ne(0).sum(), P=g.P.sum(), B=g.B.sum(),
                                   delta=g.delta.sum(), media_P=g.P.mean(), media_delta=g.delta.mean(),
                                   bruto_incremental=g.bruto_incremental.sum(),
                                   custos_poupados=g.custos_poupados.sum()))
    pd.DataFrame(linhas).to_csv(destino / "r2_eventos.csv", index=False)


def _impresso(fita, datas, hhmm):
    indice = datas + pd.Timedelta(hhmm + ":00")
    x = fita.reindex(indice).set_axis(datas)
    # Apenas diagnóstico. Não escolher a disponibilidade do sinal por essa comparação.
    erro = (x.primeiro_apos - x.abertura_m5).where(x.compativel.eq(True))
    return x.fonte, erro


def complementos(destino, principais, calendario, arquivos):
    _r2(destino, principais["R2"], calendario)
    col = ["time", "fonte", "compativel", "primeiro_apos", "abertura_m5"]
    fitas = {a: pd.read_csv(path, usecols=col, parse_dates=["time"]).set_index(
        "time", verify_integrity=True) for a, path in arquivos.items()}
    horarios = {"R1": ("15:00", "15:00"), "R2": ("13:15", "14:15"), "R3": ("12:00", "12:00")}
    linhas = []
    for k, diario in principais.items():
        x = diario.loc[diario.elegivel & (diario.candidata.ne(0) | diario.controle.ne(0))].copy()
        ativo = x.ativo.iloc[0]
        for livro, lado, hhmm in zip(["P", "B"], ["candidata", "controle"], horarios[k]):
            fonte, dif = _impresso(fitas[ativo], x.index, hhmm)
            x["fonte_" + livro] = fonte
            x["erro_ticks_" + livro] = dif / STEPS[ativo]
            x[livro + "_posterior"] = x[livro] - x[lado] * dif * point_cents(ativo, None)/100
        x["comparavel"] = x.P_posterior.notna() & x.B_posterior.notna() & x.fonte_P.eq(x.fonte_B)
        x["delta_posterior"] = (x.P_posterior - x.B_posterior).where(x.comparavel)
        linhas.append(x)
    todos = pd.concat(linhas)
    todos.to_csv(destino / "primeiro_negocio.csv")
    z = todos.loc[todos.comparavel]
    z.groupby(["regra", "fonte_P"]).agg(
        dias=("P","size"), P=("P","sum"), B=("B","sum"), delta=("delta","sum"),
        P_posterior=("P_posterior","sum"), B_posterior=("B_posterior","sum"),
        delta_posterior=("delta_posterior","sum"),
        coincide_P=("erro_ticks_P",lambda y:y.eq(0).sum()),
        coincide_B=("erro_ticks_B",lambda y:y.eq(0).sum())).to_csv(destino / "latencia.csv")


def fmt(x, n=0):
    return f"{x:,.{n}f}".translate(str.maketrans(",.-", ".,−"))


def parecer(r, atraso):
    if min(r.media_P, r.media_delta) <= 0:
        return "Reprovada"
    if not (r.li95_P_b10 > 0 and r.li95_delta_b10 > 0):
        return "Inconclusiva"
    if min(atraso.media_P, atraso.media_delta) <= 0:
        return "Suspensa pelo atraso"
    return "Rever risco e execução"


def relatorio(destino, resumo, plano):
    estresse = {k: plano["estresse_centavos"][r[0]] for k,r in plano["regras"].items()}
    base = {k: plano["custo_centavos"][r[0]][0] for k,r in plano["regras"].items()}

    def quadro(custo, amostra="comum", atraso=0):
        return resumo.loc[resumo.amostra.eq(amostra) & resumo.atraso_min.eq(atraso)
                          & resumo.custo_centavos.eq(resumo.regra.map(custo))].set_index("regra")
    x = quadro(estresse)
    y = quadro(estresse, atraso=5)
    linhas = [
        "# R1 a R3 · Estratégias intradiárias de preço",
        "",
        f"Avaliação retrospectiva em **{fmt(x.pregoes.iloc[0])} pregões comuns**, de janeiro de 2022 a 21/12/2026. "
        "Resultados em reais, com um contrato por livro. O estresse desconta R$ 21 por operação de WDO e R$ 6 de WIN. "
        "A diferença Δ mede o líquido da regra menos o do controle.", "",
        "| Regra | Operações / controle | Bruto | Líquido | Controle | Δ | Líquido/dia | Δ/dia | LI líquido/dia | LI Δ/dia | Decisão |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for k,r in x.iterrows():
        linhas.append(f"| {k} | {fmt(r.operacoes_P)} / {fmt(r.operacoes_B)} | {fmt(r.bruto_P)} | "
                      f"{fmt(r.P)} | {fmt(r.B)} | {fmt(r.delta)} | {fmt(r.media_P,2)} | {fmt(r.media_delta,2)} | "
                      f"{fmt(r.li95_P_b10,2)} | {fmt(r.li95_delta_b10,2)} | {parecer(r,y.loc[k])} |")
    linhas += ["", "O limite inferior (LI) simultâneo de 95% usa as seis séries desta rodada, "
               "5.000 reamostragens conjuntas em blocos de 10 pregões e semente 20261223. "
               "Os blocos de 5 e 20 estão no [diagnóstico](diagnostico.csv). "
               "A correção não cobre escolhas anteriores do projeto.", "",
               "## O que mudou na amostra comum", ""]
    r = x.loc["R1"]
    linhas += [f"- **R1, WDO das 15h às 16h.** Seguir o deslocamento de 14h a 15h com concentração K até 30% "
               f"retirou {fmt(r.pulou)} operações. O efeito bruto foi de R$ {fmt(r.bruto_incremental)} "
               f"e a economia de custos foi de R$ {fmt(r.custos_poupados)}.",
               f"- **R2, WDO das 13h15 às 13h45.** A reversão comparada ao horário das 14h15 às 14h45 "
               f"teve {fmt(x.loc['R2','desacordos'])} decisões de lado ou participação diferentes. "
               f"Em mais {fmt(x.loc['R2','mesmo_lado_em_horas_distintas'])} dias, os livros operaram no mesmo sentido "
               "em horários diferentes. A espera de cinco minutos preservou o sinal. "
               "O [diagnóstico mensal](r2_eventos.csv) separa datas contratuais e identificação do vencimento. "
               "Use um critério por vez. O calendário não identifica a causa da diferença.",
               f"- **R3, WIN das 12h às 12h30.** A reversão do resíduo em relação ao WSP, comparada à do WIN isolado, "
               f"adicionou {fmt(x.loc['R3','adicionou'])} entradas, suprimiu {fmt(x.loc['R3','pulou'])} "
               f"e inverteu {fmt(x.loc['R3','inverteu'])}. O WSP foi somente referência.", "",
               "## Risco da candidata e efeito de um M5 de atraso", "",
               "| Regra | Equilíbrio/op. | DD M5 | Pior dia | Sem melhor ano | Sem 10 melhores dias | Base | Base atrasada | Estresse atrasado | Δ atrasada no estresse |",
               "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    b, b5 = quadro(base), quadro(base, atraso=5)
    for k,r in x.iterrows():
        linhas.append(f"| {k} | {fmt(r.equilibrio_P,2)} | {fmt(r.dd_m5_P)} | {fmt(r.pior_P)} | "
                      f"{fmt(r.sem_melhor_ano_P)} | {fmt(r.sem_10_melhores_P)} | {fmt(b.loc[k,'P'])} | "
                      f"{fmt(b5.loc[k,'P'])} | {fmt(y.loc[k,'P'])} | {fmt(y.loc[k,'delta'])} |")
    linhas += ["", "A base usa R$ 11 por WDO e R$ 2 por WIN. A saída é sempre na abertura programada. "
               "O drawdown mede a queda desde o pico com o custo na entrada e marcação nos fechamentos M5 e na saída.", "",
               "## Líquido / diferença frente ao controle por ano", "",
               "| Ano | Pregões | R1 | R2 | R3 |", "|---|---:|---:|---:|---:|"]
    a = pd.read_csv(destino/"anual.csv")
    a = a[a.amostra.eq("comum") & a.custo_centavos.eq(a.regra.map(estresse)) & a.atraso_min.eq(0)]
    for ano,g in a.groupby("ano"):
        vals = [fmt(r.P) + " / " + fmt(r.delta) for r in g.sort_values("regra").itertuples()]
        linhas.append(f"| {ano} | {fmt(g.pregoes.iloc[0])} | " + " | ".join(vals) + " |")
    linhas += ["", "## Cobertura própria de cada comparação sob estresse", "",
               "| Regra | Pregões | Operações / controle | Líquido | Controle | Δ | DD M5 |",
               "|---|---:|---:|---:|---:|---:|---:|"]
    for k,r in quadro(estresse, "par").iterrows():
        linhas.append(f"| {k} | {fmt(r.pregoes)} | {fmt(r.operacoes_P)} / {fmt(r.operacoes_B)} | "
                      f"{fmt(r.P)} | {fmt(r.B)} | {fmt(r.delta)} | {fmt(r.dd_m5_P)} |")
    linhas += ["", "Os [dias de mudança](mudancas.csv) e os [eventos da R2](r2_datas.csv) trazem a coluna comum "
               "para distinguir as amostras. O [resumo](resumo.csv), os [anos](anual.csv), as [curvas](curvas.csv) "
               "e o [diário](diario.csv) incluem os custos adicionais e o atraso. Os resultados do [livro de operações](operacoes.csv) "
               "estão em centavos. A [cobertura](cobertura.csv) distingue faltas e aquecimento de caixa deliberado.", "",
               "Custos hipotéticos, séries contínuas do provedor, datas estudadas anteriormente e cobertura parcial de negócios "
               "limitam a extrapolação. A [comparação com a primeira impressão posterior](latencia.csv) é descritiva "
               "e exige compatibilidade de OHLC e quantidade com o candle de entrada. Não garante execução."]
    (destino/"conclusao.md").write_text("\n".join(linhas)+"\n", encoding="utf-8")
