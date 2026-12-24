"""Diagnóstico da R2. Nenhum destes campos participa do sinal ou da seleção."""
from pathlib import Path

import numpy as np
import pandas as pd

from .volume import calendario

FITA = (Path(__file__).resolve().parents[1]
        / "resultados/volume/fontes_ticks_001/reconciliacao/WDO_m5.csv")
HORAS = ("12:50", "12:55", "13:00", "13:05", "13:50", "13:55", "14:00", "14:05")


def _datas(pregoes):
    # No intervalo 2019–26, só em dezembro o último dia útil financeiro
    # difere do último pregão do mês. Não usar o último dia do recorte.
    meses = pregoes.to_period("M")
    finais = pregoes[~meses.duplicated(keep="last") & (pregoes.month != 12)]
    # Comunicados anuais do BCB. Em dezembro a taxa é repetida no último
    # dia útil do ano, sem nova consulta e sem negociação do WDO.
    dez = pd.DatetimeIndex([pd.offsets.BDay().rollback(pd.Timestamp(y, 12, 31))
                            for y in pregoes.year.unique()])
    fixings = finais.union(dez)
    formacao = finais.union(dez - pd.offsets.BDay())
    df = pd.DataFrame(index=pregoes)
    df["fixing"] = pregoes.isin(fixings)
    df["fixing_formacao"] = pregoes.isin(formacao)
    df["data_fixing_mes"] = pd.Series(fixings, index=fixings.to_period("M")).loc[meses].to_numpy()
    # O calendário independente termina em 21/12/2026, mês incompleto.
    df["rolagem_proxy"] = ~meses.duplicated(keep="last") & (meses != meses[-1])
    df["vencimento"] = ~meses.duplicated()
    df["grupo_calendario"] = np.select(
        [df.fixing & df.rolagem_proxy, df.fixing, df.rolagem_proxy, df.vencimento],
        ["fixing_e_ultimo_pregao", "fixing", "ultimo_pregao_sem_fixing", "vencimento"],
        default="demais")
    return df


def _comparar_fita(pregoes, arquivo):
    # Arquivo auxiliar produzido em H29–H34. Importar apenas a identidade
    # do contrato e a compatibilidade já auditada, sem preços ou resultados.
    t = pd.DataFrame(index=pregoes)
    t["contrato_fita"] = pd.Series(index=pregoes, dtype="string")
    t["m5_sinal_compativeis"] = pd.Series(index=pregoes, dtype="Int64")
    if arquivo is not None and Path(arquivo).is_file():
        f = pd.read_csv(arquivo, parse_dates=["time"],
                        usecols=["time", "fonte", "contrato", "compativel"])
        f = f.loc[f.fonte.eq("B3") & f.contrato.str.fullmatch(r"WDO[FGHJKMNQUVXZ]\d{2}", na=False)]
        g = f.groupby(f.time.dt.normalize())
        if f.time.duplicated().any() or g.contrato.nunique().gt(1).any():
            raise ValueError("Fita com horários repetidos ou mais de um contrato diário.")
        t["contrato_fita"] = g.contrato.first().astype("string")
        usado = f.time.dt.strftime("%H:%M:%S").isin([h + ":00" for h in HORAS])
        n = (usado & f.compativel.eq(True)).groupby(f.time.dt.normalize()).sum()
        t["m5_sinal_compativeis"] = n.astype("Int64")
    anterior = t.contrato_fita.shift()
    t["rolagem_fita"] = t.contrato_fita.ne(anterior).astype("boolean")
    compativel = t.m5_sinal_compativeis.eq(len(HORAS)).fillna(False)
    t["rolagem"] = t.rolagem_fita.where(compativel & compativel.shift(fill_value=False))
    return t


def classificacao(dias, arquivo=FITA):
    """Datas mensais e troca observada na fita por pregão, sem saltar ausências.

    Rolar a posição em WD1 e trocar de contrato na série @N são fatos distintos.
    A coluna rolagem só compara códigos quando as duas janelas de sinal da R2
    coincidem com a fita em dois pregões consecutivos. Desconhecido fica nulo.
    """
    pregoes = calendario()
    if (not isinstance(dias, pd.DatetimeIndex) or not dias.is_unique
            or not dias.is_monotonic_increasing or not dias.isin(pregoes).all()):
        raise ValueError("Use pregões do calendário do estudo, em ordem e sem duplicatas.")
    return _datas(pregoes).join(_comparar_fita(pregoes, arquivo)).reindex(dias)
