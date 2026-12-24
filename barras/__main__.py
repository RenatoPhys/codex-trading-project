"""Interface de linha de comando. Execute python -m barras --help."""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from .dados import DATABASE, load_bars
from .discovery import write_grid
from .estrategias import donchian
from .motor import STEPS, backtest
from . import pattern_rsi as pattern


def run(args, parser):
    if args.estrategia == "pattern_rsi":
        if args.ativo != "WIN" or args.minutos != 5:
            parser.error("pattern_rsi reproduz a solução 6 para WIN em barras de 5 minutos.")
        if (
            any(
                x is not None
                for x in (args.taxa, args.slippage, args.janela, args.abertura, args.zeragem)
            )
            or args.contratos != 1
            or args.pular_incompletos
        ):
            parser.error(
                "pattern_rsi usa custos, horários, janela e um contrato por sinal do notebook."
            )
        # O recorte de negociação ocorre depois do cálculo do indicador contínuo.
        origin = date(2019, 1, 1)
        origin = min(origin, args.inicio or origin)
        bars = load_bars(args.arquivo, origin, args.fim)
        engine = pattern.PatternRSI(bars, start=args.inicio)
        if args.grade:
            grid = json.loads(args.grade.read_text(encoding="utf-8-sig"))
            if args.salvar:
                args.salvar.mkdir(parents=True, exist_ok=False)
                # Só publicar o CSV quando a última configuração tiver sido calculada.
                partial = args.salvar / "discovery.csv.part"
                with partial.open("x", encoding="utf-8", newline="") as stream:
                    count = write_grid(engine, grid, stream)
                output = partial.rename(args.salvar / "discovery.csv")
                print(f"{count} configurações em {output}")
            else:
                write_grid(engine, grid, sys.stdout)
            return None, None
        result = engine.metrics() if args.rapido else engine.run()
        settings = dict(
            solucao=6,
            serie="s1",
            janela=pattern.WINDOW,
            horas=pattern.HOURS,
            rsi_venda=pattern.LOWER,
            rsi_compra=pattern.UPPER,
            ultima_barra="17:45",
            alvo=pattern.TARGET,
            stop=pattern.STOP,
            folga_alvo=pattern.BUFFER,
            custo_por_operacao=pattern.COST,
            capital_inicial=pattern.INITIAL,
            contratos_por_entrada=1,
            inicio_historico=bars.index[0].date(),
        )
        return result, settings

    if args.taxa is None or args.slippage is None:
        parser.error("Donchian exige --taxa e --slippage.")
    args.janela = 20 if args.janela is None else args.janela
    args.abertura = args.abertura or "09:00"
    args.zeragem = args.zeragem or "17:00"

    def signal(day):
        if args.janela >= len(day):
            raise ValueError(
                f"Janela grande demais para a sessão. Máximo de {len(day) - 1} barras."
            )
        return donchian(day, args.janela)

    bars = load_bars(args.arquivo, args.inicio, args.fim)
    result = backtest(
        bars,
        signal,
        asset=args.ativo,
        fee=args.taxa,
        slippage=args.slippage,
        contracts=args.contratos,
        minutes=args.minutos,
        opening=args.abertura,
        flatten=args.zeragem,
        skip_incomplete=args.pular_incompletos,
    )
    return result, {k: v for k, v in vars(args).items() if k not in ("salvar", "rapido", "grade")}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Donchian na próxima abertura ou Pattern RSI do WIN no fechamento.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("ativo", choices=STEPS, type=str.upper)
    parser.add_argument("--arquivo", type=Path, help="CSV ou Parquet. Padrão em ../00.database")
    parser.add_argument("--inicio", type=date.fromisoformat, metavar="AAAA-MM-DD")
    parser.add_argument("--fim", type=date.fromisoformat, metavar="AAAA-MM-DD")
    parser.add_argument("--minutos", type=int, default=5, help="Duração das barras da fonte")
    parser.add_argument(
        "--estrategia",
        choices=["donchian", "pattern_rsi"],
        default="donchian",
        help="Pattern RSI usa a solução 6 do WIN por padrão",
    )
    parser.add_argument("--salvar", type=Path, metavar="PASTA", help="Nova pasta para JSON e CSVs")
    fast = parser.add_argument_group("Pattern RSI do WIN")
    fast.add_argument("--rapido", action="store_true", help="Calcular só as métricas")
    fast.add_argument(
        "--grade",
        type=Path,
        metavar="JSON",
        help="Discovery rápido com uma única leitura do histórico",
    )
    group = parser.add_argument_group("Opções do Donchian")
    group.add_argument("--abertura", help="Primeira abertura usada, padrão 09:00")
    group.add_argument("--zeragem", help="Abertura de saída, padrão 17:00")
    group.add_argument("--janela", type=int, help="Barras do canal, padrão 20")
    group.add_argument("--contratos", type=int, default=1, help="Quantidade fixa")
    group.add_argument("--taxa", type=float, help="R$ por lado e contrato, obrigatório")
    group.add_argument("--slippage", type=int, help="Passos adversos por lado, obrigatório")
    group.add_argument("--pular-incompletos", action="store_true", help="Excluir dias com lacunas")
    args = parser.parse_args(argv)
    if (args.rapido or args.grade) and args.estrategia != "pattern_rsi":
        parser.error("--rapido e --grade exigem --estrategia pattern_rsi.")

    if args.inicio and args.fim and args.inicio > args.fim:
        parser.error("A data inicial não pode ser posterior à data final.")
    series = f"{args.ativo}@N_t{args.minutos}"
    if args.arquivo is None:
        args.arquivo = DATABASE / f"{series}.parquet"
    elif "@n_t" in args.arquivo.stem.lower() and args.arquivo.stem.lower() != series.lower():
        parser.error("O ativo ou a duração não confere com o nome do arquivo @N_t.")

    try:
        result, settings = run(args, parser)
        if args.grade:
            return
        summary = result if args.rapido else result.summary()
        is_pattern = args.estrategia == "pattern_rsi"
        if is_pattern:
            settings.update(
                ativo=args.ativo,
                estrategia=args.estrategia,
                minutos=args.minutos,
                inicio=args.inicio,
                fim=args.fim,
                arquivo=args.arquivo,
            )
        if is_pattern and not args.rapido:
            daily, annual = pattern.reports(result)
            summary.update(
                drawdown_maximo_diario=int(daily.drawdown.max()),
                max_abertas=int(daily.max_abertas.max()),
                ambiguas=int(result.trades.ambigua.sum()),
                capital_final=int(daily.capital.iat[-1]),
            )
        if args.salvar:
            report = {"parametros": settings, "resultado": summary}
            args.salvar.mkdir(parents=True, exist_ok=False)
            (args.salvar / "resumo.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
                encoding="utf-8",
            )
            if not args.rapido:
                result.trades.to_csv(
                    args.salvar / "operacoes.csv", index=False, float_format="%.2f"
                )
                result.curve.to_csv(args.salvar / "curva.csv", float_format="%.2f")
            if is_pattern and not args.rapido:
                daily.to_csv(args.salvar / "curva_diaria.csv")
                annual.to_csv(args.salvar / "anual.csv")
    except FileExistsError:
        parser.error(
            "A pasta de saída já existe. Escolha uma nova pasta para preservar os arquivos."
        )
    except (ValueError, OSError, ImportError) as exc:
        parser.error(str(exc))

    print(
        f"{args.ativo} | {args.estrategia}({settings['janela']}) | {args.minutos} min | "
        f"{summary['primeiro_dia']} a {summary['ultimo_dia']}"
    )
    print(
        f"Sessões {summary['sessoes']} | operações {summary['operacoes']} | "
        f"vencedoras {summary['vencedoras']}"
    )
    print(
        f"Bruto R$ {summary['bruto']:.2f} | taxas R$ {summary['taxas']:.2f} | "
        f"slippage R$ {summary['slippage']:.2f}"
    )
    print(
        f"Líquido R$ {summary['liquido']:.2f} | drawdown máximo R$ {summary['drawdown_maximo']:.2f}"
    )
    if summary["barras_faltantes_por_dia_excluido"]:
        print("Dias excluídos (barras faltantes):", summary["barras_faltantes_por_dia_excluido"])
    if is_pattern:
        print(
            f"DD diário R$ {summary['drawdown_maximo_diario']:.2f} | "
            f"máximo simultâneo {summary['max_abertas']} | ambíguas {summary['ambiguas']}"
        )
        if not args.rapido:
            print(annual.to_string())
    if args.salvar:
        print(f"Arquivos em {args.salvar}")


if __name__ == "__main__":
    main()
