# Ativos com dados locais

Inventário de **23/12/2026**. O catálogo contém identificadores e cobertura, sem cotações ou resultados financeiros. No ambiente de pesquisa, abra **Ativos** no painel local para consultar cada série por símbolo, fonte e tempo gráfico. A disponibilidade é uma fotografia da base nessa data. O último pregão pode ser parcial.

**516 símbolos ou raízes distintas** após consolidar as fontes. São 8 famílias de futuros, 457 tickers na base de ações da B3 e 51 símbolos na Tickmill. Os arquivos de negócios e segundos cobrem WIN e WDO, já incluídos nos futuros.

## O que já roda

- A fábrica usa **WIN e WDO**. Lê M5, agrega blocos completos para formar sinais e mantém a execução em M5. Um sinal de 120 minutos pode ser calculado mesmo sem uma série nativa de duas horas.
- O motor individual também aceita **BIT**. A presença de outra série no disco não define regras de custo, calendário, tamanho do contrato, passo de preço ou ajuste de rolagem.
- As fontes são alternativas. Um ticker com vários sufixos, granularidades ou cópias conta uma vez por raiz. Não concatenar séries sobrepostas sem reconciliar preços, horário e ajustes.

## Futuros da B3

Há oito raízes entre Parquet e SQLite. A tabela usa o sufixo `@N` em M5 para comparar as sete disponíveis em Parquet. ICF aparece na base SQLite. As barras de cada uma das sete séries M5 foram lidas integralmente. A coluna final conta horários repetidos além da primeira ocorrência.

| Série | Primeiro dia | Último dia | Dias com barras | Barras | Repetições |
|---|---|---|---:|---:|---:|
| BGI@N | 03/09/2018 | 13/10/2023 | 1.262 | 51.348 | 1 |
| BIT@N | 17/04/2024 | 23/12/2026 | 672 | 79.280 | 0 |
| CCM@N | 03/09/2018 | 13/10/2023 | 1.269 | 95.479 | 1 |
| DI1@N | 03/09/2018 | 23/12/2026 | 2.062 | 48.938 | 1 |
| WDO@N | 03/09/2018 | 23/12/2026 | 2.062 | 228.477 | 1 |
| WIN@N | 03/09/2018 | 23/12/2026 | 2.062 | 226.829 | 1 |
| WSP@N | 29/06/2020 | 23/12/2026 | 1.618 | 168.175 | 0 |

Todos os sete têm M2, M5, M10, M15, M30 e H1 em Parquet. BIT, WDO, WIN e WSP também têm M1, que termina em **01/07/2025**. As datas variam por variante e tempo. Há cinco variantes por raiz. Os nomes usam `@` ou `@D`, `@N`, `$`, `$D` e `$N`. Os símbolos não certificam equivalência de preços.

A base SQLite de futuros contém BGI, CCM, DI1, ICF, WDO e WIN em 190 tabelas com dados, no intervalo global de 06/08/2018 a 08/09/2023. A cópia vazia na raiz de `00.database` foi excluída.

O ICF@N em M5 tem 28.775 barras entre 27/08/2018 e 31/08/2023 no SQLite. Apenas WIN e WDO têm M1 nessa fonte.

## Base de ações da B3

**Atualização de 25/12/2026.** A [base Parquet de ações](ACOES_B3.md) inclui a coleta da Rico e o complemento do SQLite. Consulte `acoes_b3/_controle/universo.csv` e `series.csv` para a cobertura nova. A lista abaixo preserva o levantamento de 23/12 do SQLite.

São **457 tickers históricos** no SQLite, com cobertura global de 02/01/2018 a 09/08/2023. Cada código é contado como aparece na base, inclusive códigos antigos. As 3.196 tabelas com dados foram conferidas por contagem, datas extremas e existência de pelo menos uma barra com tempo e quatro preços preenchidos. Outras 49 tabelas estavam vazias. A verificação não desconta duplicatas.

Todos os 457 têm M2, M5, M10, M15, M30 e H1. A frequência diária aparece em 453, com exceção de BEES4, BOAS3, CRDE3 e IGBR3. Apenas VALE3 tem M1, até 26/05/2023.

