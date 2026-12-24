"""Atribuição retrospectiva do filtro de contratos à H24, sem novas entradas."""

import argparse
import hashlib
import json
import platform
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow

from .auditoria import archive, diagnostico, digest, read_json
from .fabrica import signal_grid
from .lotes import Lotes, M5
from .motor import point_cents


H24 = Path("resultados/fabrica/h24_wdo_m120")
PLANO = Path("planos/wdo_tempos.json")


def reproduzir(precos, pasta=H24):
    """Confere o arquivo e reexecuta somente as escolhas já feitas na H24."""
    plano = read_json(pasta / "plano.json")
    origem = read_json(pasta / "origem.json")
    motor = Lotes(precos, "WDO")
    if plano != dict(read_json(PLANO), minutos=120):
        raise ValueError("A rodada precisa corresponder a wdo_tempos em 120 minutos.")
    if digest(motor.bars) != origem["dados_sha256"]:
        raise ValueError("O OHLC do WDO não coincide com o da H24.")
    _, _, (anual, livro, _, resumo) = archive(pasta)
    anual = anual[anual.estrategia == "impulso"]
    resumo = resumo[resumo.estrategia == "impulso"]
    fixos = anual[anual.extra == 0].set_index("ano").parametros.map(json.loads)
    original = livro[livro.estrategia == "impulso"].drop(columns=["estrategia", "limite"])
    # A H24 operava na próxima abertura observada, inclusive após lacuna.
    # O evento é a barra anterior no índice original e pode não ser entrada - 5 min.
    registros = []
    for ano, escolha in fixos.items():
        restrito = dict(plano, estrategias={"impulso": {"window": [escolha["window"]]}})
        _, sinais = next(signal_grid(motor, restrito, "impulso"))
        r = motor.run(sinais, escolha["stop"], escolha["target"], limit=1)
        registros.append(r.trades.loc[r.trades.entrada.dt.year == ano])
    replicado = pd.concat(registros, ignore_index=True)
    pd.testing.assert_frame_equal(replicado, original.reset_index(drop=True),
                                  check_dtype=False, check_exact=True)
    sinal = motor.index.take(motor.index.get_indexer(replicado.entrada) - 1)
    if not sinal.normalize().equals(pd.DatetimeIndex(replicado.entrada).normalize()):
        raise ValueError("Sinal fora do pregão de entrada.")
    replicado["sinal"] = sinal
    replicado["disponivel"] = sinal + M5
    replicado["inicio_bloco"] = sinal - 23 * M5
    return replicado, fixos.to_dict(), anual, resumo


def cobertura(volume, calendario):
    """Quatro blocos de 24 M5 por data. Falta, zero ou erro invalidam o total."""
    for indice in (volume.index, calendario):
        if (not isinstance(indice, pd.DatetimeIndex) or indice.tz or indice.hasnans
                or not indice.is_unique or not indice.is_monotonic_increasing):
            raise ValueError("Use índices locais em ordem, sem duplicatas.")
    if not calendario.equals(calendario.normalize()) or not volume.index.equals(volume.index.floor("5min")):
        raise ValueError("Grade de horários inválida.")
    blocos = []
    for hora in (9, 11, 13, 15):
        inicio = calendario + pd.Timedelta(hours=hora)
        indice = inicio.repeat(24) + np.tile(np.arange(24), len(inicio)) * M5
        v = volume.reindex(indice).to_numpy(dtype=float, na_value=np.nan).reshape(-1, 24)
        validos = (v > 0) & np.isfinite(v)
        soma = pd.Series(np.where(validos.all(axis=1), v.sum(axis=1), np.nan), index=inicio)
        n = soma.shift(1).rolling(60, min_periods=0).count()
        mediana = soma.shift(1).rolling(60, min_periods=40).median()
        mediana.iloc[:60] = np.nan
        estado = np.select([np.arange(len(inicio)) < 60, soma.isna(), mediana.isna()],
                           ["aquecimento", "bloco_incompleto", "historico_insuficiente"], "ok")
        blocos.append(pd.DataFrame(dict(sinal=inicio + 23*M5, barras_validas=validos.sum(axis=1),
                                       contratos=soma.to_numpy(), referencias=n.to_numpy(dtype=int),
                                       mediana=mediana.to_numpy(), razao=(soma / mediana).to_numpy(),
                                       estado=estado)))
    return pd.concat(blocos).sort_values("sinal").reset_index(drop=True)


