"""Auditoria local das rodadas WIN e WDO. Preserva as pastas originais."""

import argparse
import hashlib
import json
import platform
import re
import sys
from datetime import datetime
from pathlib import Path

import numba
import numpy as np
import pandas as pd
import pyarrow

from barras.auditoria import BLOCKS, REPLICAS, SEED, STRESS, archive, check_pilot, diagnostico, read_json
from barras.dados import load_bars
from barras.fabrica import USES_WIN, validate
from barras.lotes import Lotes
from barras.reexecucao import replay


def rounds(root):
    folders = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.endswith(".part")
                     and re.match(r"^h(1[4-9]|2[0-6])(_|$)", p.name, re.I))
    pilot, expanded = root / "h14_win_m5", root / "h14_amplo"
    if pilot in folders and expanded in folders:
        check_pilot(pilot, expanded)
        folders.remove(pilot)
        print("Piloto H14 verificado nos cinco CSVs e contado uma vez.", flush=True)
    return folders


def sources(plans, folder):
    periods = {validate(p)[:2] + (p["primeiro_teste"],) for p in plans}
    if len(periods) != 1:
        raise ValueError("Use planos do mesmo período e primeiro ano de teste.")
    if not folder:
        return None
    start, end, _ = periods.pop()
    assets = {p.get("ativo", "WIN") for p in plans}
    if any(USES_WIN & p["estrategias"].keys() for p in plans):
        assets.add("WIN")
    prices = {}
    for asset in sorted(assets):
        bars = load_bars(folder / f"{asset}@N_t5.parquet", start, end)
        prices[asset] = Lotes(bars, asset).bars
    return prices


def save(table, out, name, index=False):
    table.to_csv(out / f"{name}.csv", index=index, encoding="utf-8-sig", mode="x")


def coverage(prices):
    """Alertas entre observações de cada sessão, sem supor um calendário de negociação."""
    frames = []
    for symbol, frame in prices.items():
        stamps = frame.index.to_series()
        days = stamps.groupby(frame.index.normalize()).agg(["min", "max", "size"])
        intervals = (days["max"] - days["min"]) // pd.Timedelta(minutes=5)
        days["intervalos_ausentes"] = intervals + 1 - days["size"]
        frames.append(days.assign(ativo=symbol).rename_axis("data").reset_index())
    return pd.concat(frames, ignore_index=True)