| Inicial | Tickers com dados |
|---|---|
| A | AALR3, ABCB4, ABEV3, AERI3, AESB3, AFLT3, AGRO3, AGXY3, AHEB3, AHEB5, AHEB6, ALLD3, ALPA3, ALPA4, ALPK3, ALSO3, ALUP3, ALUP4, AMAR3, AMBP3, AMER3, ANIM3, APER3, APTI4, ARML3, ARZZ3, ASAI3, ATMP3, ATOM3, AVLL3, AZEV3, AZEV4, AZUL4 |
| B | B3SA3, BAHI3, BALM3, BALM4, BAUH4, BAZA3, BBAS3, BBDC3, BBDC4, BBSE3, BDLL3, BDLL4, BEEF3, BEES3, BEES4, BGIP3, BGIP4, BIOM3, BLAU3, BMEB3, BMEB4, BMGB4, BMIN3, BMIN4, BMKS3, BMOB3, BNBR3, BOAS3, BOBR4, BPAC11, BPAC3, BPAC5, BPAN4, BPAR3, BRAP3, BRAP4, BRFS3, BRGE11, BRGE12, BRGE3, BRGE5, BRGE6, BRGE7, BRGE8, BRIT3, BRIV3, BRIV4, BRKM3, BRKM5, BRKM6, BRPR3, BRSR3, BRSR5, BRSR6, BSLI3, BSLI4 |
| C | CALI3, CAMB3, CAML3, CASH3, CASN3, CASN4, CBAV3, CBEE3, CCRO3, CEAB3, CEBR3, CEBR5, CEBR6, CEDO3, CEDO4, CEEB3, CEEB5, CEED3, CEED4, CEGR3, CGAS3, CGAS5, CGRA3, CGRA4, CIEL3, CLSA3, CLSC3, CLSC4, CMIG3, CMIG4, CMIN3, COCE3, COCE5, COGN3, CORR4, CPFE3, CPLE3, CPLE5, CPLE6, CRDE3, CRFB3, CRIV3, CRIV4, CRPG3, CRPG5, CRPG6, CSAB3, CSAB4, CSAN3, CSED3, CSMG3, CSNA3, CSRN3, CSRN5, CSRN6, CSUD3, CTKA3, CTKA4, CTNM3, CTNM4, CTSA3, CTSA4, CURY3, CVCB3, CXSE3, CYRE3 |
| D | DASA3, DESK3, DEXP3, DEXP4, DIRR3, DMFN3, DMVF3, DOHL3, DOHL4, DOTZ3, DTCY3, DXCO3 |
| E | EALT3, EALT4, ECOR3, EGIE3, EKTR3, EKTR4, ELET3, ELET5, ELET6, ELMD3, EMAE3, EMAE4, EMBR3, ENAT3, ENBR3, ENEV3, ENGI3, ENGI4, ENJU3, ENMT3, ENMT4, EPAR3, EQMA3B, EQPA3, EQPA5, EQPA6, EQPA7, EQTL3, ESPA3, ESTR3, ESTR4, ETER3, EUCA3, EUCA4, EVEN3, EZTC3 |
| F | FESA3, FESA4, FHER3, FIGE3, FIQE3, FLRY3, FRAS3, FRIO3, FRTA3 |
| G | GEPA3, GEPA4, GFSA3, GGBR3, GGBR4, GGPS3, GMAT3, GOAU3, GOAU4, GOLL4, GPAR3, GRND3, GSHP3, GUAR3 |
| H | HAGA3, HAGA4, HAPV3, HBOR3, HBRE3, HBSA3, HBTS5, HETA3, HETA4, HOOT4, HYPE3 |
| I | IFCM3, IGBR3, IGTI3, IGTI4, INEP3, INEP4, INTB3, IRBR3, ITSA3, ITSA4, ITUB3, ITUB4 |
| J | JALL3, JBSS3, JFEN3, JHSF3, JOPA3, JOPA4, JSLG3 |
| K | KEPL3, KLBN3, KLBN4, KRSA3 |
| L | LAND3, LAVV3, LEVE3, LIGT3, LIPR3, LJQQ3, LOGG3, LOGN3, LPSB3, LREN3, LUPA3, LUXM4, LVTC3, LWSA3 |
| M | MAPT3, MAPT4, MATD3, MBLY3, MDIA3, MDNE3, MEAL3, MELK3, MERC3, MERC4, MGEL4, MGLU3, MILS3, MLAS3, MNDL3, MNPR3, MOAR3, MODL3, MOVI3, MRFG3, MRSA3B, MRSA5B, MRSA6B, MRVE3, MSPA3, MSPA4, MTRE3, MTSA3, MTSA4, MULT3, MWET3, MWET4, MYPK3 |
| N | NEOE3, NEXP3, NGRD3, NINJ3, NORD3, NTCO3 |
| O | ODER4, ODPV3, OFSA3, OIBR3, OIBR4, ONCO3, OPCT3, ORVR3, OSXB3 |
| P | PATI3, PATI4, PCAR3, PDGR3, PDTC3, PEAB3, PEAB4, PETR3, PETR4, PETZ3, PFRM3, PGMN3, PINE4, PLAS3, PLPL3, PMAM3, PNVL3, POMO3, POMO4, PORT3, POSI3, PRIO3, PRNR3, PSSA3, PTBL3, PTNT3, PTNT4 |
| Q | QUAL3 |
| R | RADL3, RAIL3, RAIZ4, RANI3, RAPT3, RAPT4, RCSL3, RCSL4, RDNI3, RDOR3, RECV3, REDE3, RENT3, RNEW3, RNEW4, ROMI3, RPAD3, RPAD5, RPAD6, RPMG3, RRRP3, RSID3, RSUL4 |
| S | SANB3, SANB4, SAPR3, SAPR4, SBFG3, SBSP3, SCAR3, SEER3, SEQL3, SGPS3, SHOW3, SHUL3, SHUL4, SIMH3, SLCE3, SLED3, SLED4, SMFT3, SMTO3, SNSY3, SNSY5, SNSY6, SOJA3, SOMA3, SOND3, SOND5, SOND6, SQIA3, STBP3, SUZB3, SYNE3 |
| T | TAEE3, TAEE4, TASA3, TASA4, TCSA3, TECN3, TEKA3, TEKA4, TELB3, TELB4, TEND3, TFCO4, TGMA3, TIMS3, TKNO4, TOTS3, TPIS3, TRAD3, TRIS3, TRPL3, TRPL4, TTEN3, TUPY3 |
| U | UCAS3, UGPA3, UNIP3, UNIP5, UNIP6, USIM3, USIM5, USIM6 |
| V | VALE3, VAMO3, VBBR3, VIIA3, VITT3, VIVA3, VIVR3, VIVT3, VLID3, VSTE3, VULC3, VVEO3 |
| W | WEGE3, WEST3, WHRL3, WHRL4, WIZC3, WIZS3, WLMM3, WLMM4 |
| Y | YDUQ3 |
| Z | ZAMP3 |