def classificar(livro, blocos):
    eventos = livro.merge(blocos, on="sinal", how="left", validate="one_to_one")
    eventos["estado"] = eventos.estado.fillna("fora_calendario")
    eventos["decisao"] = np.select([eventos.estado != "ok", eventos.razao >= 1],
                                    ["indisponivel", "conservar"], "remover")
    return eventos


def fluxo_m5(precos, livro, centavos):
    """Marca cada contrato até sua saída original. Custo debitado uma única vez."""
    fluxo = np.zeros(len(precos), dtype=np.int64)
    fechamentos = precos.close.to_numpy()
    for r in livro.itertuples():
        a, b = precos.index.get_indexer([r.entrada, r.saida])
        if a < 0 or b < a:
            raise ValueError("Execução fora da fonte de preços.")
        marcas = np.r_[r.preco_entrada, fechamentos[a:b], r.preco_saida]
        ganhos = np.diff(marcas) * r.lado * point_cents("WDO", None)
        if ganhos.sum() != 100 * r.bruto:
            raise ValueError("Bruto divergente na marcação M5.")
        fluxo[a:b+1] += ganhos.astype(np.int64)
        fluxo[a] -= centavos
    return pd.Series(fluxo, index=precos.index)


def _dd(fluxo):
    saldo = fluxo.cumsum()
    return (saldo.cummax().clip(lower=0) - saldo).max() / 100


def _cortes(tabela):
    yield "Total", tabela
    yield from tabela.groupby(tabela.index.year)


def conferir_curvas(precos, livro, anual, resumo):
    for r in resumo.itertuples():
        fluxo = fluxo_m5(precos, livro, round(r.custo_total * 100))
        anos = anual[anual.extra == r.extra].set_index("ano")
        for ano, parte in _cortes(fluxo):
            ref = r if ano == "Total" else anos.loc[ano]
            if parte.sum() != ref.liquido * 100 or _dd(parte) != ref.drawdown:
                raise ValueError(f"Curva M5 não reconciliada em {ano}, custo {r.custo_total}.")


def atribuir(precos, eventos, calendario, centavos):
    """Um dia com evento indisponível fica ausente em ambos os livros comparáveis."""
    dias = eventos.entrada.dt.normalize()
    remover = eventos.decisao == "remover"
    indisponivel = eventos.decisao == "indisponivel"
    validos = calendario.intersection(precos.index.normalize().unique()).difference(dias[indisponivel])
    f = precos.loc[precos.index.normalize().isin(validos)]
    orig = eventos.loc[dias.isin(validos)]
    mantidos = orig[orig.decisao == "conservar"]
    controle = fluxo_m5(f, orig, centavos)
    filtrado = fluxo_m5(f, mantidos, centavos)
    diario = pd.DataFrame(index=calendario.rename("data"))
    diario["disponivel"] = diario.index.isin(validos)
    diario["operacoes"] = dias.value_counts().reindex(calendario, fill_value=0)
    diario["indisponiveis"] = dias[indisponivel].value_counts().reindex(calendario, fill_value=0)
    diario["removidas"] = dias[remover].value_counts().reindex(validos, fill_value=0)
    diario["bruto_evitado"] = -eventos.bruto[remover].groupby(dias).sum().reindex(validos, fill_value=0)
    diario["custo_poupado"] = diario.removidas * centavos / 100
    diario["B"] = controle.groupby(f.index.normalize()).sum() / 100
    diario["P"] = filtrado.groupby(f.index.normalize()).sum() / 100
    diario["delta"] = diario.P - diario.B
    teste = diario.loc[validos]
    if not np.array_equal(teste.delta, teste.bruto_evitado + teste.custo_poupado):
        raise ValueError("O ganho incremental precisa ser o oposto do líquido removido.")
    linhas = []
    for ano, quadro in _cortes(teste):
        ind = f.index.normalize().isin(quadro.index)
        n = int(quadro.operacoes.sum())
        retiradas = int(quadro.removidas.sum())
        bruto = quadro.P.sum() + (n - retiradas) * centavos / 100
        linhas.append(dict(ano=ano, custo_centavos=centavos, pregoes=len(quadro),
                           dias_alterados=int((quadro.removidas > 0).sum()),
                           originais=n, conservadas=n-retiradas, removidas=retiradas,
                           bruto_evitado=quadro.bruto_evitado.sum(),
                           custo_poupado=quadro.custo_poupado.sum(),
                           bruto_P=bruto, bruto_B=bruto-quadro.bruto_evitado.sum(),
                           custo_equilibrio_P=bruto/(n-retiradas) if n > retiradas else np.nan,
                           B=quadro.B.sum(), P=quadro.P.sum(), delta=quadro.delta.sum(),
                           media_P=quadro.P.mean(), media_delta=quadro.delta.mean(),
                           dd_m5_B=_dd(controle[ind]), dd_m5_P=_dd(filtrado[ind])))
    return diario.assign(custo_centavos=centavos).reset_index(), pd.DataFrame(linhas)


