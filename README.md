# Backtest por barras · WIN, WDO e BIT

Pesquisa intradiária com horário e OHLC. A **fábrica de estratégias** testa WIN e WDO com sinais de 5 a 120 minutos e execução em barras de cinco minutos. Os comandos individuais continuam disponíveis para reproduzir o **Pattern RSI** original e o **Donchian** de posição líquida em WIN, WDO ou BIT. Os backtests funcionam offline. Apenas o coletor de ações usa o MT5, para leitura de cotações.

## Dados disponíveis

Consulte o [catálogo de ativos e cobertura](ATIVOS.md) antes de definir o período de uma pesquisa. Na máquina com o acervo, a [aba Ativos](Painel.html#ativos) filtra por símbolo, fonte e tempo gráfico. Use `python -m barras.inventario` para conferir os candles Parquet sem executar estratégias.

O [guia das ações da B3](ACOES_B3.md) mostra como ler as séries anuais, consultar a origem de cada período e exportar partições diárias para leitores antigos.

## Painel local

Abra [Painel.html](Painel.html) na raiz do projeto para navegar pelas estratégias, carteiras e estudos. O HTML abre offline. Mantenha-o junto às pastas do projeto para que os atalhos de documentos e resultados funcionem.

Use o seletor **WIN / WDO** no topo da visão geral. [Abrir WDO](Painel.html#wdo). Para atualizar o arquivo após alterar o acervo local, execute `python painel/gerar.py`. O gerador lê as rodadas dos CSVs de triagem de H14 a H26, o índice de estudos e os dados das carteiras de H11, H13 e H27. Não roda backtests. Novas rodadas precisam ser incorporadas à triagem e ao painel. O HTML contém dados privados de pesquisa e fica fora do Git.

[Comparar WIN + WDO](Painel.html#diversificacao) abre a análise de contribuição à carteira. Escolha uma ou duas regras, compare custos e veja a queda máxima conjunta medida a cada cinco minutos. Os pares são retrospectivos e não representam alocações validadas.

[Impulso H24](Painel.html#h39) compara a regra original com as janelas de 60 e 120 minutos da H39. Escolha o custo por operação e alterne a métrica anual. O gráfico usa fechamentos diários. A queda máxima de cinco minutos vem do resumo da simulação. A aba aparece quando a rodada local `resultados/concentracao/h39_001` está disponível. O gerador confere o diário da referência com a H24 e os saldos das três versões com os resumos anuais. Em **Histórico**, procure pelo código da hipótese para ler sua ficha. A seção **Arquivos** também dá acesso aos painéis locais da H38 e da H39 quando presentes.

## Histórico de pesquisa

Na máquina de pesquisa, consulte `historico/README.md` antes de repetir um teste. O índice reúne hipóteses, resultados, limitações e questões em aberto. Use `historico/modelo.md` para registrar um estudo novo. As pastas `historico/` e `resultados/` são locais e ficam fora do Git.

## Laboratório intradiário · H40 a H43

O [laboratório](lab_intraday/) compara a persistência do movimento do WIN (H40), a reação do WDO (H41), a fragmentação dos negócios do WIN (H42) e a participação das ações no sinal do WIN (H43). Execute os comandos na raiz do projeto.

```powershell
python -m lab_intraday --help
python -m lab_intraday.rever_h43 --help
python -m lab_intraday.horario_h43 --help
python -m lab_intraday.minutos_h43 --help
```

A simulação usa o calendário local e as barras M5 dos futuros. Para incluir H42, passe o CSV preparado por [fragmentacao](lab_intraday/fragmentacao.py) em `--fita`. Para H43, passe em `--acoes` o Parquet gerado por [extrair](lab_intraday/extrair.py) e [cadastro](lab_intraday/cadastro.py). Use `--prioritarios` para rodar apenas os estudos H42 e H43 com as fontes fornecidas. Escolha uma pasta nova em `--saida` a cada execução.

A revisão da H43 [confere os formulários da CVM](lab_intraday/documentos_fca.py), [verifica os códigos e classes no COTAHIST](lab_intraday/b3_h43.py) e [procura séries sobrepostas](lab_intraday/duplicidade_h43.py). A análise de horários mantém o sinal e compara duas saídas, às 11h35 e após 30 minutos. Os arquivos de mercado, os formulários e os diários necessários para reproduzir as rodadas ficam fora do Git.

## Auditar a execução e a seleção

O [auditor da fábrica](auditar_fabrica.py) preserva as rodadas originais. O primeiro comando roda exemplos sintéticos com pytest. O segundo confere os CSVs locais e calcula limites simultâneos. O terceiro também confere a origem M5 e reexecuta a grade nos mesmos preços. Cada comando que gera resultados usa uma pasta nova.

```powershell
python auditar_fabrica.py --demo
python auditar_fabrica.py
python auditar_fabrica.py --m5 "../00.database/candlestick data/futuros" --reexecutar
```

O auditor procura H14 a H26 em `resultados/fabrica/`. Use `--rodadas` seguido das pastas concluídas para indicar outro conjunto de planos de abertura com o mesmo período e custos de estresse. A inferência cobre apenas o conjunto carregado. Inclua também as tentativas descartadas. Consulte o [guia da auditoria](planos/README.md#auditoria-retrospectiva) para interpretar os arquivos e reproduzir a execução com calendário explícito.

## Primeira execução

Na raiz da pasta, com Python 3.9 ou superior, instale as dependências se necessário.

```powershell
python -m pip install -r requirements.txt
python -m barras.fabrica planos/win_m5.json --listar
python -m barras.fabrica planos/win_m5.json
```

## Fábrica de estratégias

Comece pelo [guia de pesquisa e catálogo de sinais](planos/README.md). O primeiro comando da fábrica confere o plano sem abrir os dados. O segundo faz a seleção anual, testa os anos seguintes e grava uma pasta nova em `resultados/fabrica/`. Abra primeiro `resumo.csv` e depois `anual.csv` para conferir a regularidade e os parâmetros escolhidos.

| Plano | Stop em pontos | Alvo em pontos | Configurações |
|---|---|---|---:|
| [WIN M5](planos/win_m5.json) | 200, 400 | 1.100, 1.500 | 588 |
| [WIN M5 com alvos curtos](planos/win_m5_curto.json) | 100, 200 | 100, 200, 400 | 882 |
| [WDO M5](planos/wdo_m5.json) | 7,5 e 15 | 25 e 45 | 588 |
| [WDO M5 com alvos curtos](planos/wdo_m5_curto.json) | 4 e 7,5 | 6, 10 e 15 | 882 |
| [WDO M5 na abertura](planos/wdo_m5_abertura.json) | 7,5, 15 e 25 | 15, 30 e 50 | 216 |
| [WDO M5 com referência no WIN](planos/wdo_m5_intermercado.json) | 10, 20 e 30 | 20, 40 e 60 | 252 |
| [WDO 10, 15, 30, 60 e 120 minutos](planos/wdo_tempos.json) | 12,5 e 25 | 25, 50 e 75 | 324 por tempo |
| [WDO com filtros de viés horário](planos/wdo_fluxo.json) | 12,5 e 25 | 25, 50 e 75 | 90 por tempo |

As grades longas e curtas de cada ativo usam os mesmos sinais com teto bruto de 1, de 5 e sem teto. Compras e vendas podem coexistir. As grades de abertura e intermercado em M5 admitem uma entrada por dia. O custo base é de R$ 2 por operação no WIN e de R$ 11 no WDO. Os resultados de estratégias, tetos e custos são alternativas e não devem ser somados.

```powershell
python -m barras.fabrica planos/win_m5_curto.json
python -m barras WIN --estrategia pattern_rsi --salvar resultados/minha_execucao
```

O primeiro comando testa alvos curtos na abertura seguinte. O segundo reproduz a estratégia original no fechamento do sinal.

## Pattern RSI do WIN

A implementação em [pattern_rsi.py](barras/pattern_rsi.py) segue a curva `s1` da solução 6 em `grand_strategy_pattern.ipynb`, execução `In[40]`. O comando lê o acervo local de cinco minutos desde 01/01/2019 até a última data disponível. Para reproduzir um ano mantendo o histórico anterior no indicador, use, por exemplo, `--inicio 2025-01-01 --fim 2025-12-31`. O saldo e as operações começam no recorte solicitado.

| Componente | Regra |
|---|---|
| Indicador | RSI de Wilder de 9 variações sobre todos os fechamentos, inclusive fora do horário de entrada. Continua entre pregões. Valores ausentes no aquecimento recebem zero, como no notebook. |
| Horários | Sinais nos candles iniciados às 10h, 11h, 16h e 17h, até o das 17h45 inclusive. |
| Compra | Fechamento maior que o anterior e RSI ≥ 65. |
| Venda | Fechamento menor ou igual ao anterior e RSI ≤ 40. |
| Entrada | Um contrato por sinal ao próprio fechamento. Compras e vendas podem coexistir. Não há limite de posições simultâneas. |
| Stop | Perda de 400 pontos se o movimento adverso ultrapassar 400 pontos. O toque exato não dispara. |
| Alvo | Ganho de 1.500 pontos se o movimento favorável atingir 1.505. A folga de 5 pontos é uma condição de execução. |
| Saída | Verificação a partir do candle seguinte ao de entrada. Se a barra atingir os dois níveis, o stop prevalece e a operação é marcada como ambígua. O saldo de posições é encerrado no último fechamento disponível do dia. Essa última barra não abre novas operações. |
| Custo | R$ 2 por operação completa, deduzidos integralmente na entrada. Nenhum débito adicional por slippage. |

Os preços de entrada e saída são hipóteses do notebook. O OHLC não determina a ordem intrabar dos extremos nem garante execução no nível de stop em caso de salto de preço. Todos os dias disponíveis são mantidos, inclusive os incompletos. A simulação não preenche lacunas nem modela liquidez, margem ou impostos. Os R$ 5.000 iniciais servem como base do gráfico.

O CSV de operações identifica os candles pelo horário de **abertura**. O motor apura cada saída individualmente e marca as posições abertas a mercado em cada fechamento. Assim, a curva não atribui um lucro futuro ao instante da entrada. O saldo final do dia reconcilia com a soma das operações. Para obter a frequência semanal do gráfico original, tome o último saldo diário de cada semana.

## Numba e discovery

O [cálculo com Numba](barras/_pattern_numba.py) compartilha a mesma lógica de execução entre os modos completo e rápido. A primeira chamada compila o código. As próximas podem usar o cache em disco. Para testar muitas combinações, execute a grade em um único processo.

```powershell
python -m barras WIN --estrategia pattern_rsi --rapido
python -m barras WIN --estrategia pattern_rsi --grade grade_exemplo.json --salvar resultados/grade_01
```

- `--rapido` calcula o resumo da solução 6 com drawdown diário e de 5 minutos. Com `--salvar`, grava apenas o `resumo.json`.
- `--grade` ativa o modo rápido para cada combinação e lê o Parquet uma vez. Grava `discovery.csv` na nova pasta ou envia o CSV à saída padrão. A [grade de exemplo](grade_exemplo.json) tem 32 combinações. Cada linha representa uma simulação independente. Com `--salvar`, a extensão `.part` identifica uma grade incompleta.
- O JSON aceita listas de janelas de RSI (`window`), cortes (`lower`, `upper`), distâncias em pontos múltiplas de 5 (`stop`, `target`) e conjuntos de horários (`hours`, por exemplo `[[10,11],[16,17]]`). Campos omitidos usam a solução 6. O limite de 17h45, a folga de 5 pontos e o custo de R$ 2 continuam fixos.

Para reutilizar os dados em uma busca própria, crie uma instância por histórico e por trabalhador. Ao variar somente stop ou alvo, a instância reutiliza os últimos sinais. Ao mudar apenas cortes ou horários, reaproveita o RSI. Para auditar uma configuração, use `run` com os mesmos parâmetros.

```python
from datetime import date
from barras.dados import DATABASE, load_bars
from barras.pattern_rsi import Params, PatternRSI, reports

bars = load_bars(DATABASE / "WIN@N_t5.parquet", date(2019, 1, 1))
engine = PatternRSI(bars)
for stop in (300, 400, 500):
    print(stop, engine.metrics(Params(stop=stop)))

result = engine.run(Params(stop=400))
daily, annual = reports(result)
```

O modo rápido evita construir o livro de operações e as curvas. Os drawdowns e o pico de posições são atualizados durante a simulação. A grade não classifica nem promove estratégias automaticamente.

## Donchian e exemplo sintético

Para conferir a instalação sem o acervo local, use o exemplo de Donchian.

```powershell
python -m barras WIN --arquivo exemplo.csv --janela 2 --zeragem 09:30 --taxa 0.50 --slippage 1
```

O [exemplo sintético](exemplo.csv) tem sete barras. Com um contrato de WIN, há duas operações.

| Operação | Entrada | Saída | Bruto | Taxas | Slippage | Líquido |
|---|---|---|---:|---:|---:|---:|
| Compra | 09:15 a 100.040 | 09:25 a 100.005 | −R$ 7 | R$ 1 | R$ 2 | −R$ 10 |
| Venda | 09:25 a 100.005 | 09:30 a 99.955 | R$ 10 | R$ 1 | R$ 2 | R$ 7 |

Resultado esperado de **−R$ 3** com drawdown máximo de **R$ 23**. O fechamento do candle das 09:10 rompe a máxima das duas barras anteriores. A compra usa a abertura de 100.040 às 09:15, mesmo que o fechamento que gerou o sinal tenha sido 100.025.

## Rodar com o acervo local

```powershell
python -m barras WIN --inicio 2026-09-01 --fim 2026-09-30 --taxa 0.50 --slippage 1 --salvar resultados/meu_win
python -m barras WDO --inicio 2026-09-01 --fim 2026-09-30 --estrategia donchian --taxa 0.50 --slippage 1
python -m barras --help
```

A fonte padrão é `../00.database/candlestick data/futuros/{ATIVO}@N_t{MINUTOS}.parquet`. A leitura aceita as partições locais `anomesdia=AAAAMMDD`. Para outra fonte, use `--arquivo` com um CSV separado por vírgulas ou um Parquet. Informe o ativo e a duração reais. O programa não agrega nem interpola candles.

No acervo local, WIN e WDO têm um horário duplicado em 03/09/2018 às 09:00. O recorte por datas ocorre antes da verificação de duplicatas. Para testar a partir de 2019, use `--inicio 2019-01-01`.

- Colunas obrigatórias em letras minúsculas são `time,open,high,low,close`. Use ponto decimal e um ativo por arquivo.
- `time` marca a **abertura**. Use data e hora ISO como no exemplo. Horários sem fuso são locais de São Paulo. Horários com fuso são convertidos antes do corte por datas, que inclui os dois extremos.
- O leitor ordena as barras. Duplicatas no período, OHLC inválido, preços fora do passo ou horários incompatíveis com a grade interrompem o teste.
- No Donchian, cada dia presente precisa das aberturas de 09:00 a 17:00, inclusive. São 97 linhas para barras de cinco minutos. Ajuste com `--abertura`, `--zeragem` e `--minutos`.
- Apenas no Donchian, `--pular-incompletos` exclui todo dia com barras faltantes e registra datas e contagens. Essa seleção pode enviesar os resultados. Nenhuma estratégia consulta calendário da bolsa para detectar pregões totalmente ausentes.

## Regras do Donchian

Compra se o fechamento superar a maior máxima das 20 barras anteriores. Vende abaixo da menor mínima. O toque exato não rompe. Reverte no rompimento oposto. Use `--janela` para alterar o período. O indicador recomeça a cada dia.

O motor começa zerado. A posição anterior recebe toda a variação até a próxima abertura, inclusive o salto entre candles. Uma reversão paga uma saída e uma entrada. Às 17:00 a zeragem programada prevalece sobre qualquer sinal. Com barras de cinco minutos, a última decisão útil usa a barra iniciada às 16:50 e executa às 16:55.

O preço de abertura é uma hipótese de execução. As séries contínuas `@N` vêm prontas da fonte. Confira ajustes e rolagens antes de extrapolar resultados para um contrato negociável.

## Custos e resultados

No Donchian, `--taxa` em reais e `--slippage` em passos mínimos inteiros são obrigatórios, **por contrato e por lado**. Os valores dos exemplos são hipóteses. O motor usa centavos inteiros e quantidade fixa de contratos (`--contratos`, padrão 1).

| Contrato | R$ por ponto | Passo | R$ por passo |
|---|---:|---:|---:|
| [WIN](https://www.b3.com.br/pt_br/produtos-e-servicos/negociacao/renda-variavel/futuro-mini-de-ibovespa.htm) | 0,20 | 5 | 1,00 |
| [WDO](https://b3.com.br/en_us/products-and-services/trading/exchange-rates/mini-u-s-dollar-futures.htm) | 10,00 | 0,5 | 5,00 |
| [BIT até 13/06/2025](https://www.b3.com.br/data/files/2E/40/4F/10/D868E810C54843E8DC0D8AA8/OC%20044-2024%20PRE%20Lancamento%20do%20Contrato%20Futuro%20de%20Bitcoin%20e%20da%20Op.%20Estruturada%20de%20Rolagem%20de%20Contrato%20Futuro%20de%20Bitcoin%20%28PT%29.pdf) | 0,10 | 20 | 2,00 |
| [BIT desde 16/06/2025](https://www.b3.com.br/data/files/77/D5/3E/DD/17BC69106B8BCB69AC094EA8/OC%20013-2025-VPC_ALTERACAO%20DO%20TAMANHO%20DO%20CONTRATO%20FUTURO%20DE%20BITCOIN_PORT.pdf) | 0,01 | 20 | 0,20 |

Use `--salvar resultados/nome_novo` para gravar uma execução sem sobrescrever outra.

| Arquivo | Conteúdo |
|---|---|
| `resumo.json` | Parâmetros, período observado, contagem de sessões e operações, bruto, taxas, slippage, líquido, drawdown e exclusões. |
| `operacoes.csv` | Uma linha por operação encerrada. Lado +1 comprado ou −1 vendido. O Pattern RSI também identifica o motivo de saída e a ambiguidade. |
| `curva.csv` | Posição líquida, resultado acumulado e drawdown em reais por barra. Marcações na abertura para Donchian e no fechamento para Pattern RSI. Neste último, `abertas` conta posições brutas e `posicao` é o saldo assinado. |
| `curva_diaria.csv` | No Pattern RSI, saldo no fim de cada dia, lucro diário, acumulado do ano, drawdown contínuo diário, pico simultâneo e operações. |
| `anual.csv` | No Pattern RSI, lucro, operações, pico simultâneo, pregões e drawdowns pelo fechamento diário e de cinco minutos. Cada ano reinicia o pico. O resumo geral mantém o pico contínuo. |

## Testes

Os testes sintéticos cobrem as regras de sinal e execução sem depender dos dados de mercado locais.

```powershell
python -m pip install pytest
python -m pytest -q
```

Para avaliar uma hipótese, fixe parâmetros e custos antes de abrir o período de avaliação. Parte do histórico de 2025 e 2026 já foi usada em pesquisas anteriores. Os exemplos servem para conferir a implementação.