## Tickmill

51 identificadores em 306 séries Parquet, com M2, M5, M10, M15, M30 e H1. A cobertura começa entre janeiro de 2019 e janeiro de 2024, conforme o ativo. Termina em 27 ou 28/05/2025.

- **Câmbio** — AUDCAD, AUDCHF, AUDJPY, AUDNZD, AUDUSD, CADCHF, CADJPY, CHFJPY, EURAUD, EURCAD, EURCHF, EURGBP, EURHKD, EURJPY, EURMXN, EURNZD, EURTRY, EURUSD, GBPCAD, GBPCHF, GBPJPY, GBPUSD, NZDUSD, USDCAD, USDCHF, USDCNH, USDCZK, USDJPY, USDMXN, USDTRY.
- **Índices e volatilidade** — DE40, DXY, FRANCE40, STOXX50, UK100, US500, VIX.
- **Metais, energia e agrícolas** — ALUMINIUM, BRENT, COCOA, COPPER, LEAD, NAT.GAS, NICKEL, PALLADIUM, PLATINUM, SUGAR, WHEAT, XAGUSD, XAUUSD, ZINC.

## Negócios e segundos

| Ativo | Ticks consolidados | Série de um segundo |
|---|---|---|
| WIN | 02/08/2021 a 14/08/2026 | 02/08/2021 a 02/02/2024 |
| WDO | 01/10/2021 a 05/10/2023 | 01/10/2021 a 05/10/2023 |

Há uma versão reduzida de ticks do WIN e dois arquivos idênticos da série de um segundo do WIN. O resumo considera a cópia uma única vez. Arquivos brutos, planilhas de símbolos, bases vazias e backup não entram na contagem.

## Como conferir

O [inventário de candles Parquet](barras/inventario.py) usa por padrão a pasta irmã `00.database`. Verifica tempo e OHLC na primeira partição, em uma central e na última de cada série. Informa a quantidade de partições disponíveis e quantas linhas foram lidas na amostra. As datas extremas não garantem que todos os pregões estejam completos. Para salvar uma nova fotografia, use outro nome de saída em uma pasta local existente.

```powershell
python -m barras.inventario
python -m barras.inventario --salvar resultados/ativos_parquet.csv
```

O catálogo detalhado e os scripts de conferência de M5, SQLite e ticks permanecem no acervo privado em `historico/2026-12-23/`. O projeto não copia essas bases ao repositório.