def _texto(operacoes, resultados, limites, origem):
    t = resultados[(resultados.ano == "Total") & (resultados.custo_centavos == 2100)].iloc[0]
    saldo = "positivo" if t.P > 0 else "não positivo"
    incremento = "positivo" if t.delta > 0 else "não positivo"
    total = len(operacoes)
    atrasadas = int((operacoes.entrada != operacoes.disponivel).sum())
    texto = [
        "# H34 · WDO M120 · atribuição retrospectiva à H24",
        f"Reproduzimos as {total} operações de impulso com os parâmetros anuais arquivados. "
        "Conferimos o hash dos preços, cada campo do livro, os líquidos e os drawdowns M5 "
        "anuais e totais nos quatro custos. Só depois aplicamos o filtro de contratos.",
        "Para cada entrada executada, somamos os 24 M5 do bloco de sinal, com início às "
        "9h, 11h, 13h ou 15h de São Paulo. Conservamos a entrada quando o total atingiu a "
        "mediana do mesmo bloco nos 60 pregões anteriores, com pelo menos 40 totais válidos. "
        "A coluna sinal identifica a abertura do último M5 do bloco. A coluna disponivel "
        "registra seu término. As entradas conservadas mantêm o lado, os preços, os horários "
        "e os custos originais. Nenhum sinal substitui uma entrada removida.",
        "A [origem](origem.json) preserva o índice de preços para a conferência da H24. "
        "O calendário independente exclui da atribuição as datas com barras fora de pregão "
        f"({', '.join(origem['fora_calendario']) or 'nenhuma'}) e identifica os pregões "
        f"sem barras ({', '.join(origem['sem_barras']) or 'nenhum'}). "
        "Essas faltas ocupam suas posições na janela de 60 pregões.",
        f"**Resultado sob estresse** — Em {t.pregoes} pregões comparáveis, {t.originais} "
        f"operações entraram na comparação e {t.conservadas} foram conservadas. "
        f"O filtro retirou {t.removidas} em {t.dias_alterados} pregões. "
        f"O saldo filtrado foi {saldo} e o incremento foi {incremento}. "
        "O bruto evitado é o oposto do bruto das entradas removidas. Um valor negativo "
        "indica perda de ganho bruto.",
        "| Período | Custo por operação (R$) | Original | Filtrado | Bruto evitado | Custo poupado | Δ | DD M5 original | DD M5 filtrado |\n"
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|\n" +
        "\n".join(f"| {r.ano} | {r.custo_centavos/100:g} | {r.B:g} | {r.P:g} | "
                  f"{r.bruto_evitado:g} | {r.custo_poupado:g} | {r.delta:g} | "
                  f"{r.dd_m5_B:g} | {r.dd_m5_P:g} |" for r in resultados.itertuples()),
        "Valores em reais. DD M5 é a maior queda desde o pico da curva marcada a cada "
        "fechamento M5, com o custo completo debitado na entrada. O ano de 2026 termina "
        "em 21/12. Em [diario.csv](diario.csv), B é o líquido original, P o filtrado e "
        "delta é P menos B. [Mudanças por data](mudancas.csv) e [decisões](decisoes.csv).",
    ]
    if not limites.empty:
        li = limites.set_index("serie").li95_dia_b10
        texto.append(f"A R$ 21, o líquido médio filtrado foi R$ {t.media_P:.2f} por pregão "
                     f"e a diferença média foi R$ {t.media_delta:.2f}. Os limites inferiores "
                     f"de 95% em blocos de 10 foram R$ {li.P:.2f} e R$ {li.delta:.2f}, "
                     "respectivamente. O ajuste se restringe às duas colunas deste complemento "
                     "e não cobre a seleção histórica da H24.")
    texto.append(f"**Limitações** — {total-t.originais} operações fora da comparação. "
                 "Se uma entrada carece de volume válido, o dia inteiro fica ausente em "
                 "ambos os livros comparáveis. Mantivemos o motor legado, que usa a abertura "
                 f"seguinte observada ({atrasadas} entradas após lacuna) e pode zerar no "
                 "último fechamento observado. A série contínua e os custos hipotéticos "
                 "limitam a extrapolação. A análise não avalia uma política que reocupe "
                 "vagas nem participa da seleção V1–V4. Não há promoção operacional.")
    return "\n\n".join(texto) + "\n"


