# Candles de ações e units da B3

A [base local](../00.database/candlestick%20data/acoes_b3/) usa o MT5 da Rico como fonte principal. O terminal fornece as barras nativas e os volumes. O SQLite preserva códigos antigos e períodos fora do alcance do terminal. A cobertura de cada papel depende dos negócios disponíveis na fonte.

## Escolha da série

1. Procure o código em [universo.csv](../00.database/candlestick%20data/acoes_b3/_controle/universo.csv). A lista reúne a planilha original, o SQLite e os papéis à vista classificados como ações ou units no servidor. `rico` e `sqlite` indicam cadastro. O campo `fontes` indica dados publicados. Início e fim são os extremos de todas as fontes do papel.
2. Consulte [series.csv](../00.database/candlestick%20data/acoes_b3/_controle/series.csv) pelo código e pelo tempo. Use o campo `caminho` relativo à pasta da base. Cada linha informa o período, o número de pregões, as barras, a origem, a contagem de repetições e as inconsistências encontradas. Caminho vazio indica que não foi necessário publicar uma segunda cópia ou não houve barras válidas.
3. Consulte [sobreposicao.csv](../00.database/candlestick%20data/acoes_b3/_controle/sobreposicao.csv) antes de comparar fontes. `comuns` conta horários iguais e `ohlc_diferente` conta aqueles em que pelo menos um preço diverge. `so_sqlite` inclui barras anteriores, posteriores e exclusivas dentro do intervalo do MT5.

**Atenção aos ajustes de preços.** Se o MT5 trouxe a série, ela fica na raiz. Se faltou toda a série, a raiz pode conter só o SQLite. Quando o SQLite acrescenta horários a uma série do MT5, a sua versão completa fica em `_historico_sqlite`, inclusive a região de sobreposição para conferência. Não some as duas contagens como horários únicos nem concatene as duas escalas sem reconciliar os ajustes. Não há conversão de códigos antigos, preenchimento de pregões, extrapolação ou fator de correção estimado.

## Formato e leitura

O diretório `PETR4_t5.parquet` contém um Parquet Snappy por ano com chave diária inteira `anomesdia`. O agrupamento anual evita milhões de pastas no OneDrive. Cada arquivo guarda a fonte e o nome da série nos metadados. Os tempos são M1, M2, M5, M10, M15, M30, H1 e D1. H1 usa `t16385` e D1 usa `t16408`. Os demais usam o número de minutos.

`time` preserva o relógio de abertura exibido na série do servidor, sem conversão adicional de fuso, como em futuros. Os preços são `open`, `high`, `low` e `close`. O campo `volume` vem de `real_volume` no MT5. `tick_volume` e `spread` são campos distintos. Valores negativos de spread são contados e preservados para auditoria. Não se deve usá-los como estimativa de custo sem validação.

```python
from datetime import date
import pandas as pd
from barras.dados import DATABASE, load_bars

base = DATABASE.parent / "acoes_b3"
serie = base / "PETR4_t5.parquet"
ohlc = load_bars(serie, date(2026, 12, 21), date(2026, 12, 23))
com_volume = pd.read_parquet(serie, filters=[("anomesdia", "=", 20261223)])
```

Se um leitor antigo exigir pastas diárias como em futuros, este comando cria uma cópia do recorte em um destino novo. A série anual permanece intacta.

```powershell
python -m barras.particoes_acoes "../00.database/candlestick data/acoes_b3/PETR4_t5.parquet" "$env:TEMP\b3_diario" 2026-12-21 2026-12-23
```

## Atualização diária já instalada

O Agendador de Tarefas do Windows executa **Atualizar acoes B3 - Rico MT5** às **21h45 de Brasília**, diariamente. A tarefa de futuros continua às 21h15. As duas usam a instalação local do Anaconda. O comando das ações é `pythonw.exe -m barras.atualizar_acoes`, com a raiz deste projeto como diretório de trabalho.