def audit(folders, m5, rerun, target):
    if not folders or len(set(f.name for f in folders)) != len(folders):
        raise ValueError("Informe rodadas concluídas com nomes distintos.")
    if rerun and not m5:
        raise ValueError("--reexecutar requer --m5.")
    out = target.with_name(target.name + ".part")
    if target.exists() or out.exists():
        raise FileExistsError("Escolha outra pasta de saída.")
    plans = [read_json(f / "plano.json") for f in folders]
    prices = sources(plans, m5)
    out.mkdir(parents=True, exist_ok=False)
    if prices:
        save(coverage(prices), out, "cobertura_m5")
    code = [Path(__file__), *sorted(Path(__file__).parent.joinpath("barras").glob("*.py"))]
    method = dict(python=platform.python_version(), numpy=np.__version__, pandas=pd.__version__,
                  pyarrow=pyarrow.__version__, numba=numba.__version__, comando=sys.argv,
                  custos=STRESS, replicas=REPLICAS, blocos=BLOCKS, semente=SEED,
                  criterio="LI95 simultâneo unilateral, máximo centrado, erro bootstrap fixo. Primário B10.",
                  codigo_sha256=hashlib.sha256(b"".join(p.read_bytes() for p in code)).hexdigest(),
                  m5_verificado=bool(prices), reexecucao=rerun, rodadas={},
                  limites="Desenvolvimento. Zeragem observada. Sem calendário independente, rolagem, "
                          "margem ou H27. O ajuste é condicional às curvas de cada versão.")
    metadata, curves, scenarios, effects = [], [], {}, []
    for f, plan in zip(folders, plans):
        print("Conferindo", f.name, flush=True)
        meta, daily, tables = archive(f, prices)
        if curves and not daily.index.equals(curves[0].index):
            raise ValueError(f"Datas de teste divergentes em {f}.")
        metadata.append(meta)
        curves.append(daily)
        method["rodadas"][f.name] = dict(configuracoes=sum(validate(plan)[2].values()),
            politicas=len(meta), origem=read_json(f / "origem.json"), plano=plan)
        if rerun:
            for ident, rows, paths in replay(f.name, plan, prices, tables):
                if not np.array_equal(paths["legado", "congelada"], daily[ident]):
                    raise ValueError(f"Diário legado divergente em {ident}.")
                for key, series in paths.items():
                    scenarios.setdefault(key, {})[ident] = series
                effects.append(pd.DataFrame(rows).assign(politica=ident))
    matrix = pd.concat(curves, axis=1)
    method.update(pregoes=len(matrix), primeiro=str(matrix.index[0]), ultimo=str(matrix.index[-1]),
                  configuracoes=sum(r["configuracoes"] for r in method["rodadas"].values()),
                  politicas=matrix.shape[1])

    def report(data):
        result = diagnostico(data)
        result["curva_repetida"] = data.T.duplicated(keep=False)
        return result.rename_axis("politica")

    base = pd.concat(metadata).join(report(matrix)).rename_axis("politica")
    save(base, out, "diagnostico", True)
    save(matrix.rename_axis("data"), out, "diario", True)
    if rerun:
        all_effects = pd.concat(effects, ignore_index=True)
        save(all_effects, out, "efeitos")
        diagnostics, quarters = [], []
        cache = {}
        for (version, selection), data in scenarios.items():
            current = pd.DataFrame(data, index=matrix.index)
            if not current.columns.equals(matrix.columns):
                raise ValueError("Universo incompleto na reexecução.")
            fingerprint = hashlib.sha256(current.to_numpy().tobytes()).digest()
            if fingerprint not in cache:
                cache[fingerprint] = report(current)
            result = cache[fingerprint].assign(versao=version, selecao=selection)
            diagnostics.append(result.reset_index())
            totals = current.groupby(current.index.to_period("Q")).sum()
            quarters.append(totals.rename_axis("trimestre").reset_index().assign(
                versao=version, selecao=selection))
            if version in ("maxima", "minima"):
                save(current.rename_axis("data"), out, f"diario_{version}_{selection}", True)
        diagnostic = pd.concat(diagnostics, ignore_index=True)
        totals = all_effects[all_effects.ano == "Total"].copy()
        totals = totals.join(base[["ativo", "estrategia", "limite", "minutos"]], on="politica")
        totals = totals[totals.custo_total == totals.ativo.map(STRESS)]
        totals["folga"] = totals.custo_equilibrio - totals.custo_total
        keys = ["politica", "versao", "selecao", "liquido"]
        combined = diagnostic.merge(totals, on=keys, validate="one_to_one", how="left")
        if combined.custo_total.isna().any():
            raise ValueError("Resultados e inferência não reconciliam.")
        save(combined.drop(columns=["ano", "parametros"]), out, "diagnostico_execucao")
        save(pd.concat(quarters, ignore_index=True), out, "trimestres")
    (out / "metodo.json").write_text(json.dumps(method, indent=2, ensure_ascii=False), encoding="utf-8")
    out.rename(target)
    print(f"{len(base)} políticas em {len(matrix)} datas. Resultados em {target}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Executa as regressões sintéticas com pytest.")
    parser.add_argument("--m5", type=Path, help="Diretório com séries @N em M5 para conferir os hashes.")
    parser.add_argument("--rodadas", type=Path, nargs="+", help="Pastas completas. Padrão H14 a H26.")
    parser.add_argument("--reexecutar", action="store_true", help="Compara execução e seleção anual.")
    parser.add_argument("--salvar", type=Path, default=Path("resultados") /
                        datetime.now().strftime("auditoria_%Y%m%d_%H%M%S"))
    args = parser.parse_args()
    if args.demo:
        import pytest
        raise SystemExit(pytest.main(["-q", *[f"tests/test_{name}.py" for name in (
            "auditoria", "reexecucao", "extremos_m5", "execucao_auditada", "relatorios_auditoria")]]))
    try:
        audit(args.rodadas or rounds(Path("resultados/fabrica")), args.m5, args.reexecutar, args.salvar)
    except (ValueError, OSError, KeyError, AssertionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
