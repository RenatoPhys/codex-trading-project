"""Interface de linha de comando. Execute python -m barras --help."""

import argparse
import json
from datetime import date
from pathlib import Path

from .dados import DATABASE, load_bars
from .estrategias import donchian, rsi_trend
from .motor import STEPS, backtest


STRATEGIES = {"donchian": (donchian, 20), "rsi": (rsi_trend, 14)}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Backtest intradiário. Decida no fechamento e execute na próxima abertura.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("ativo", choices=STEPS, type=str.upper)
    parser.add_argument("--arquivo", type=Path, help="CSV ou Parquet. Padrão em ../00.database")
    parser.add_argument("--inicio", type=date.fromisoformat, metavar="AAAA-MM-DD")
    parser.add_argument("--fim", type=date.fromisoformat, metavar="AAAA-MM-DD")
    parser.add_argument("--minutos", type=int, default=5, help="Duração das barras da fonte")
    parser.add_argument("--abertura", default="09:00", help="Primeira abertura usada")
    parser.add_argument("--zeragem", default="17:00", help="Abertura para encerrar posições")
    parser.add_argument("--estrategia", choices=STRATEGIES, default="donchian", help="Sinal")
    parser.add_argument("--janela", type=int, help="Barras do indicador (Donchian 20, RSI 14)")
    parser.add_argument("--contratos", type=int, default=1, help="Quantidade fixa")
    parser.add_argument("--taxa", type=float, required=True, help="R$ por lado e contrato")
    parser.add_argument("--slippage", type=int, required=True, help="Passos adversos por lado")
    parser.add_argument("--pular-incompletos", action="store_true", help="Excluir dias com lacunas")
    parser.add_argument("--salvar", type=Path, metavar="PASTA", help="Nova pasta para JSON e CSVs")
    args = parser.parse_args(argv)

    strategy, default_window = STRATEGIES[args.estrategia]
    if args.janela is None:
        args.janela = default_window
    series = f"{args.ativo}@N_t{args.minutos}"
    if args.arquivo is None:
        args.arquivo = DATABASE / f"{series}.parquet"
    elif "@n_t" in args.arquivo.stem.lower() and args.arquivo.stem.lower() != series.lower():
        parser.error("O ativo ou a duração não confere com o nome do arquivo @N_t.")

    def signal(day):
        if args.janela >= len(day):
            raise ValueError(
                f"Janela grande demais para a sessão. Máximo de {len(day) - 1} barras."
            )
        return strategy(day, args.janela)

    try:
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
        summary = result.summary()
        if args.salvar:
            settings = {k: v for k, v in vars(args).items() if k != "salvar"}
            report = {"parametros": settings, "resultado": summary}
            args.salvar.mkdir(parents=True, exist_ok=False)
            (args.salvar / "resumo.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
                encoding="utf-8",
            )
            result.trades.to_csv(args.salvar / "operacoes.csv", index=False, float_format="%.2f")
            result.curve.to_csv(args.salvar / "curva.csv", float_format="%.2f")
    except FileExistsError:
        parser.error(
            "A pasta de saída já existe. Escolha uma nova pasta para preservar os arquivos."
        )
    except (ValueError, OSError, ImportError) as exc:
        parser.error(str(exc))

    print(
        f"{args.ativo} | {args.estrategia}({args.janela}) | {args.minutos} min | "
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
    if result.skipped:
        print("Dias excluídos (barras faltantes):", result.skipped)
    if args.salvar:
        print(f"Arquivos em {args.salvar}")


if __name__ == "__main__":
    main()
