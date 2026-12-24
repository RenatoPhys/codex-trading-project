"""Recuperação e reconciliação dos livros fixos de WDO antes de aplicar K."""

import json
from pathlib import Path

import pandas as pd

from .calendario_ptax import programa
from .dados import validate_prices
from .horizonte_volume import resumir
from .livros_reservas import organizar, simular
from .motor import STEPS
from .sinais_reservas import sinal_r2
from .sinais_volume import decisoes
from .volume import assinatura, calendario, ler


VOLUME = Path("resultados/volume/v1_003")
RESERVAS = Path("resultados/reservas/r1_r3_001")
CUSTOS = [1100, 1600, 2100, 2600]
M5 = pd.Timedelta(minutes=5)


def _conferir(original, calculado):
    pd.testing.assert_frame_equal(
        original[calculado.columns].sort_index(), calculado.sort_index(),
        check_exact=True, check_dtype=False, check_freq=False,
    )


def _livro(operacoes, tipo):
    """A última barra do sinal de R2 antecede a espera de cinco minutos."""
    t = operacoes.loc[operacoes.livro == tipo].sort_index()
    sinal = t.disponivel_em - M5
    if (not t.index.is_unique or not t.status.eq("encerrada").all()
            or not t.lado.isin([-1, 1]).all() or not sinal.lt(t.entrada).all()):
        raise ValueError("Livro fixo com entrada repetida, aberta ou incompatível.")
    cols = ["sinal", "entrada", "saida", "preco_entrada", "preco_saida", "lado", "bruto"]
    return t.assign(sinal=sinal, lado=t.lado.astype(int),
                    bruto=t.bruto_centavos / 100)[cols].reset_index(drop=True)


def _arquivos(pasta):
    resumo = pd.read_csv(pasta / "resumo.csv")
    resumo = resumo[resumo.atraso_min.eq(0) & resumo.amostra.eq("par")]
    diario = pd.read_csv(pasta / "diario.csv", index_col="data", parse_dates=["data"])
    ops = pd.read_csv(pasta / "operacoes.csv", index_col="data",
                      parse_dates=["data", "disponivel_em", "entrada", "saida"])
    return (resumo.set_index(["regra", "custo_centavos"], verify_integrity=True),
            diario[diario.atraso_min.eq(0)], ops[ops.atraso_min.eq(0)])


def _reproduzir(k, sinais, precos, plano, arquivos):
    resumo, diario, ops = arquivos
    grades = {}
    for nome, t in sinais.items():
        perna = {"R2": "P", "R2_controle": "B"}.get(nome)
        grades[nome, 0] = organizar(t, precos, plano["regras"][nome], 0, perna)
    for custo, d, trades, marcas in simular(k, grades, {"WDO": precos}, plano, 0):
        # Conferir inclusive o caixa e as ausências antes de selecionar os pregões.
        arq = diario[diario.regra.eq(k) & diario.custo_centavos.eq(custo)]
        _conferir(arq, d[["elegivel", "candidata", "controle", "bruto_P", "bruto_B", "P", "B"]])
        salvo = ops[ops.regra.eq(k) & ops.cenario_centavos.eq(custo)]
        _conferir(salvo.set_index("livro", append=True),
                  trades.drop(columns="primeira_falta").set_index("livro", append=True))
        r = resumir(d, marcas, d.elegivel)
        ref = resumo.loc[k, custo]
        for campo in ("pregoes", "operacoes_P", "operacoes_B", "bruto_P", "bruto_B",
                      "P", "B", "dd_m5_P", "dd_m5_B"):
            if r[campo] != ref[campo]:
                raise ValueError(f"Resumo divergente para {k}, {custo}, {campo}.")
        if custo == 2100:
            datas = arq.index[arq.elegivel]
            par = salvo.loc[salvo.index.isin(datas)]
    return datas, _livro(par, "P"), _livro(par, "B")


def livros_fixos(precos, volume=None):
    """Gera (nome, datas elegíveis do par, operações em reais) sem atraso.

    As decisões são reproduzidas dos dados originais, sem estimar parâmetros
    novos. O livro retornado contém preços de abertura e resultado bruto.
    """
    precos = validate_prices(precos, STEPS["WDO"])
    if volume is None:
        volume = ler("WDO").volume
    dias = calendario()
    for pasta, regras in [(VOLUME, {"V1": "H29", "V2": "H30"}), (RESERVAS, {"R2": "H36"})]:
        origem = json.loads((pasta / "origem.json").read_text(encoding="utf8"))
        fonte = origem["fontes"]["WDO"]
        if assinatura(precos) != fonte["ohlc_sha256"] or assinatura(dias) != origem["calendario_sha256"]:
            raise ValueError(f"Preço ou calendário divergente de {pasta}.")
        if pasta == VOLUME and (not volume.index.equals(precos.index)
                                or assinatura(volume) != fonte["volume_sha256"]):
            raise ValueError("Volume do WDO não reconciliado com H29 e H30.")
        plano = json.loads((pasta / "plano.json").read_text(encoding="utf8"))
        if plano["custo_centavos"]["WDO"] != CUSTOS:
            raise ValueError("Custos originais do WDO alterados.")
        arquivos = _arquivos(pasta)
        for k, h in regras.items():
            if k == "R2":
                regular = programa(dias)
                sinais = {k: sinal_r2(precos, dias, regular),
                          "R2_controle": sinal_r2(precos, dias, regular, controle=True)}
            else:
                _, t = decisoes(k, {"WDO": precos}, {"WDO": volume}, dias)
                sinais = {k: t}
            datas, candidata, controle = _reproduzir(k, sinais, precos, plano, arquivos)
            yield f"{h}/{k}", datas, candidata
            yield f"{h}/controle", datas, controle
