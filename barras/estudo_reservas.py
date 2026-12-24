"""H35–H37, seção 8 do guia. Simulações causais, sem volume ou seleção anual."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import platform
import tempfile

import numpy as np
import pandas as pd
import pyarrow

from .calendario_ptax import programa, verificar_horarios
from .dados import DATABASE, load_bars, validate_index, validate_prices
from .fixing_wdo import classificacao, FITA
from .livros_reservas import preparar, avaliar
from .motor import STEPS
from .residuo_wsp import carregar_wsp, sinal_r3
from .sinais_reservas import sinal_r1, sinal_r2
from .volume import calendario, assinatura, INICIO, FIM

BASE = Path(__file__).resolve().parents[1]
PLANO = BASE / "planos/reservas_r1_r3.json"
HASH_PLANO = "600b296f4ba5ac5f5edb873944bf5466a0ace30d1b7cfdfad2300e46c0bd1d4c"
CALENDARIO = BASE / "resultados/reservas/calendario_001"
ORIGEM_ANTERIOR = BASE / "resultados/volume/v1_003/origem.json"
TICKS = {"WDO": FITA, "WIN": FITA.with_name("WIN_m5.csv")}


def hash_arquivo(path):
    return sha256(path.read_bytes()).hexdigest()


def plano_fixo():
    s = PLANO.read_text(encoding="utf-8")
    if sha256(s.encode()).hexdigest() != HASH_PLANO:
        raise ValueError("O plano mudou desde o pré-registro.")
    return json.loads(s)


def gravar(destino, arquivo, registro):
    with (destino / arquivo).open("x", encoding="utf8") as f:
        json.dump(registro, f, indent=2, ensure_ascii=False, allow_nan=False)


def carregar_ohlc(ativo, dias):
    caminho = DATABASE / f"{ativo}@N_t5.parquet"
    x = load_bars(caminho, INICIO, FIM)
    validate_index(x)
    if not x.index.equals(x.index.floor("5min")):
        raise ValueError("Grade M5 deslocada.")
    p = validate_prices(x, STEPS[ativo])
    p.attrs.update(ativo=ativo, fonte=str(caminho), vencimento="@N")
    meta = dict(**p.attrs, passo=STEPS[ativo], linhas=len(p),
                inicio=str(p.index.min()), fim=str(p.index.max()),
                duplicatas=int(p.index.duplicated().sum()), nulos=int(p.isna().sum().sum()),
                ohlc_sha256=assinatura(p),
                fora_calendario=p.index[~p.index.normalize().isin(dias)].astype(str).tolist(),
                sem_barras=dias.difference(p.index.normalize()).strftime("%Y-%m-%d").tolist())
    return p, meta


def validar(plano, fonte_bcb):
    dias = calendario()
    relogio = verificar_horarios(dias, fonte_bcb)
    precos, fontes = {}, {}
    for k in ("WDO", "WIN"):
        precos[k], fontes[k] = carregar_ohlc(k, dias)
    precos["WSP"], fontes["WSP"] = carregar_wsp()
    anteriores = json.loads(ORIGEM_ANTERIOR.read_text(encoding="utf8"))
    for k in ("WIN", "WDO"):
        if fontes[k]["ohlc_sha256"] != anteriores["fontes"][k]["ohlc_sha256"]:
            raise ValueError(f"OHLC {k} diverge de H29 a H34. Reconciliar antes de reutilizar a fita.")
        if hash_arquivo(TICKS[k]) not in anteriores["auxiliares_sha256"].values():
            raise ValueError("A fonte auxiliar de negócios mudou.")
    for ativo, x in fontes.items():
        print(ativo, x["linhas"], "M5 OHLC", x["inicio"], "a", x["fim"], flush=True)
    regular = programa(dias)
    sinais = dict(R1=sinal_r1(precos["WDO"], dias),
                  R2=sinal_r2(precos["WDO"], dias, regular),
                  R2_controle=sinal_r2(precos["WDO"], dias, regular, controle=True),
                  R3=sinal_r3(precos["WIN"], precos["WSP"], dias))
    grades, m = preparar(sinais, precos, plano)
    for k, t in sinais.items():
        c = grades[k, 0][1].loc[plano["avaliacao"]:]
        print(k, plano["regras"][k][:4], "primeira decisao", t.index[t.status.eq("valido")].min(),
              "avaliacao", c.motivo.value_counts().to_dict(), flush=True)
    print("Pregoes comuns", int(m.comum.sum()), flush=True)
    return precos, fontes, sinais, grades, m, relogio


def documentar(destino, plano, fontes, sinais, grades, m, relogio, bcb):
    gravar(destino, "plano.json", plano)
    relogio.to_csv(destino / "boletins_bcb.csv")
    m.to_csv(destino / "mascara.csv")
    cobertura = pd.concat([c.assign(regra=k, comum=m.comum)
                            for (k, atraso), (_, c) in grades.items()])
    cobertura.to_csv(destino / "cobertura.csv")
    cobertura.loc[~cobertura.elegivel].to_csv(destino / "exclusoes.csv")
    pd.concat([t.assign(regra=k) for k, t in sinais.items()]).to_csv(destino / "decisoes.csv")
    auditoria = classificacao(m.index)
    auditoria.to_csv(destino / "fixing_rolagem.csv")
    origem = dict(
        registrado_em=datetime.now().astimezone().isoformat(), revisao_base="6a1a41fa99e35098e098325034ca3072657cea8d",
        fontes=fontes, fuso=plano["fuso"], quantidade="Não usada. Três hipóteses de preço.",
        rolagem="@N contínua do provedor. Transições verificadas e aproximações separadas.",
        versoes=dict(python=platform.python_version(), pandas=pd.__version__, numpy=np.__version__,
                     pyarrow=pyarrow.__version__),
        codigo_sha256={p.name: hash_arquivo(p) for p in sorted((BASE / "barras").glob("*.py"))},
        plano_sha256=HASH_PLANO, calendario_sha256=assinatura(m.index),
        mascara_sha256=hash_arquivo(destino / "mascara.csv"),
        fontes_bcb=str(bcb.resolve()), manifesto_bcb_sha256=hash_arquivo(bcb / "fontes.csv"),
        negocios_sha256={k:hash_arquivo(v) for k,v in TICKS.items()},
        validacao="python -m barras.estudo_reservas --validar",
        execucao='python -m barras.estudo_reservas --bcb "' + str(bcb) + '" --salvar "' + str(destino) + '"',
        replay='python -m barras.estudo_reservas --replay "' + str(destino) + '"')
    gravar(destino, "origem.json", origem)
    return auditoria


def rodada(destino, plano, estado, bcb):
    from .relatorio_reservas import complementos, relatorio
    destino.mkdir(exist_ok=False, parents=True)
    precos, fontes, sinais, grades, m, relogio = estado
    auditoria = documentar(destino, plano, fontes, sinais, grades, m, relogio, bcb)
    # Os retornos só são apurados após gravar as decisões e as máscaras.
    principais, resumo = avaliar(grades, m, precos, plano, destino)
    complementos(destino, principais, auditoria, TICKS)
    relatorio(destino, resumo, plano)
    hashes = {p.name: hash_arquivo(p) for p in sorted(destino.iterdir())}
    gravar(destino, "sha256.json", hashes)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--bcb", type=Path)
    a = cli.add_mutually_exclusive_group(required=True)
    a.add_argument("--validar", action="store_true")
    a.add_argument("--salvar", type=Path)
    a.add_argument("--replay", type=Path)
    args = cli.parse_args(argv)
    if args.salvar and args.salvar.exists():
        cli.error("Escolha uma pasta nova.")
    bcb = args.bcb or CALENDARIO
    if args.replay:
        origem = json.loads((args.replay / "origem.json").read_text(encoding="utf8"))
        bcb = args.bcb or Path(origem["fontes_bcb"])
    plano = plano_fixo()
    estado = validar(plano, bcb)
    if args.validar:
        return
    if args.salvar:
        rodada(args.salvar, plano, estado, bcb)
        print("Rodada gravada em", args.salvar)
        return
    if (origem["fontes"] != estado[1] or hash_arquivo(bcb / "fontes.csv") != origem["manifesto_bcb_sha256"]
            or origem["negocios_sha256"] != {k:hash_arquivo(v) for k,v in TICKS.items()}):
        raise ValueError("A fonte mudou desde a simulação.")
    with tempfile.TemporaryDirectory() as tmp:
        pasta = Path(tmp) / "conferencia"
        rodada(pasta, plano, estado, bcb)
        hashes = json.loads((args.replay / "sha256.json").read_text(encoding="utf8"))
        for nome, h in hashes.items():
            if hash_arquivo(args.replay / nome) != h or (nome != "origem.json" and hash_arquivo(pasta / nome) != h):
                raise ValueError("Replay divergente em " + nome)
        print("Reproducao conferida", len(hashes), "arquivos auditados.")


if __name__ == "__main__":
    main()
