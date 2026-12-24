"""Diagnósticos de preço impresso e síntese da especificação registrada."""
import numpy as np
import pandas as pd

from .motor import point_cents, STEPS


def complementos(pasta, fonte, plano, dados, diarios):
    if not (fonte / "entradas.csv").is_file():
        return None
    entradas = pd.read_csv(fonte / "entradas.csv", parse_dates=["time"])
    entradas["data"] = entradas.time.dt.normalize()
    entradas["minuto"] = entradas.time.dt.strftime("%H:%M")
    casos = []
    for k, d in diarios.items():
        ativo, _, hora, _, _ = plano["regras"][k]
        f = entradas[(entradas.ativo == ativo) & (entradas.minuto == hora)].set_index("data")
        f = f.join(d[["candidata", "controle", "P", "B", "delta"]], how="inner",
                   validate="one_to_one")
        # O primeiro preço estritamente posterior não assegura preenchimento.
        dif = (f.primeiro_apos - f.abertura_m5).where(f.compativel)
        f["desvio_ticks"] = dif / STEPS[ativo]
        f["desvio_abs_ticks"] = f.desvio_ticks.abs()
        f["P_posterior"] = f.P - f.candidata * dif * point_cents(ativo, None) / 100
        f["B_posterior"] = f.B - f.controle * dif * point_cents(ativo, None) / 100
        f["delta_posterior"] = f.P_posterior - f.B_posterior
        casos.append(f.assign(regra=k))
    x = pd.concat(casos)
    x.to_csv(pasta / "primeiro_negocio.csv")
    z = x.loc[x.delta_posterior.notna() & (x.candidata.ne(0) | x.controle.ne(0))]
    cols = ["P", "B", "delta", "P_posterior", "B_posterior", "delta_posterior"]
    z.groupby(["regra", "fonte"]).agg(
        sinais=("P", "size"), coincide=("desvio_ticks", lambda g: g.eq(0).sum()),
        erro_medio_ticks=("desvio_abs_ticks", "mean"), p95_ticks=("desvio_abs_ticks", lambda g: g.quantile(.95)),
        **{k: (k, "sum") for k in cols}).to_csv(pasta / "latencia.csv")
    v = pd.read_csv(fonte / "vwap_win.csv", parse_dates=["data"]).set_index("data")
    v = v.join(dados["V3"][["A", "C", "candidata"]], how="inner", validate="one_to_one")
    v["erro_ticks"] = ((v.A - v.vwap) / STEPS["WIN"]).where(v.compativel)
    v["erro_abs_ticks"] = v.erro_ticks.abs()
    v["periodo"] = np.where(v.index.year < 2022, "treino", "avaliacao")
    v["troca"] = (v.candidata != np.sign(v.vwap - v.C)).where(v.erro_ticks.notna())
    v.to_csv(pasta / "vwap.csv")
    v.loc[v.erro_ticks.notna()].groupby(["periodo", "fonte"]).agg(
        dias=("A", "size"), mudancas=("troca", "sum"), vies_ticks=("erro_ticks", "mean"),
        erro_abs_medio=("erro_abs_ticks", "mean"), mediana=("erro_abs_ticks", "median"),
        p95=("erro_abs_ticks", lambda g: g.quantile(.95))).to_csv(pasta / "vwap_resumo.csv")
    r = pd.read_csv(fonte / "rolagens.csv", parse_dates=["data"])
    return r.pivot(index="data", columns="ativo", values="rolagem")


def parecer(r, atraso):
    if r.media_P <= 0 or r.media_delta <= 0:
        return "Reprovada"
    if not (r.li95_P_b10 > 0 and r.li95_delta_b10 > 0):
        return "Inconclusiva"
    if atraso.media_P <= 0 or atraso.media_delta <= 0:
        return "Suspensa pelo atraso"
    return "Requer revisão de risco e execução"


def br(x, casas=0):
    return f"{x:,.{casas}f}".translate(str.maketrans(",.", ".,")).replace("-", "−")


