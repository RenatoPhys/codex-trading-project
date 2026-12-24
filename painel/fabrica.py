"""Consolidação das rodadas WIN e WDO já gravadas para o painel."""

import csv
import json
from collections import defaultdict
from datetime import date
from itertools import groupby
from math import isclose
from pathlib import Path


def _linhas(arquivo):
    with arquivo.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def _chave(row):
    return row["estrategia"], row["limite"]


def _custo(valor):
    numero = float(valor)
    if not numero.is_integer():
        raise ValueError(f"Custo em reais inteiros esperado, recebido {valor}.")
    return int(numero)


def _metricas(row):
    return dict(
        liquido=float(row["liquido"]), dd=float(row["drawdown"]),
        operacoes=int(row["operacoes"]), pico=int(row["pico_contratos"]),
    )


def _conferir_triagem(nome, registro, resumo, custo, base, estresse):
    if custo not in (base, estresse):
        return
    sufixo = "" if custo == base else "_estresse"
    campos = ["liquido", "drawdown", "anos_positivos"]
    if custo == base:
        campos += ["anos_ativos", "pico_contratos", "descartados", "media_por_operacao", "lucro_dd"]
    for campo in campos:
        a, b = registro[campo + sufixo], resumo[campo]
        if a != b and (not a or not b or not isclose(float(a), float(b))):
            raise ValueError(f"{nome} {_chave(resumo)} R$ {custo}: {campo} difere da triagem.")
    for campo in ("inicio", "fim", "operacoes"):
        if registro[campo] != resumo[campo]:
            raise ValueError(f"{nome} {_chave(resumo)} R$ {custo}: {campo} difere da triagem.")


def _series(pasta, cenarios, datas, base):
    # O CSV contém um bloco cronológico por cenário e custo, com a base primeiro.
    def bloco(row):
        return _chave(row), str(_custo(row["custo_total"]))

    vistos = set()
    for (chave, custo), linhas in groupby(_linhas(pasta / "diario.csv"), bloco):
        cenario = cenarios[chave]
        resumo = cenario["custos"][custo]
        registros = list(linhas)
        dias = [r["data"] for r in registros]
        if not datas:
            datas.extend(date.fromisoformat(d).isoformat() for d in dias)
            if datas != sorted(set(datas)):
                raise ValueError(f"{pasta.name}: datas repetidas ou fora de ordem.")
        if dias != datas or (chave, custo) in vistos:
            raise ValueError(f"{pasta.name} {chave} R$ {custo}: calendário divergente.")
        vistos.add((chave, custo))
        valores = [float(r["liquido"]) for r in registros]
        contagem = [int(r["operacoes"]) for r in registros]
        if custo == str(base):
            cenario["diario"] = [int(v) if v.is_integer() else v for v in valores]
            cenario["contagem"] = contagem
        extra = int(custo) - base
        if (
            sum(valores) != resumo["liquido"]
            or sum(contagem) != resumo["operacoes"]
            or contagem != cenario["contagem"]
            or any(v != b - extra * n for v, b, n in zip(valores, cenario["diario"], contagem))
        ):
            raise ValueError(f"{pasta.name} {chave} R$ {custo}: divergência no diário.")
    if vistos != {(k, custo) for k, c in cenarios.items() for custo in c["custos"]}:
        raise ValueError(f"{pasta.name}: faltam séries de custo.")


