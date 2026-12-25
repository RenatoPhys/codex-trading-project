"""Rodada local. Os dois estudos prioritários são executados antes dos demais."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from barras.dados import DATABASE
from . import sinais
from .amplitude import amplitude
from .experimento import executar, resumo
from .fontes import futuro, manifesto, recorte, sha
from .fragmentacao import vencimento
from .inferencia import bootstrap

H11 = Path("resultados/h28_carteira/diario.csv")


def comparar(nome, d, alt, descricao, atraso):
    ok = d.disponivel & alt.disponivel
    a, b = d[ok], alt[ok]
    if not len(a) or a.indeterminada.any() or b.indeterminada.any():
        return dict(estudo=nome, variante=descricao, atraso=atraso, comuns=len(a))
    return dict(estudo=nome, variante=descricao, atraso=atraso, comuns=len(a),
                operacoes=a.P.ne(0).sum(), op_variante=b.P.ne(0).sum(),
                mudancas=a.P.ne(b.P).sum(), P=a.P_6.sum(), P_variante=b.P_6.sum(),
                excesso=(a.P_6-a.B_6).sum(), excesso_variante=(b.P_6-b.B_6).sum(),
                inversoes_variante=b.P.eq(-b.B).mul(b.P.ne(0)).sum())


def correlacao(nome, d, ref, custo):
    g = d.loc[d.disponivel, [f"P_{custo}", "indeterminada"]].join(ref, how="inner")
    p = g.iloc[:, 0]
    if not len(g) or g.indeterminada.any():
        return dict(estudo=nome, comuns=len(g))
    negativos = g.liquido < 0
    cauda = g.liquido.nsmallest(int(np.ceil(len(g)*.05)))
    return dict(estudo=nome, comuns=len(g), inicio=g.index.min(), fim=g.index.max(),
                correlacao=g.liquido.corr(p), perdas_H11=negativos.sum(), H11_neg=g.liquido[negativos].sum(),
                P_nas_perdas=p[negativos].sum(), n_cauda=len(cauda), H11_cauda=cauda.sum(),
                P_cauda=p.loc[cauda.index].sum())


def criar_pasta(saida):
    saida.mkdir(parents=True, exist_ok=False)


def rodar(args):
    pasta = args.saida
    criar_pasta(pasta)
    dias = recorte()
    avaliacao = dias[dias.year >= 2020]
    pd.Series(dias, name="data").to_csv(pasta/"calendario.csv", index=False)
    info = manifesto(args, dias)
    win, info["WIN"] = futuro(args.m5, "WIN", dias)
    livros, resumos, comparacoes, causas, recon = {}, [], [], [], []
    alternativas = {}
    estudos = {}

    def salvar(df, nome, index=False):
        df.to_csv(pasta / (nome + ".csv"), index=index)

    if args.fita:
        print("Validando H42", flush=True)
        h, p, detalhes, cobertura = sinais.negocios(win, dias, args.fita)
        estudos["H42"] = h
        alternativas["placebo"] = ("H42", p)
        salvar(detalhes, "H42_residuos")
        salvar(cobertura, "H42_cobertura")
        v = vencimento(win, dias, args.fita)
        salvar(v, "H42_vencimento", True)
        for arq, nome in [(args.final, "final"), (args.original, "original")]:
            if arq:
                alternativas[nome] = ("H42", sinais.negocios(win, dias, arq)[0])
    if args.acoes:
        print("Validando H43", flush=True)
        acoes = pd.read_parquet(args.acoes)
        h, u, c = amplitude(win, dias, acoes)
        estudos["H43"] = h
        salvar(u, "H43_ranking")
        salvar(u[u.selecionado.eq(True)], "H43_universo")
        if "sem_previa" in acoes:
            campos = ["fonte", "sem_previa", "classe", "recebido", "documento"]
            primeira = acoes[(acoes.time.dt.hour == 10) & (acoes.time.dt.minute == 30)]
            extra = primeira.set_index(["ticker","emissor",primeira.time.dt.normalize()])[campos]
            c = c.join(extra, on=["ticker", "emissor", "data"], validate="1:1")
        salvar(c, "H43_componentes")
        alternativas["cinco_barras"] = ("H43", amplitude(win, dias, acoes, 5, u)[0])
        alt, u5, _ = amplitude(win, dias, acoes, 5)
        alternativas["cinco_reselecao"] = ("H43", alt)
        salvar(u5[u5.selecionado.eq(True)], "H43_universo_5")
        del acoes

    def simular(nome, s, barras, ativo, base=None):
        salvar(s, nome+"_sinais", True)
        for espera in (5, 10):
            d = executar(barras, s.loc[avaliacao], ativo, espera)
            arquivo = f"{nome}_{espera}"
            salvar(d, arquivo, True)
            if args.conferir and nome in ("H42", "H43"):
                antigo = sha(args.conferir / (arquivo+".csv"))
                novo = sha(pasta / (arquivo+".csv"))
                recon.append(dict(diario=arquivo, anterior=antigo, atual=novo, identico=antigo == novo))
            r = resumo(d, nome, ativo, espera)
            resumos.append(r)
            if base:
                comparacoes.append(comparar(base, livros[base, espera], d, nome, espera))
                continue
            livros[nome, espera] = d
            causas.append(d.groupby(["estado", "motivo"]).size().rename("dias").reset_index().assign(
                estudo=nome, atraso=espera))
            if nome == "H43":
                mensal = d.groupby(d.index.to_period("M")).agg(P=("P_6","sum"), B=("B_6","sum"),
                   beta_mediana=("beta","median"), beta_min=("beta","min"), beta_max=("beta","max"),
                   validos=("validos","mean"), disponiveis=("disponivel","sum"),
                   zeros_pct=("pct_zero","mean"), inversoes=("motivo", lambda x: x.eq("inversao").sum()),
                   concordancias=("motivo",lambda x: x.eq("concordancia").sum()),
                   indeterminadas=("indeterminada","sum"))
                mensal.loc[mensal.indeterminadas.gt(0) | mensal.disponiveis.eq(0), ["P", "B"]] = np.nan
                salvar(mensal.assign(excesso=mensal.P-mensal.B), arquivo+"_mensal", True)
            if nome == "H42":
                g = d[d.P.ne(0)].join(v.drop(columns=["contrato"]))
                g["bruto_venc"] = ((g[f"saida_{espera}"]-g[f"entrada_{espera}"])*g.P*.2).where(g[f"ok_{espera}"])
                g["P_venc"] = g.bruto_venc - 6
                g["B_venc"] = g.bruto_venc * g.P * g.B - 6
                salvar(g, arquivo+"_contrato", True)
        print("Simulado", nome, flush=True)
        salvar(pd.concat(resumos, ignore_index=True), "resumo")

    for nome, s in estudos.items():
        simular(nome, s, win, "WIN")
    for nome, (base, s) in alternativas.items():
        simular(nome, s, win, "WIN", base)
    if comparacoes:
        salvar(pd.DataFrame(comparacoes), "comparacoes")
    if recon:
        salvar(pd.DataFrame(recon), "reconciliacao")
        if not all(r["identico"] for r in recon):
            raise ValueError("Divergência entre rodadas")
    if not args.prioritarios:
        simular("H40", sinais.persistencia(win, dias), win, "WIN")
        wdo, info["WDO"] = futuro(args.m5, "WDO", dias)
        simular("H41", sinais.retencao(wdo, dias), wdo, "WDO")
        principais = {k: v for (k, a), v in livros.items() if a == 5}
        limites = pd.concat([bootstrap(principais, b) for b in [10, 5, 20]], ignore_index=True)
        salvar(limites, "limites")
        info["excluidas"] = sorted(set(["H42","H43","H40","H41"])-set(limites.get("estudo", [])))
        if H11.exists():
            info["fontes"][str(H11.resolve())] = sha(H11)
            ref = pd.read_csv(H11, parse_dates=["data"]).query(
                "versao=='maxima' and custo=='estresse' and carteira=='H11'").set_index("data", verify_integrity=True)
            salvar(pd.DataFrame([correlacao(k, v, ref.liquido, 21 if k=="H41" else 6)
                                 for k,v in principais.items()]), "H11")
    if causas:
        salvar(pd.concat(causas, ignore_index=True), "exclusoes")
    info["diarios"] = {k+"_"+str(a): sha(pasta / f"{k}_{a}.csv") for k,a in livros}
    (pasta / "manifesto.json").write_text(json.dumps(info, ensure_ascii=False, indent=2, default=str), encoding="utf8")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--m5", type=Path, default=DATABASE)
    for nome in ["fita", "acoes", "final", "original", "conferir"]:
        p.add_argument("--"+nome, type=Path)
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--prioritarios", action="store_true")
    rodar(p.parse_args())


if __name__ == "__main__":
    main()
