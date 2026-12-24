"""Fontes locais do índice de pesquisa e dos estudos H11 e H13."""

import csv
import re
from datetime import date
from itertools import accumulate
from pathlib import Path


def _linhas(arquivo):
    with arquivo.open(encoding="utf-8-sig", newline="") as entrada:
        yield from csv.DictReader(entrada, delimiter=";")


def _texto(celula):
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", celula).replace("`", "").replace("**", "")


def _estudos(indice):
    estudos = []
    for linha in indice.read_text(encoding="utf-8-sig").splitlines():
        if not linha.lstrip().startswith("| [H"):
            continue
        referencia, pergunta, resultado = map(str.strip, linha.strip().strip("|").split("|"))
        link = re.fullmatch(r"\[(H\d+)\]\(([^)]+)\)", referencia)
        if not link:
            raise ValueError(f"Referência inválida no histórico: {referencia}")
        estudos.append({
            "id": link[1],
            "pergunta": _texto(pergunta),
            "resultado": _texto(resultado),
            "link": "historico/" + link[2],
        })
        painel = {"H38": "comparar_wdo.html", "H39": "h39.html"}.get(link[1])
        if painel:
            local = (indice.parent / link[2].split("#")[0]).with_name(painel).resolve()
            if indice.parent.resolve() in local.parents and local.is_file():
                estudos[-1]["painel"] = local.relative_to(indice.parent.parent.resolve()).as_posix()
    return sorted(estudos, key=lambda estudo: int(estudo["id"][1:]))


def _limites(capital, resumo):
    # Em H13 o capital inclui a base de R$ 5.000 uma única vez, sem reinício anual.
    dias = list(_linhas(capital))
    datas = [date.fromisoformat(dia["data"]).isoformat() for dia in dias]
    if not datas or datas != sorted(set(datas)):
        raise ValueError("H13 exige datas únicas em ordem crescente.")
    series = []
    for linha in _linhas(resumo):
        if linha["ano"] != "Total":
            continue
        nome = linha["estrategia"]
        curva = [int(dia[nome]) - 5000 for dia in dias]
        liquido = int(linha["liquido"])
        saldos = [0, *curva]
        dd_dia = max(pico - saldo for pico, saldo in zip(accumulate(saldos, max), saldos))
        if curva[-1] != liquido or dd_dia != int(linha["dd_diario"]):
            raise ValueError(f"H13, {nome}: a curva diária diverge do resumo.")
        series.append({
            "nome": nome,
            "curva": curva,
            "liquido": liquido,
            "dd": int(linha["dd_5min"]),
            "ddDia": dd_dia,
            "pico": int(linha["max_abertas"]),
            "operacoes": int(linha["operacoes"]),
            "descartados": int(linha["descartados"]),
        })
    if sorted(s["nome"] for s in series) != sorted(set(dias[0]) - {"data"}):
        raise ValueError("H13 contém cenários diferentes no capital diário e no resumo.")
    return {"datas": datas, "series": series}


def acervo(root: Path) -> dict:
    """Lê os artefatos já gerados. Os custos de H11 incluem o custo base."""
    historico = root / "historico"
    evidencias = historico / "2026-12-23" / "evidencias"
    capital = root / "resultados" / "win_limites" / "capital_diario.csv"
    return {
        "ativos": _ativos(evidencias),
        "estudos": _estudos(historico / "README.md"),
        "limites": _limites(capital, evidencias / "limites.csv"),
        "wf": [
            {
                "ano": linha["ano"],
                "custo": int(linha["custo_total"]),
                "liquido": int(linha["liquido"]),
                "dd": int(linha["dd_5min"]),
                "operacoes": int(linha["operacoes"]),
            }
            for linha in _linhas(evidencias / "cenarios.csv")
            if linha["selecao"] == "walk_forward" and linha["execucao"] == "abertura_toque_gap"
        ],
    }


def _ativos(evidencias):
    """Importa apenas metadados de fontes disponíveis, sem ler as bases de mercado."""
    catalogo = []
    for name in ("parquet", "sqlite", "ticks"):
        path = evidencias / f"ativos_{name}.csv"
        if not path.exists():
            continue
        with path.open(encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file):
                if not row["inicio"] or not row["fim"]:
                    continue
                catalogo.append({
                    **{k: row[k] for k in ("ativo", "serie", "fonte", "tempo", "inicio", "fim")},
                    "linhas": int(row.get("linhas") or 0),
                    "particoes": int(row.get("particoes") or 0),
                    "duplicatas": int(row.get("duplicatas_amostra") or 0),
                })
    return catalogo