def _rodada(root, nome, triagem, datas):
    pasta = root / "resultados" / "fabrica" / nome
    plano = json.loads((pasta / "plano.json").read_text(encoding="utf-8-sig"))
    origem = json.loads((pasta / "origem.json").read_text(encoding="utf-8-sig"))
    ativo = origem["serie"].split()[0]
    base = _custo(origem["custo_base"])
    custos = {str(base + _custo(extra)) for extra in [0, *plano["extras"]]}
    registros = {_chave(r): r for r in triagem}
    estresses = {_custo(r["custo_total_estresse"]) for r in triagem}
    if len(registros) != len(triagem) or len(estresses) != 1:
        raise ValueError(f"{nome}: triagem duplicada ou custo de estresse inconsistente.")
    estresse = estresses.pop()
    if str(estresse) not in custos or any(_custo(r["custo_total"]) != base for r in triagem):
        raise ValueError(f"{nome}: custos da triagem incompatíveis com a simulação.")
    cenarios = {
        _chave(r): dict(nome=r["estrategia"], limite=r["limite"], status=r["triagem"],
                        custos={}, testes=0, elegiveis=0, melhorTreino=None)
        for r in triagem
    }
    # A grade se repete a cada corte anual. Contar cada combinação uma única vez.
    grades = defaultdict(set)
    escolhas = {}
    for r in _linhas(pasta / "treino.csv"):
        ano = int(r["ano_teste"])
        grades[ano].add((_chave(r), r["parametros"]))
        c = cenarios[_chave(r)]
        c["testes"] += 1
        c["elegiveis"] += int(r["elegivel"] == "True")
        if c["melhorTreino"] is None or float(r["liquido"]) > c["melhorTreino"]:
            c["melhorTreino"] = float(r["liquido"])
        if r["escolhida"] == "True":
            escolhas[_chave(r), ano] = json.loads(r["parametros"])
    grade = grades[plano["primeiro_teste"]]
    if not grade or any(g != grade for g in grades.values()) or {k for k, _ in grade} != set(cenarios):
        raise ValueError(f"{nome}: divergência entre treinos e triagem.")

    for r in _linhas(pasta / "resumo.csv"):
        chave, custo = _chave(r), _custo(r["custo_total"])
        if chave not in registros or str(custo) in cenarios[chave]["custos"]:
            raise ValueError(f"{nome} {chave} R$ {custo}: cenário ausente ou repetido.")
        _conferir_triagem(nome, registros[chave], r, custo, base, estresse)
        cenarios[chave]["custos"][str(custo)] = dict(
            **_metricas(r), descartados=int(r["descartados"]),
            positivos=int(r["anos_positivos"]), ativos=int(r["anos_ativos"]), anual=[],
        )
    if any(set(c["custos"]) != custos for c in cenarios.values()):
        raise ValueError(f"{nome}: custos do resumo divergem do plano.")
    for r in _linhas(pasta / "anual.csv"):
        chave, ano = _chave(r), int(r["ano"])
        parametros = json.loads(r["parametros"] or "null")
        if parametros != escolhas.get((chave, ano)):
            raise ValueError(f"{nome} {chave} {ano}: seleção anual difere do treino.")
        resumo = cenarios[chave]["custos"][str(_custo(r["custo_total"]))]
        resumo["anual"].append(dict(ano=ano, **_metricas(r), parametros=parametros))

    _series(pasta, cenarios, datas, base)
    anos = sorted({int(d[:4]) for d in datas})
    for chave, cenario in cenarios.items():
        if int(registros[chave]["anos_teste"]) != len(anos):
            raise ValueError(f"{nome} {chave}: período da triagem diverge do diário.")
        for custo, total in cenario["custos"].items():
            anual = total["anual"]
            total["operados"] = sum(a["operacoes"] > 0 for a in anual)
            if (
                [a["ano"] for a in anual] != anos
                or sum(a["parametros"] is not None for a in anual) != total["ativos"]
                or any(a["operacoes"] and a["parametros"] is None for a in anual)
                or sum(a["liquido"] for a in anual) != total["liquido"]
                or sum(a["operacoes"] for a in anual) != total["operacoes"]
            ):
                raise ValueError(f"{nome} {chave} R$ {custo}: divergência no anual.")
    return dict(
        id=nome.split("_")[0].upper(), pasta=pasta.relative_to(root).as_posix(),
        ativo=ativo, base=base, estresse=estresse,
        plano=plano, configuracoes=len(grade), cenarios=list(cenarios.values()),
    )


def fabrica(root: Path) -> dict:
    """Lista as rodadas da triagem com um calendário comum e líquidos no custo de cada ativo."""
    evidencias = root / "historico/2026-12-23/evidencias"
    datas, rodadas = [], []
    for ativo, arquivo in (("WIN", "triagem.csv"), ("WDO", "triagem_wdo.csv"),
                           ("WDO", "triagem_tempos.csv"), ("WDO", "triagem_fluxo.csv")):
        if ativo == "WDO" and not (evidencias / arquivo).exists():
            continue
        grupos = defaultdict(list)
        for r in _linhas(evidencias / arquivo):
            grupos[r["rodada"]].append(r)
        for nome, linhas in sorted(grupos.items()):
            rodada = _rodada(root, nome, linhas, datas)
            if rodada["ativo"] != ativo:
                raise ValueError(f"{nome}: ativo não corresponde à triagem de {ativo}.")
            rodadas.append(rodada)
    return dict(datas=datas, rodadas=rodadas, mix=_mix(evidencias, datas, rodadas),
                h39=_impulso(root, datas, rodadas))