def relatorio(pasta, plano, resumo):
    custos = plano["estresse_centavos"]
    custo = resumo.regra.map({k: custos[v[0]] for k, v in plano["regras"].items()})
    comum = resumo.loc[resumo.amostra.eq("comum") & resumo.custo_centavos.eq(custo)]
    atual = comum.loc[comum.atraso_min.eq(0)].set_index("regra")
    tardio = comum.loc[comum.atraso_min.eq(5)].set_index("regra")
    n = int(atual.pregoes.iloc[0])
    linhas = [
        "# Volume no WDO e no WIN",
        "",
        f"Avaliação retrospectiva em **{br(n)} pregões comuns** de janeiro de 2022 a 21 de dezembro de 2026. "
        "Um contrato por livro, custos totais de R$ 21 no WDO e R$ 6 no WIN. "
        "A diferença Δ é o líquido da candidata menos o do controle. Todos os valores monetários estão em reais.",
        "",
        "## Resultado da estratégia e contribuição do volume",
        "",
        "| Regra | Operações / controle | Mudanças | Bruto | Líquido | Controle | Δ | Líquido/dia | Δ/dia | LI líquido/dia | LI Δ/dia | Decisão |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for k, r in atual.iterrows():
        linhas.append(f"| {k} | {br(r.operacoes_P)} / {br(r.operacoes_B)} | {br(r.desacordos)} | "
                      f"{br(r.bruto_P)} | {br(r.P)} | {br(r.B)} | {br(r.delta)} | {br(r.media_P,2)} | "
                      f"{br(r.media_delta,2)} | {br(r.li95_P_b10,2)} | {br(r.li95_delta_b10,2)} | "
                      f"{parecer(r, tardio.loc[k])} |")
    linhas += [
        "", "Os limites inferiores simultâneos de 95% cobrem oito séries na mesma amostra. "
        "O auditor usou 5.000 réplicas em blocos de 10 pregões e semente 20261223. "
        "Os limites com blocos de 5 e 20 estão no [diagnóstico](diagnostico.csv). "
        "A correção não cobre a escolha de hipóteses em estudos anteriores."]
    if atual.P.le(0).all():
        linhas += ["", "**Nenhuma candidata avançou.** Todas perderam dinheiro sob estresse."]
    v2 = atual.loc["V2"]
    poupado = (v2.operacoes_B - v2.operacoes_P) * custos["WDO"] / 100
    linhas += ["", f"Na V2, a diferença de R$ {br(v2.delta)} inclui R$ {br(poupado)} de custos "
               f"poupados e R$ {br(v2.bruto_P-v2.bruto_B)} de contribuição bruta. "
               f"O limite inferior da diferença foi R$ {br(v2.li95_delta_b10,2)} por pregão.",
               "", "## Resultado por ano na amostra comum",
               "", "Cada célula mostra líquido da candidata / diferença para o controle, em reais.",
               "", "| Ano | Pregões | V1 | V2 | V3 | V4 |", "|---|---:|---:|---:|---:|---:|"]
    anual = pd.read_csv(pasta / "anual.csv")
    for ano, grupo in anual.groupby("ano"):
        itens = []
        for k, r in atual.iterrows():
            g = grupo.loc[grupo.regra.eq(k) & grupo.amostra.eq("comum") &
                          grupo.atraso_min.eq(0) & grupo.custo_centavos.eq(r.custo_centavos)].iloc[0]
            itens.append(f"{br(g.P)} / {br(g.delta)}")
        linhas.append(f"| {ano} | {br(g.pregoes)} | " + " | ".join(itens) + " |")
    linhas += [
        "", "## Risco e atraso da entrada", "",
        "| Regra | Equilíbrio/op. | DD M5 | Pior dia | Sem melhor ano | Sem 10 melhores dias | Líquido com atraso | Δ com atraso |",
        "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for k, r in atual.iterrows():
        a = tardio.loc[k]
        linhas.append(f"| {k} | {br(r.equilibrio_P,2)} | {br(r.dd_m5_P)} | {br(r.pior_P)} | "
                      f"{br(r.sem_melhor_ano_P)} | {br(r.sem_10_melhores_P)} | {br(a.P)} | {br(a.delta)} |")
    linhas += [
        "", "O custo entra uma única vez na abertura. O drawdown mede a maior queda desde um pico "
        "na entrada, em cada fechamento M5 e na abertura de saída. O atraso desloca só a entrada em cinco minutos.",
        "", "## O que mudou", ""]
    for k, r in atual.iterrows():
        linhas.append(f"- **{k}** teve {br(r.inverteu)} inversões, {br(r.pulou)} entradas omitidas, "
                      f"{br(r.adicionou)} entradas novas e {br(r.coincidencias)} decisões iguais, incluindo caixa. "
                      f"O saldo foi {'positivo' if r.P > 0 else 'nulo ou negativo'} e o volume "
                      f"{'acrescentou' if r.delta >= 0 else 'retirou'} R$ {br(abs(r.delta))} frente ao controle.")
    linhas += [
        "", "Consulte as [mudanças por data](mudancas.csv) e os [livros](operacoes.csv) na cobertura de cada par. "
        "A coluna comum identifica a interseção da tabela inicial. "
        "O [resumo](resumo.csv) e a [abertura anual](anual.csv) mostram a cobertura de cada par e a comum, "
        "os quatro custos e os dois horários de execução. No diário, P, B e delta estão em reais. "
        "No arquivo de operações, custos e resultados estão em centavos.",
        "", "## Verificações", "",
        "- V1 compara a proporção das barras fechadas fora com a fração ponderada. O volume não localiza os negócios acima ou abaixo da faixa.",
        "- V2 separa [bruto e custos](v2_atribuicao.csv) e compara as [células](v2_celulas.csv) com tercis congelados no treino.",
        "- V3 compara as [âncoras por candle](v3_ancoras.csv) com o perfil histórico.",
        "- V4 mostra [lado e liderança](v4_lider.csv), [dispersão](v4_dispersao.csv), [rolagem](v4_rolagem.csv) e [placebo de ontem](v4_placebo.csv).",
        "- V5 fica pendente por falta de série verificável de agressor e cobertura histórica suficiente.",
        "", "A série contínua @N conserva o ajuste do fornecedor. A [cobertura](cobertura.csv) separa "
        "aquecimento, calendário e faltas. Nem todas as transições de contrato são identificáveis. "
        "Não houve substituição de barras por outra fonte. Os custos são hipóteses e os preços impressos não garantem execução."]
    if (pasta / "latencia.csv").exists():
        linhas += ["", "Há diagnósticos adicionais de [primeiro negócio posterior](latencia.csv) e "
                   "[VWAP por negócio](vwap_resumo.csv) apenas em janelas reconciliadas. "
                   "Os negócios com resolução de segundo têm precisão inferior aos da fita B3 com identificador."]
    (pasta / "conclusao.md").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    print("Relatorio gravado em", pasta / "conclusao.md")
