# Pesquisa em lote no WIN e no WDO

O plano descreve o teste. A função de cada estratégia gera eventos de entrada. O motor controla os contratos e a avaliação escolhe parâmetros usando somente os anos anteriores. Cada execução fica numa pasta própria.

## Rodar uma hipótese

1. Consulte `historico/README.md` e confira os parâmetros e as regras de execução já testadas.
2. Copie [win_m5.json](win_m5.json) ou [win_m5_curto.json](win_m5_curto.json). Para testar uma ideia isoladamente, mantenha só a família desejada em `estrategias`. Fixe datas, horários, limites, custos e critério de avaliação antes de rodar.
3. Confira o tamanho da busca com `--listar`. Rode na raiz do projeto com o acervo local ou com `--arquivo caminho/da/serie.csv`. O [formato da fonte](../README.md#rodar-com-o-acervo-local) exige OHLC do ativo em M5 e horários de abertura.

```powershell
python -m barras.fabrica planos/win_m5.json --listar
python -m barras.fabrica planos/win_m5.json
python -m barras.fabrica planos/win_m5_curto.json --salvar resultados/fabrica/curto_01
```

O programa lê os preços uma vez por ativo em cada plano. Para cada combinação de sinal e teto, reaproveita os eventos ao variar stop e alvo. Uma simulação causal por combinação alimenta todos os cortes anuais e os cenários de custo.

## Minidólar

O campo `ativo` aceita `WIN` ou `WDO`. Se omitido, conserva o WIN dos planos antigos. As distâncias são pontos nativos do contrato. No WDO o passo é 0,5 ponto, valendo R$ 5 por contrato, conforme as [especificações da B3](https://www.b3.com.br/pt_br/produtos-e-servicos/negociacao/moedas/futuro-mini-de-taxa-de-cambio-de-reais-por-dolar-comercial.htm). O cenário base de R$ 11 por negócio completo assume R$ 1 de taxas e dois passos de slippage no total. O motor desconta tudo na entrada. Os três estresses elevam o custo total a R$ 16, 21 e 26. São hipóteses de pesquisa.

| Plano WDO | Stop | Alvo | Configurações |
|---|---|---|---:|
| [Longo](wdo_m5.json) | 7,5 e 15 | 25 e 45 | 588 |
| [Curto](wdo_m5_curto.json) | 4 e 7,5 | 6, 10 e 15 | 882 |
| [Abertura](wdo_m5_abertura.json) | 7,5, 15 e 25 | 15, 30 e 50 | 216 |
| [Intermercado](wdo_m5_intermercado.json) | 10, 20 e 30 | 20, 40 e 60 | 252 |

Os dois primeiros planos usam as mesmas famílias e horários de WIN e limites de 1, 5 ou livre. Abertura e intermercado geram no máximo uma entrada por pregão. Abertura usa N de 3, 6, 12 ou 24 barras a partir das 09h e permite sinais até 16h55. Intermercado usa 6, 12, 24 ou 48 barras e negocia apenas WDO. O WIN é uma segunda fonte de referência, substituível com `--referencia-win arquivo.csv`. Cada janela deve estar completa. Para o filtro de força, o deslocamento absoluto da abertura ao fechamento deve atingir metade da amplitude da janela.

```powershell
python -m barras.fabrica planos/wdo_m5_intermercado.json
python planos/triagem.py resultados/fabrica/h16_wdo_amplo resultados/fabrica/h17_wdo_curto resultados/fabrica/h18_wdo_abertura resultados/fabrica/h19_wdo_intermercado --custo 21
```

## Outros tempos gráficos

O campo opcional `minutos` usa 5 por padrão. `--minutos` substitui esse valor e grava a escolha no plano executado. A fonte continua sendo M5. Um bloco completo de 60 minutos desde as 09h usa as barras das 09h às 09h55. O sinal aparece na linha das 09h55, só é conhecido às 10h e pode ser executado na abertura das 10h. Falta de uma barra invalida o bloco. As janelas não atravessam a noite na agregação. Indicadores de N blocos podem usar blocos completos de pregões anteriores. As regras de sessão originalmente definidas em M5 recusam a troca de relógio.

```powershell
foreach ($m in 10,15,30,60,120) {
    python -m barras.fabrica planos/wdo_tempos.json --minutos $m
}
foreach ($m in 15,30) {
    python -m barras.fabrica planos/wdo_fluxo.json --minutos $m
}
```

Os planos [tempos](wdo_tempos.json) e [viés horário](wdo_fluxo.json) usam 100 operações mínimas em treino e um contrato por regra. A última barra M5 do bloco deve começar das 09h às 16h55. As quatro regras antigas de preço podem voltar a entrar após uma saída. As regras novas retêm apenas o primeiro evento do dia. A validação secundária em M1 é restrita à amostra compatível e não muda a seleção da fábrica.

## Comparar rodadas concluídas

Use a [triagem](triagem.py) com uma ou mais pastas. Ela exige lucro em cada ano de teste no custo base e lucro positivo no agregado ao custo total indicado. O padrão é R$ 6 por operação. O preço sob estresse precisa constar nos cenários já calculados. O CSV opcional inclui também as reprovações e os anos em caixa. O comando lê `plano.json`, `resumo.csv` e `anual.csv`. Mostra os anos com operações, o custo de equilíbrio, a folga por operação no estresse, o saldo sem o melhor ano de estresse e o resultado no maior custo do plano. Ajuste os nomes para as pastas das suas rodadas.

```powershell
python planos/triagem.py resultados/fabrica/h14_amplo resultados/fabrica/h15_curto --custo 6 --salvar resultados/fabrica/comparacao.csv
```

Confira se o período, a execução e o custo base são comparáveis antes de interpretar as linhas em conjunto. Vários tetos podem reproduzir exatamente os mesmos negócios, por exemplo na estratégia de gap. A triagem serve para escolher o que investigar prospectivamente.

## Auditoria retrospectiva

O [auditor](../auditar_fabrica.py) usa uma política por família, plano, ativo, relógio e teto. Os parâmetros anuais variam dentro de cada política. Por padrão ele confere os cinco CSVs do piloto `h14_win_m5` contra o subconjunto de `h14_amplo` antes de excluir a repetição. Cada cenário inclui todos os dias registrados, mesmo em caixa. Uma data ausente em uma curva interrompe a comparação. Ausências comuns a todas as fontes exigem um calendário independente.

| Arquivo | Como interpretar |
|---|---|
| `metodo.json` | Planos, versões, fontes, assinaturas, semente e universo carregado. |
| `diagnostico.csv`, `diario.csv` | Políticas arquivadas e matriz de pregões a custo total de R$ 6 no WIN ou R$ 21 no WDO. O slippage embutido é cobrado uma vez. |
| `cobertura_m5.csv` | Com `--m5`, primeira e última observação e intervalos vazios entre elas, inclusive na referência WIN. Feriados e leilões exigem conferência à parte. |
| `efeitos.csv` | Com `--reexecutar`, operações criadas, eliminadas ou alteradas por instante de entrada, líquido e DD M5 por política, ano e custo. As colunas `delta_liquido` e `delta_dd` usam a etapa indicada em `comparador`. As colunas `vs_legado` e `dd_vs_legado` usam a versão original. |
| `diagnostico_execucao.csv`, `trimestres.csv`, `diario_*` | Comparações sob estresse, saldos trimestrais e matrizes diárias das duas trajetórias. Cada versão constitui um diagnóstico separado. |

O replay verifica a grade de treino, os livros e o DD original. `congelada` mantém as escolhas anuais antigas. `refeita` reaplica a seleção expansiva com as regras de execução de cada etapa. O cenário `extremos` acumula máximas e mínimas desde 09h nos M5 originais e exige caminho completo em `varre_canal` e `exaustao_dia`. A etapa `expiracao` exige a abertura exatamente cinco minutos após o início do M5 do sinal. Em `estresse`, os gaps observados têm prioridade e o stop ainda precede o alvo por lote. A partir dela, `maxima` e `minima` simulam separadamente a ordem dos extremos para todos os lotes. A vaga continua ocupada no instante da abertura que encerra a posição.

O limite inferior simultâneo `li95_dia_b10` usa 5.000 reamostragens de blocos circulares conjuntos de 10 pregões, semente 20261223. Subtrai-se da média observada o percentil 95 do máximo das médias centradas e padronizadas, multiplicado pelo erro bootstrap fixo da política. Valores vazios ou não positivos são insuficientes pelo critério. Os blocos de 5 e 20 dias são sensibilidades. O cálculo é condicional às curvas produzidas, sem reotimização em cada réplica. Escolhas manuais, carteiras e mudanças de regime permanecem fora desse ajuste.

### Zeragem e lacunas

O replay mantém o último fechamento observado para isolar as mudanças. Essa convenção só serve para análise retrospectiva. Quando houver um calendário independente, informe a abertura do M5 cujo fechamento deve zerar a posição em cada data. Para a API abaixo, `bars` e `events` compartilham o índice M5 e `zeragens` contém um timestamp local por pregão.

```python
from barras.lotes import ExecucaoIndeterminada, Lotes

motor = Lotes(bars, "WIN", trajectory="maxima", liquidation=zeragens)
try:
    resultado = motor.run(events, stop=200, target=1100, limit=1)
except ExecucaoIndeterminada as falha:
    print(falha.expected, falha.partial.curve.tail(1), falha.positions)
    raise
```

Uma lacuna com posição aberta interrompe o cálculo e preserva o livro fechado, a marcação e os lotes pendentes. As recusas por expiração aparecem em `curve.expirados`, separadas das recusas por lotação. O modo padrão de `Lotes` e da fábrica continua reproduzindo o legado descrito a seguir.

## Como ler os resultados

| Arquivo na pasta de execução | Pergunta que responde |
|---|---|
| `resumo.csv` | Qual foi o líquido, a média por operação, o drawdown, o pico bruto e a regularidade por estratégia, teto e custo nos anos de teste? |
| `anual.csv` | Quais parâmetros foram escolhidos, quanto renderam e em que anos o modelo ficou em caixa? Parâmetros em branco indicam caixa. |
| `treino.csv` | Quais alternativas foram examinadas até a véspera de cada ano? Veja `elegivel`, `escolhida` e a data final. |
| `diario.csv` | Como evoluíram o acumulado, a exposição máxima e as recusas por lotação em cada pregão? |
| `operacoes.csv` | Quais entradas, saídas, motivos e preços formaram o resultado de teste ao custo base? Cada operação aparece uma única vez por estratégia e teto. |
| `plano.json`, `origem.json` | Qual plano foi executado, qual foi o período observado e quais são as assinaturas dos preços e do código? |

Filtre primeiro uma estratégia, um limite e um custo. `livre` significa ausência de teto. `anos_ativos` conta anos com parâmetros escolhidos, mesmo se não houve sinais no ano. Zero com todos os anos em caixa significa ausência de teste negociado. Consulte o treino para distinguir prejuízo, amostra pequena e razão indefinida. Se a pasta terminar em `.part`, a gravação está incompleta. A fábrica recusa sobrescrever qualquer rodada.

## Seleção e risco

- O período inclui as duas datas do plano. Os indicadores começam no primeiro preço carregado e continuam entre pregões, salvo as referências próprias da sessão. Os planos usam 2019 a 2021 no primeiro treino. Para testar 2023, o treino já inclui 2022. A janela cresce até o ano anterior ao teste. Cada escolha vale pelo ano inteiro ou até `fim`.
- Em cada família e teto, exige-se `min_operacoes` no treino acumulado, líquido positivo e drawdown positivo. As grades longas e curtas usam 200 operações, a de abertura 150 e a de intermercado 100. Ganha o maior líquido dividido pelo drawdown máximo, sem arredondar. Em empate, vence o maior líquido e depois o primeiro JSON dos parâmetros em ordem alfabética com chaves ordenadas. Sem elegíveis, o ano fica em caixa.
- O pico começa em zero. O drawdown usa o resultado marcado a mercado em cada fechamento de cinco minutos. Reinicia em cada linha anual e continua entre anos no agregado, inclusive quando muda a regra. O risco entre fechamentos pode ser maior.
- O custo base é R$ 2 no WIN e R$ 11 no WDO por operação completa, debitado na entrada. `extras` soma reais por operação, com até dois decimais. A lista vazia conserva apenas a base. O estresse mantém os parâmetros e negócios escolhidos no custo base.

## Execução e posições simultâneas

Cada evento abre um contrato independente, com seu próprio stop e alvo. O horário pertence à abertura da barra do sinal. Os exemplos usam 10h, 11h, 16h e 17h, com último sinal às 17h45. O filtro de horário é aplicado depois do cálculo dos indicadores. Posições seguem abertas fora dessas janelas até sair. Nenhum sinal da última barra passa ao dia seguinte.

- `abertura` executa na próxima barra disponível do dia. O stop dispara no toque, inclusive na barra de entrada. Se uma posição aberta atravessar o stop por gap adverso, sai ao preço pior da abertura. A vaga de uma posição encerrada durante a barra só fica disponível na próxima abertura.
- `fechamento` reproduz a convenção do notebook. Entra no fechamento após as saídas da barra. O stop exige ultrapassagem e a primeira verificação ocorre na barra seguinte.
- O alvo exige um passo de folga, 5 pontos no WIN ou 0,5 no WDO, e executa no nível previsto. Se ambos os níveis forem atingidos, o stop prevalece. As posições restantes saem no último fechamento disponível. A simulação mantém sessões incompletas. O fim observado de uma sessão truncada pode não ser conhecido ao vivo.
- `limites` define cenários separados. Uma compra e uma venda ocupam duas vagas. Na lotação, o motor descarta o sinal sem fila nem custo. `null` libera o teto. O pico inclui entradas que saíram na própria barra. O limite vale por simulação individual. Uma carteira conjunta precisaria de controle compartilhado de exposição.

## Catálogo de sinais

Em todas as linhas, N é `window`. Os sinais de venda usam a regra oposta à compra.

| Família | Evento de entrada |
|---|---|
| `pattern_rsi` | Alta com RSI de Wilder ≥ `upper` compra. Queda ou estabilidade com RSI ≤ `lower` vende. Aquecimento com zeros conforme o notebook. |
| `rompimento` | Cada fechamento acima da maior máxima das N barras anteriores compra. O Donchian individual do projeto mantém uma posição até inverter. |
| `reversao` | Primeiro fechamento na banda inferior ou abaixo dela compra. Bandas de média ± `z` desvios populacionais dos N fechamentos, incluindo o atual. |
| `cruzamento` | Média exponencial de N cruza a de 3N para cima. |
| `pullback` | Fechamento retoma a média simples de N por cima, com ela acima da média de 3N e a longa em alta nas últimas N barras. |
| `impulso` | Corpo de alta maior que 1,5 vez a média das amplitudes das N barras anteriores. |
| `rsi_retorno` | RSI de Wilder volta acima de 30 para comprar ou abaixo de 70 para vender. Ignora o aquecimento. |
| `sequencia` | Compra ao completar N quedas consecutivas de fechamento, uma vez por sequência. |
| `falso_rompimento` | Viola apenas a mínima do canal das N anteriores e fecha estritamente dentro dele. |
| `engolfo` | Em nova mínima de N barras, o corpo de alta contém todo o corpo de baixa anterior. |
| `rejeicao` | Em nova mínima de N barras, o pavio inferior ocupa pelo menos 60% da amplitude. |
| `compressao` | Fecha acima da máxima da barra anterior quando ela teve a menor amplitude das N terminadas nela, incluindo empates. |
| `faixa_abertura` | Cruza para cima no fechamento a máxima das N primeiras barras desde 09h. Requer faixa completa. |
| `canal_diario` | Cruza para cima no fechamento a máxima dos N pregões anteriores disponíveis. |
| `gap` | Opera contra o salto de abertura de pelo menos `min_gap` pontos se o fechamento anterior seguir intocado até o fim da barra das 10h. Requer todas as 13 barras desde 09h. Uma entrada por dia no máximo. |
| `forca_abertura` | Segue o WDO ao fim das primeiras N barras se o deslocamento alcançar meia amplitude. |
| `exaustao_abertura` | Opera contra o movimento inicial de força do WDO. |
| `continua_gap` | Segue o WDO forte quando o salto de abertura, na mesma direção, também alcança metade da amplitude inicial. |
| `corrige_gap` | Opera contra o salto de abertura se ele e o deslocamento inicial do WDO tiverem o mesmo sentido e ambos atingirem meia amplitude. |
| `primeiro_rompimento` | Segue o primeiro fechamento fora da faixa das N primeiras barras. |
| `falha_faixa` | Entra em sentido contrário à saída da faixa no primeiro fechamento de volta para dentro. |
| `lider_win` | Opera o WDO contra o sentido de um WIN forte nas primeiras N barras. |
| `confirma_par` | Com WIN forte e WDO na direção oposta, segue o WDO. Só o WIN precisa atingir meia amplitude. |
| `reverte_par` | Com WIN forte e WDO na direção oposta, opera contra o WDO. |
| `diverge_par` | Com WIN forte e WDO no mesmo sentido, opera contra o WDO. |
| `segue_par` | Com WIN forte e WDO no mesmo sentido, segue o WDO. |
| `controle_compra` | Compra WDO após N barras completas sem filtro direcional. |
| `controle_venda` | Vende WDO após N barras completas sem filtro direcional. |

### Contexto diário e horário

Nas primeiras seis regras, N conta pregões anteriores. A referência diária usa todas as barras M5 observadas de cada dia encerrado. As comparações por horário usam as N últimas observações anteriores do mesmo bloco. A amplitude típica é a mediana das amplitudes desse horário, calculada separadamente para cada ativo. A direção do corpo é a diferença entre fechamento e abertura.

| Família | Evento de entrada |
|---|---|
| `dia_estreito` | Compra acima da máxima de ontem se ontem teve a menor amplitude positiva em N pregões, incluindo empates. |
| `varre_canal` | Compra ao fechar dentro do canal de N pregões após violar só a mínima do canal na sessão. |
| `gap_tendencia` | Compra se o saldo entre a abertura de N pregões atrás e o fechamento de ontem foi positivo, o gap foi de alta e o bloco das 09h fechou em alta. |
| `falha_trend` | Após queda líquida e pelo menos dois terços de corpos diários negativos, compra ao cruzar para cima o meio da faixa de ontem. |
| `reteste` | Após um bloco fechar acima do canal de N dias, compra se outro bloco do dia tocar o topo e fechar acima. |
| `exaustao_dia` | Compra com corpo positivo no quarto inferior da faixa do dia, quando ela alcançou a mediana de amplitude dos N dias anteriores. |
| `choque_duplo` | Segue o WDO se os corpos dos dois ativos têm sentidos opostos e cada um atinge 75% da amplitude típica do seu horário. |
| `choque_win` | Opera contra o WIN quando seu corpo atinge a amplitude típica e o do WDO fica em até 35% da própria referência. |
| `dolar_lider` | Segue o WDO quando seu corpo atinge a amplitude típica e o do WIN fica em até 35% da própria referência. |
| `isolado_wdo` | Opera contra o WDO nas condições de dólar líder. |
| `hora_forte` | Segue o corpo se o bloco atinge 1,5 vez a amplitude típica e fecha no quarto extremo correspondente. |
| `hora_fraca` | Opera contra o corpo nas condições da força horária. |

O viés horário usa os N pregões imediatamente anteriores. Em cada um calcula o sinal de fechamento diário menos fechamento do bloco nesse horário, com empate valendo zero. A média precisa atingir +0,4 ou −0,4. Uma referência ausente na janela impede o sinal. O fechamento diário atual nunca entra na média.

| Família | Evento de entrada |
|---|---|
| `segue_fluxo` | Segue o viés histórico do horário para o restante do pregão. |
| `contra_fluxo` | Opera contra o viés histórico do horário. |
| `fluxo_duplo` | Segue o viés se a média em 2N pregões também atinge 0,2 em módulo no mesmo sentido. |
| `fluxo_mediana` | Segue o viés se o deslocamento mediano em N dias também alcança 5 pontos no mesmo sentido. |
| `fluxo_persistente` | Segue o viés após dois blocos consecutivos do dia com o mesmo viés. |
| `fluxo_recuo` | Segue o viés após um bloco com corpo no sentido oposto. |
| `fluxo_acordo` | Segue o viés após um bloco com corpo no mesmo sentido. |

## Acrescentar uma regra

Implemente uma função como [rompimento](../barras/estrategias.py) que receba as barras em ordem e os parâmetros. Devolva uma `pd.Series` com o mesmo índice e eventos de compra (+1), venda (−1) ou ausência (0). Repetir +1 em três barras solicita três compras. Use só dados disponíveis até cada fechamento. Verifique com testes de prefixo que remover preços futuros preserva os eventos anteriores.

Registre a função e os nomes dos parâmetros em `STRATEGIES` de [fabrica.py](../barras/fabrica.py), acrescente as listas ao JSON e teste com `python -m pytest -q`. A combinação das listas forma a grade. Ao concluir a pesquisa, registre a hipótese, evidências e limitações no histórico local. Um novo resultado nesta amostra já explorada continua sendo evidência retrospectiva.