def executar(destino):
    from .volume import carregar, calendario

    parcial = destino.with_name(destino.name + ".part")
    if destino.exists() or parcial.exists():
        raise FileExistsError(f"Use uma pasta nova, sem rodada ou .part anterior em {destino}.")
    precos, volume, fonte = carregar("WDO")
    livro, escolhas, anual, resumo = reproduzir(precos)
    teste = precos.loc[precos.index.year >= min(escolhas)]
    conferir_curvas(teste, livro, anual, resumo)
    if not volume.index.equals(precos.index):
        raise ValueError("O índice do volume deve coincidir com o OHLC.")
    dias = calendario()
    blocos = cobertura(volume, dias)
    eventos = classificar(livro, blocos)
    custos = [round(x*100) for x in resumo.custo_total]
    aval = dias[dias.year >= min(escolhas)]
    tabelas = [atribuir(teste, eventos, aval, custo) for custo in custos]
    diario, resultados = (pd.concat(x, ignore_index=True) for x in zip(*tabelas))
    estresse = diario.loc[diario.custo_centavos == 2100].set_index("data")
    matriz = estresse.loc[estresse.disponivel, ["P", "delta"]]
    limites = (diagnostico(matriz).rename_axis("serie").reset_index() if len(matriz) >= 20
               else pd.DataFrame(columns=["serie", "li95_dia_b10"]))
    operacoes = eventos.copy()
    operacoes["comparavel"] = operacoes.entrada.dt.normalize().map(estresse.disponivel).eq(True)
    for custo in custos:
        original = (operacoes.bruto * 100 - custo).where(operacoes.comparavel)
        filtrado = original.mask(operacoes.decisao.eq("remover") & operacoes.comparavel, 0)
        operacoes[f"B_{custo}_centavos"] = original
        operacoes[f"P_{custo}_centavos"] = filtrado
        operacoes[f"delta_{custo}_centavos"] = filtrado - original

    plano = dict(estudo="H34, atribuição retrospectiva ao impulso WDO M120 da H24",
                 referencia=str(H24), grade=read_json(H24/"plano.json"), escolhas=escolhas,
                 razao_minima=1, janela=60, minimo=40, barras=24, custos_centavos=custos,
                 estresse_centavos=2100, substituicoes=False, fuso="America/Sao_Paulo",
                 comando="python -m barras.atribuicao_volume --salvar " + destino.as_posix())
    arquivos = [*sorted(H24.glob("*.csv")), H24/"plano.json", H24/"origem.json",
                PLANO, *sorted(Path(__file__).parent.glob("*.py"))]
    observados = precos.index.normalize().unique()
    origem = dict(python=platform.python_version(), pandas=pd.__version__,
                  numpy=np.__version__, pyarrow=pyarrow.__version__, fonte=fonte,
                  fora_calendario=observados.difference(dias).strftime("%d/%m/%Y").tolist(),
                  sem_barras=dias.difference(observados).strftime("%d/%m/%Y").tolist(),
                  unidade="contratos por intervalo M5", ohlc_sha256=digest(precos),
                  volume_sha256=digest(volume), calendario_sha256=digest(dias.to_series()),
                  sha256={str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in arquivos})
    decisoes = eventos[["inicio_bloco", "sinal", "disponivel", "entrada", "lado",
                        "barras_validas", "contratos", "referencias", "mediana", "razao",
                        "estado", "decisao"]]
    tabelas_csv = dict(cobertura=blocos, decisoes=decisoes,
                       operacoes=operacoes, diario=diario, resumo=resultados, diagnostico=limites,
                       mudancas=estresse.loc[estresse.removidas > 0].reset_index())
    parcial.mkdir(parents=True, exist_ok=False)
    for nome, dados in (("origem", origem), ("plano", plano)):
        (parcial / f"{nome}.json").write_text(json.dumps(dados, ensure_ascii=False,
            indent=2, default=str) + "\n", encoding="utf-8")
    for nome, tabela in tabelas_csv.items():
        tabela.to_csv(parcial / f"{nome}.csv", encoding="utf-8-sig", index=False)
    (parcial / "conclusao.md").write_text(_texto(operacoes, resultados, limites, origem), encoding="utf-8")
    parcial.rename(destino)
    return resultados


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--salvar", type=Path, required=True, help="Pasta inédita da atribuição")
    print(executar(cli.parse_args().salvar).to_string(index=False))