Para iniciar no horário, o Windows precisa estar ligado, com o usuário conectado e o computador na tomada. A tarefa não acorda o computador. O Windows foi configurado para recuperar horários perdidos e repetir até duas vezes, com intervalo de 15 minutos, se o programa retornar falha. Uma segunda instância simultânea é ignorada. A rotina usa o perfil já configurado no MT5, confere o servidor Rico-DEMO e encerra a conexão Python ao final. Se outro servidor estiver selecionado, a atualização falha sem trocar de conta.

A cada execução, a rotina consulta os códigos à vista disponíveis no MT5 e os oito tempos gráficos. Procura horários ausentes desde 35 dias antes do corte e amplia a janela até o último corte bem-sucedido se a interrupção foi mais longa. Antes das 21h15, o corte é a véspera. Depois, inclui o dia corrente. Ausência de negócios não gera uma barra artificial.

- As barras existentes são preservadas. Se a Rico mudar os preços de um horário já gravado, a ocorrência fica em `divergencias_ohlc`. Confira esses casos antes de calcular retornos que atravessem o ajuste. A rotina não recalcula preços históricos nem faz ligações entre códigos.
- A gravação confere os arquivos temporários antes da troca e atualiza `series.csv` e `universo.csv`. O histórico do SQLite e o comparativo de sobreposição da carga inicial são preservados. Um código reapresentado pela Rico com dados exclusivos do SQLite na raiz é sinalizado em `reservados_sqlite`.
- Consulte o [último resultado](../00.database/candlestick%20data/acoes_b3/_controle/ultima_atualizacao.json) e o [histórico de execuções](../00.database/candlestick%20data/acoes_b3/_controle/atualizacoes/). O campo `corte` é a data consultada. Para a última barra real de cada série, veja `fim` no catálogo. Se houver falha em um papel, os demais podem ser publicados e o último corte bem-sucedido fica preservado.

Para uma execução avulsa, use `Start-ScheduledTask -TaskName "Atualizar acoes B3 - Rico MT5"` no PowerShell. O [script de instalação](agendar_acoes.ps1) só registra a tarefa se estiver ausente e recusa substituir uma configuração diferente.

## Nova coleta integral em outra pasta

Execute na raiz do projeto, com Python, NumPy, pandas, PyArrow, openpyxl e MetaTrader5. Use o terminal já configurado na Rico-DEMO. O coletor confere o servidor, seleciona temporariamente os símbolos necessários no Observador de Mercado e restaura a seleção. Nenhuma senha é gravada. O [limite de barras do terminal](https://www.mql5.com/pt/docs/python_metatrader5/mt5copyratesfrompos_py) pode restringir o histórico. A coleta interrompe aquela série se alcançar o limite solicitado.

Use uma pasta temporária exclusiva por coleta e uma nova pasta de saída para preservar as versões anteriores. Para retomar a mesma coleta, mantenha a data e os diretórios. No Anaconda desta máquina, ativar o ambiente ou priorizar a pasta de DLLs do ambiente no processo evita a carga de outra versão do SQLite.

```powershell
$env:PATH = "$env:USERPROFILE\anaconda3\Library\bin;" + $env:PATH
$fim = (Get-Date).AddDays(-1).ToString("yyyy-MM-dd")
$tmp = Join-Path $env:TEMP "b3_candles_$fim"
python -m barras.coletar_acoes $tmp --fim $fim
python -m barras.extrair_acoes (Join-Path $tmp "sqlite")
python -m barras.coletar_acoes $tmp --fim $fim --conferir
python -m barras.acoes $tmp --destino "../00.database/candlestick data/acoes_b3_$fim"
```

A segunda consulta confere o D1 após a sincronização, recupera séries incompletas e registra indisponibilidades. O extrator abre o banco em modo somente leitura. A publicação ordena as barras, valida grade, OHLC e volumes, mantém a última observação válida para cada horário da mesma fonte e confere cada arquivo contra os valores de origem tratados. A conferência final compara as pastas, os anos, as colunas e as quantidades de linhas contra o catálogo.

Uma sessão com poucos negócios pode ter barras ausentes. As colunas `dias_so_d1` e `dias_sem_d1` confrontam dias da mesma fonte quando há D1. Não medem a completude intradiária de cada pregão. A base inclui papéis históricos e não define um universo investível para qualquer data.