def _impulso(root, datas, rodadas):
    """Confere as duas janelas da H39 contra a H24 e os diários da própria rodada."""
    pasta = root / "resultados/concentracao/h39_001"
    if not pasta.is_dir():
        return None
    h24 = next((r for r in rodadas if r["id"] == "H24"), None)
    original = next((c for c in h24["cenarios"] if c["nome"] == "impulso"
                     and c["limite"] == "1"), None) if h24 else None
    if not original:
        raise ValueError("A H39 exige o impulso da H24 com limite de uma posição.")
    modos = ("sem_K", "K60", "K120")
    custos = original["custos"]
    anos = list(dict.fromkeys(d[:4] for d in datas))
    resumo = {}
    for r in _linhas(pasta / "resumo.csv"):
        chave = (r["custo"], r["ano"], r["modo"])
        if chave in resumo:
            raise ValueError(f"H39 duplicada em {chave}.")
        resumo[chave] = {k: int(r[k]) for k in ("operacoes", "bruto", "liquido", "dd", "delta")}
    if set(resumo) != {(c, a, m) for c in custos for a in [*anos, "Total"] for m in modos}:
        raise ValueError("Combinações de anos, custos ou filtros divergentes na H39.")
    diarios = {c: [] for c in custos}
    for r in _linhas(pasta / "diario.csv"):
        diarios[r["custo"]].append(r)
    grupos = {}
    for custo, controle in custos.items():
        dias = diarios[custo]
        if [r["data"] for r in dias] != datas:
            raise ValueError(f"Calendário da H39 divergente a R$ {custo}.")
        series = [[int(r[m]) for r in dias] for m in modos]
        extra = int(custo) - h24["base"]
        if series[0] != [v - extra*n for v, n in zip(original["diario"], original["contagem"])]:
            raise ValueError("O diário sem filtro diverge da H24.")
        linhas = {}
        for ano in [*anos, "Total"]:
            itens = [resumo[custo, ano, m] for m in modos]
            ref = controle if ano == "Total" else next(a for a in controle["anual"] if str(a["ano"]) == ano)
            if any(itens[0][k] != ref[k] for k in ("operacoes", "liquido", "dd")):
                raise ValueError(f"Referência H24 divergente em {ano} a R$ {custo}.")
            for modo, item, serie in zip(modos, itens, series):
                liquido = sum(v for d, v in zip(datas, serie) if ano == "Total" or d[:4] == ano)
                if (item["liquido"] != liquido or item["delta"] != liquido - itens[0]["liquido"]
                        or item["bruto"] - int(custo)*item["operacoes"] != liquido
                        or item["dd"] < 0 or item["operacoes"] < 0):
                    raise ValueError(f"Divergência na H39 em {ano}, {modo}, R$ {custo}.")
            linhas[ano] = itens
        grupos[custo] = dict(series=series, resumo=linhas)
    return dict(custos=grupos, estresse=str(h24["estresse"]), pasta=pasta.relative_to(root).as_posix())


def _mix(evidencias, datas, rodadas):
    """Confere a soma das curvas antes de publicar os DD intradiários das composições."""
    if not (evidencias / "pares_wdo.csv").exists():
        return None
    win = list(_linhas(evidencias / "base_win.csv"))
    if [r["data"] for r in win] != datas:
        raise ValueError("Calendário da combinada H11 diverge da fábrica.")
    series = {r["id"] + "/" + c["nome"]: c for r in rodadas if r["plano"].get("minutos", 5) > 5
              for c in r["cenarios"] if c["custos"]["11"]["liquido"] > 0}
    info = {}
    for cost, field in (("11", "win"), ("21", "win_estresse")):
        info[cost] = dict(win=[int(r[field]) for r in win], testes={})
    for file in ("carteira_wdo.csv", "carteira_fluxo.csv", "pares_wdo.csv"):
        for row in _linhas(evidencias / file):
            if "a" in row:
                keys = sorted([row["a"], row["b"]])
            else:
                keys = [row["rodada"][:3].upper() + "/" + row["estrategia"]]
                if keys[0] not in series:
                    continue
            cost = row.get("custo_wdo", row.get("custo"))
            entry = info[cost]
            net = sum(series[k]["custos"][cost]["liquido"] for k in keys)
            if sum(entry["win"]) != int(row["win"]) or sum(entry["win"]) + net != int(row["carteira"]):
                raise ValueError(f"Carteira inconsistente em {keys}.")
            entry["dd"] = int(row["dd_win"])
            entry["testes"]["+".join(keys)] = dict(
                dd=int(row["dd_carteira"]), aporte=int(row["aporte_perdas"]),
                corr=float(row.get("corr", row.get("correlacao"))), ddWdo=int(row["dd_wdo"]),
                semDez=int(row["sem_dez"]), pico=int(row.get("pico_wdo", 1)),
            )
    size = len(series)
    if any(len(item["testes"]) != size * (size + 1) // 2 for item in info.values()):
        raise ValueError("Faltam alternativas de composição WIN + WDO.")
    return info
