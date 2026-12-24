"""V1–V5, estudo retrospectivo de horizonte fixo. Ver planos/volume_v1.json."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
from datetime import datetime
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import pyarrow

from .auditoria import diagnostico
from .contrastes_volume import contrastes
from .horizonte_volume import cobertura, executar, conferir, resumir
from .fabrica import signal_grid
from .lotes import Lotes
from .volume import carregar, calendario, assinatura, verificar

RAIZ = Path(__file__).resolve().parents[1]
PLANO = RAIZ / "planos/volume_v1.json"
PLANO_REGISTRADO = "760aab201e5c1ad44f909ca82fcc0888f2fbf249e90b17d74905282d88ac4297"
FONTES = Path("resultados/volume/fontes_ticks_001/reconciliacao")


def gravar(pasta, nome, valor):
    with (pasta / nome).open("x", encoding="utf-8") as f:
        json.dump(valor, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ler_plano(path):
    plano = json.loads(path.read_text(encoding="utf-8-sig"))
    if hashlib.sha256(json.dumps(plano, sort_keys=True).encode()).hexdigest() != PLANO_REGISTRADO:
        raise ValueError("Esta versão executa somente a especificação registrada.")
    return plano


def preparar(plano, negocios=None):
    dias = calendario()
    precos, volumes, origens = {}, {}, {}
    for ativo in ("WDO", "WIN"):
        precos[ativo], volumes[ativo], origens[ativo] = carregar(ativo)
        print(ativo, origens[ativo], flush=True)
    dados, masks = {}, {}
    motores = {k: Lotes(p, k) for k, p in precos.items()}
    fontes = (precos, volumes, dias, negocios)
    for nome, regra in plano["regras"].items():
        ativo = regra[0]
        dados[nome], _ = next(signal_grid(motores[ativo], plano, nome, fontes_volume=fontes))
        for atraso in plano["atrasos_min"]:
            masks[nome, atraso] = cobertura(dados[nome], precos[ativo], regra, atraso)
        c = masks[nome, 0]
        print(nome, *regra[:4], "SP | primeira janela válida", c.index[c.sinal_valido].min(),
              "| válidas", c.sinal_valido.sum(), "| avaliação",
              c.loc[plano["avaliacao"]:].motivo.value_counts().to_dict(), flush=True)
    # Congelar a máscara antes de ler os preços de execução.
    comum = pd.DataFrame({k: masks[k, 0].elegivel for k in plano["principais"]}).all(axis=1)
    comum &= dias >= pd.Timestamp(plano["avaliacao"])
    for c in masks.values():
        c["comum"] = comum
    print("Pregões comuns em avaliação", comum.sum(), flush=True)
    return precos, volumes, origens, dados, masks, comum


def comparar(plano, precos, dados, masks, comum, pasta):
    inic = plano["avaliacao"]
    totais, anuais, diarios, operacoes, estresse = [], [], [], [], {}
    for nome, regra in plano["regras"].items():
        ativo = regra[0]
        t = dados[nome].loc[inic:]
        if not t.candidata.notna().any():
            continue
        for atraso in plano["atrasos_min"]:
            c = masks[nome, atraso].loc[inic:]
            for custo, d, livro, marcas in executar(t, c, precos[ativo], regra, atraso,
                                                   plano["custo_centavos"][ativo]):
                conferir(nome, d, custo)
                d["comum"] = comum.loc[inic:]
                diarios.append(d.assign(regra=nome))
                operacoes.append(livro.assign(regra=nome))
                if not atraso and custo == plano["estresse_centavos"][ativo]:
                    estresse[nome] = d
                recortes = {"par": d.elegivel}
                if nome in plano["principais"]:
                    recortes["comum"] = d.comum & d.elegivel
                for recorte, usar in recortes.items():
                    chave = dict(regra=nome, amostra=recorte, atraso_min=atraso, custo_centavos=custo)
                    totais.append(dict(**chave, **resumir(d, marcas, usar)))
                    for ano in sorted(t.index.year.unique()):
                        anuais.append(dict(**chave, ano=ano, **resumir(
                            d, marcas, usar & (t.index.year == ano))))
    df = pd.concat(diarios).sort_values(["regra", "atraso_min", "custo_centavos", "data"])
    df.to_csv(pasta / "diario.csv")
    pd.concat(operacoes).sort_values(["regra", "entrada", "cenario_centavos", "livro"]).to_csv(
        pasta / "operacoes.csv")
    mudancas = pd.concat([f.assign(regra=k) for k, f in estresse.items()])
    mudancas.loc[~mudancas.mudanca.isin(["coincide", "indisponivel"])].to_csv(pasta / "mudancas.csv")
    mudancas.groupby(["regra", "mudanca"], sort=False).agg(
        dias=("P", "size"), apurados=("delta", "count"),
        contribuicao=("delta", lambda x: x.sum(min_count=1))).to_csv(pasta / "atribuicao.csv")
    pd.DataFrame(anuais).to_csv(pasta / "anual.csv", index=False)
    m = pd.DataFrame({f"{k}_{v}": estresse[k].loc[estresse[k].comum, v]
                      for k in plano["principais"] for v in ("P", "delta")})
    m.to_csv(pasta / "matriz.csv")
    diag = diagnostico(m).rename_axis("serie")
    diag.to_csv(pasta / "diagnostico.csv")
    resumo = pd.DataFrame(totais)
    for k in plano["principais"]:
        atual = (resumo.regra.eq(k) & resumo.amostra.eq("comum") & resumo.atraso_min.eq(0)
                 & resumo.custo_centavos.eq(plano["estresse_centavos"][plano["regras"][k][0]]))
        for v in ("P", "delta"):
            for b in plano["blocos"]:
                resumo.loc[atual, f"li95_{v}_b{b}"] = diag.at[f"{k}_{v}", f"li95_dia_b{b}"]
    resumo.to_csv(pasta / "resumo.csv", index=False)
    return estresse, resumo


def registrar(pasta, plano, origens, dados, masks, comum, args):
    pasta.mkdir(parents=True, exist_ok=False)
    gravar(pasta, "plano.json", plano)
    pd.concat([d.assign(regra=k) for k, d in dados.items()]).to_csv(pasta / "decisoes.csv")
    cob = pd.concat([c.assign(regra=k) for (k, _), c in masks.items()])
    cob.to_csv(pasta / "cobertura.csv")
    cob.loc[~cob.elegivel].to_csv(pasta / "exclusoes.csv")
    versoes = dict(python=platform.python_version(), numpy=np.__version__,
                   pandas=pd.__version__, pyarrow=pyarrow.__version__)
    codigo = {p.name: sha(p) for p in sorted((RAIZ / "barras").glob("*.py"))}
    fonte = args.fontes_ticks
    auxiliares = list(fonte.glob("*.csv")) + list(fonte.parent.glob("*_fontes.csv"))
    auxiliares += [fonte.parent / "WIN_mt5_suplementar.csv"]
    auxiliares += list(args.fontes_m1.glob("*.csv")) + [args.fontes_m1 / "origem.json"]
    cmd = ["python", "-m", "barras.estudo_volume", "--plano", str(args.plano),
           "--fontes-ticks", str(fonte), "--fontes-m1", str(args.fontes_m1)]
    gravar(pasta, "origem.json", dict(fontes=origens, versoes=versoes, codigo_sha256=codigo,
           reconciliacao=str(fonte),
           auxiliares_sha256={str(p): sha(p) for p in auxiliares if p.is_file()},
           data=datetime.now().astimezone().isoformat(), revisao_base="6a1a41fa99e35098e098325034ca3072657cea8d",
           calendario_sha256=assinatura(comum.index), comum_sha256=assinatura(comum),
           cobertura_sha256=sha(pasta / "cobertura.csv"), fuso=plano["fuso"],
           rolagem="Série contínua @N do fornecedor sem emendas. Vencimento só identificável em parte da fita.",
           comando=subprocess.list2cmdline(cmd + ["--salvar", str(pasta)]),
           conferir=subprocess.list2cmdline(cmd + ["--replay", str(pasta)])))


def conferir_replay(pasta, plano, precos, dados, masks, comum, origem):
    """Recalcula as decisões e os livros primários. Não escreve sobre o arquivo."""
    with TemporaryDirectory() as tmp:
        destino = Path(tmp)
        pd.concat([d.assign(regra=k) for k, d in dados.items()]).to_csv(destino / "decisoes.csv")
        pd.concat([c.assign(regra=k) for (k, _), c in masks.items()]).to_csv(destino / "cobertura.csv")
        diarios, resumo = comparar(plano, precos, dados, masks, comum, destino)
        if "reconciliacao" in origem:
            for arquivo, hash_salvo in origem["auxiliares_sha256"].items():
                if sha(Path(arquivo)) != hash_salvo:
                    raise ValueError("Fonte auxiliar divergente em " + arquivo)
            finalizar(destino, plano, dados, diarios, resumo, masks, Path(origem["reconciliacao"]))
        for novo in destino.glob("*.csv"):
            if sha(novo) != sha(pasta / novo.name):
                raise ValueError("Replay divergente em " + novo.name)
    print("Replay conferido. Fontes, calendário, decisões, livros e diagnóstico idênticos.")


def finalizar(pasta, plano, dados, diarios, resumo, masks, fonte):
    from .relatorio_volume import complementos, relatorio
    rolagens = complementos(pasta, fonte, plano, dados, diarios)
    # A disponibilidade da saída só entra no diagnóstico, depois de fechados os livros.
    analise = dict(dados, V2=dados["V2"].assign(operavel=masks["V2", 0].elegivel))
    contrastes(pasta, analise, diarios, rolagens)
    relatorio(pasta, plano, resumo)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plano", type=Path, default=PLANO)
    p.add_argument("--fontes-ticks", type=Path, default=FONTES, help="Pasta de reconciliação auxiliar.")
    p.add_argument("--fontes-m1", type=Path, default=FONTES.parent.parent / "fontes_m1_001",
                   help="Pasta com o inventário dos M1.")
    acao = p.add_mutually_exclusive_group(required=True)
    acao.add_argument("--validar", action="store_true")
    acao.add_argument("--salvar", type=Path)
    acao.add_argument("--replay", type=Path)
    args = p.parse_args(argv)
    if args.salvar and args.salvar.exists():
        p.error("A pasta já existe. Escolha um destino novo.")
    plano = ler_plano(args.plano)
    precos, volumes, origens, dados, masks, comum = preparar(plano)
    if args.validar:
        return
    if args.replay:
        origem = json.loads((args.replay / "origem.json").read_text(encoding="utf-8"))
        ler_plano(args.replay / "plano.json")
        for k in precos:
            verificar(origem["fontes"][k], precos[k], volumes[k])
        if origem["comum_sha256"] != assinatura(comum):
            raise ValueError("Calendário diferente do original.")
        conferir_replay(args.replay, plano, precos, dados, masks, comum, origem)
        return
    pasta = args.salvar
    registrar(pasta, plano, origens, dados, masks, comum, args)
    diarios, resumo = comparar(plano, precos, dados, masks, comum, pasta)
    finalizar(pasta, plano, dados, diarios, resumo, masks, args.fontes_ticks)


if __name__ == "__main__":
    main()
