# Backtest por barras · WIN, WDO e BIT

Pesquisa intradiária em Python. A estratégia decide ao fechar um candle e o motor executa na abertura seguinte. O projeto usa apenas horário e OHLC. Não conecta ao MT5 nem envia ordens.

## Primeira execução

Na raiz da pasta, com Python 3.9 ou superior, instale as dependências se necessário.

```powershell
python -m pip install -r requirements.txt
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
python -m barras WDO --inicio 2026-09-01 --fim 2026-09-30 --estrategia rsi --taxa 0.50 --slippage 1
python -m barras --help
```

A fonte padrão é `../00.database/candlestick data/futuros/{ATIVO}@N_t{MINUTOS}.parquet`. A leitura aceita as partições locais `anomesdia=AAAAMMDD`. Para outra fonte, use `--arquivo` com um CSV separado por vírgulas ou um Parquet. Informe o ativo e a duração reais. O programa não agrega nem interpola candles.

No acervo local, WIN e WDO têm um horário duplicado em 03/09/2018 às 09:00. O recorte por datas ocorre antes da verificação de duplicatas. Para testar a partir de 2019, use `--inicio 2019-01-01`.

- Colunas obrigatórias em letras minúsculas são `time,open,high,low,close`. Use ponto decimal e um ativo por arquivo.
- `time` marca a **abertura**. Use data e hora ISO como no exemplo. Horários sem fuso são locais de São Paulo. Horários com fuso são convertidos antes do corte por datas, que inclui os dois extremos.
- O leitor ordena as barras. Duplicatas no período, OHLC inválido, preços fora do passo ou horários incompatíveis com a grade interrompem o teste.
- Por padrão, cada dia presente precisa das aberturas de 09:00 a 17:00, inclusive. São 97 linhas para barras de cinco minutos. Ajuste com `--abertura`, `--zeragem` e `--minutos`. Os horários definem a janela de pesquisa.
- `--pular-incompletos` exclui todo dia com barras faltantes e registra datas e contagens. Essa seleção pode enviesar os resultados. O motor não consulta calendário da bolsa, portanto não detecta pregões totalmente ausentes.

## Sinais e execução

| Estratégia | Regra ao fechar a barra | Saída |
|---|---|---|
| `donchian` | Compra acima da maior máxima das 20 barras anteriores. Vende abaixo da menor mínima. Toque exato não rompe. | Reverte no rompimento oposto. |
| `rsi` | RSI de Wilder de 14 variações. Compra em alta com RSI acima de 70. Vende em queda com RSI abaixo de 30. | Sai da compra em 50 ou menos e da venda em 50 ou mais. Um sinal oposto reverte a posição. |

Use `--janela` para alterar o período. Os indicadores recomeçam a cada dia. O RSI começa com médias simples dos ganhos e perdas das primeiras N variações. Com ambos iguais a zero, vale 50.

O motor começa zerado. A posição anterior recebe toda a variação até a próxima abertura, inclusive o salto entre candles. Uma reversão paga uma saída e uma entrada. Às 17:00 a zeragem programada prevalece sobre qualquer sinal. Com barras de cinco minutos, a última decisão útil usa a barra iniciada às 16:50 e executa às 16:55.

O preço de abertura é uma hipótese de execução. Latência, fila, liquidez, margem, impostos e o caminho dentro da barra ficam fora da simulação. As estratégias evitam stops e alvos intrabar porque o OHLC não revela qual preço ocorreu primeiro. As séries contínuas `@N` vêm prontas da fonte. Confira ajustes e rolagens antes de extrapolar resultados para um contrato negociável.

## Custos e resultados

`--taxa` em reais e `--slippage` em passos mínimos inteiros são obrigatórios, **por contrato e por lado**. Os valores dos exemplos são hipóteses. Um passo é a menor variação de cotação, sem necessidade de histórico negócio a negócio. O motor usa centavos inteiros e quantidade fixa de contratos (`--contratos`, padrão 1).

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
| `operacoes.csv` | Uma linha por operação encerrada. Lado +1 comprado ou −1 vendido. Preços de abertura originais e custos separados. |
| `curva.csv` | A cada abertura, quantidade assinada após ordens, resultado líquido acumulado e drawdown em reais. O pico inicial é zero. Perdas intrabar podem ser maiores. |

## Criar outra estratégia

Implemente uma função em [estrategias.py](barras/estrategias.py). Ela recebe as barras com decisão útil de **uma sessão** e devolve uma `pd.Series` com o mesmo índice. Cada valor indica a posição desejada ao fechar a barra, em −1, 0 ou +1. Não desloque a saída da função. O [motor](barras/motor.py) já desloca a execução.

Cadastre a função e a janela padrão em `STRATEGIES` no [comando](barras/__main__.py). Inclua o teste de truncamento de [test_estrategias.py](tests/test_estrategias.py). Remover barras futuras deve preservar todos os sinais anteriores.

```powershell
python -m pip install pytest
python -m pytest -q
```

Para avaliar uma hipótese, fixe parâmetros e custos antes de abrir o período de avaliação. Parte do histórico de 2025 e 2026 já foi usada em pesquisas anteriores. Os exemplos servem para conferir a implementação.
