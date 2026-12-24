"""Sinais de preço R1 e R2. Cada chamada vê somente seu bloco e o passado."""
import numpy as np
import pandas as pd

from .sinais_volume import _Bloco, _indice, _falha, _passado


def _deslocamento(wdo, dias, inicio, fim, regular=None):
    _indice(dias, diario=True)
    t = pd.DataFrame({"status": "valido"}, index=dias.rename("data"))
    if regular is not None:
        if not regular.index.equals(dias) or regular.isna().any():
            raise ValueError("Calendário BCB/B3 incompatível.")
        _falha(t, ~regular, "sessao_especial")
    b = _Bloco(t, "WDO", inicio, fim, {"WDO": wdo})
    t["barra_sinal"] = dias + pd.Timedelta(minutes=fim - 5)
    t["disponivel_em"] = dias + pd.Timedelta(minutes=fim)
    t["barras"] = b.preco_ok.sum(axis=1)
    t["D"] = b.corpo.where(t.status.eq("valido"))
    t["mediana"], t["n"] = _passado(t.D.abs())
    _falha(t, np.arange(len(dias)) < 60, "aquecimento")
    _falha(t, t.mediana.isna(), "historico_insuficiente")
    lado = np.sign(t.D).where(t.D.abs().ge(t.mediana), 0).where(t.status.eq("valido"))
    return b, t, lado


def sinal_r1(wdo, dias):
    b, t, lado = _deslocamento(wdo, dias, 840, 900)
    quadrados = np.diff(b.c, axis=1, prepend=b.o[:, :1]) ** 2
    soma = quadrados.sum(axis=1)
    t["K"] = quadrados.max(axis=1) / np.where(soma > 0, soma, np.nan)
    t["controle"] = lado
    t["candidata"] = lado.mask(lado.notna() & t.K.gt(0.30), 0)
    return t


def sinal_r2(wdo, dias, regular, controle=False):
    # O M5 de espera influencia a verificação de disponibilidade, nunca a decisão.
    inicio = 830 if controle else 770
    _, t, lado = _deslocamento(wdo, dias, inicio, inicio + 20, regular)
    t["lado"] = -lado
    return t
