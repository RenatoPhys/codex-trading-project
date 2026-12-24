"""M5 @N em horário de São Paulo. Quantidade por intervalo, separada de OHLC."""
from pathlib import Path
from datetime import date
from dateutil.easter import easter
import hashlib

import numpy as np
import pandas as pd
import pyarrow.dataset as ds

from .dados import DATABASE, OHLC, validate_index, validate_prices
from .motor import STEPS

INICIO, FIM = date(2019, 1, 1), date(2026, 12, 21)


def cinzas():
    return pd.DatetimeIndex([pd.Timestamp(easter(y)) - pd.Timedelta(days=46)
                             for y in range(INICIO.year, FIM.year + 1)])


def calendario():
    """Pregões B3 Listado. Não usar a existência de barras como calendário."""
    fechados = []
    for y in range(INICIO.year, FIM.year + 1):
        fixos = [101, 421, 501, 907, 1012, 1102, 1115, 1224, 1225]
        if y in (2019, 2021):
            fixos += [125, 709]
        if y == 2019 or y >= 2024:
            fixos.append(1120)
        fechados.extend(pd.Timestamp(y, md // 100, md % 100) for md in fixos)
        fechados.extend(pd.Timestamp(easter(y)) + pd.Timedelta(days=k)
                        for k in [-48, -47, -2, 60])
        fechados.append(pd.offsets.BDay().rollback(pd.Timestamp(y, 12, 31)))
    return pd.bdate_range(INICIO, FIM).difference(fechados).rename("data")


def assinatura(obj):
    valores = pd.util.hash_pandas_object(obj, index=True).to_numpy()
    return hashlib.sha256(valores.tobytes()).hexdigest()


def verificar(origem, precos, volume):
    if origem["ohlc_sha256"] != assinatura(precos):
        raise ValueError("OHLC divergente do arquivo original.")
    if origem["volume_sha256"] != assinatura(volume):
        raise ValueError("Volume divergente do arquivo original.")


def alinhar(precos, volume, ativo):
    validate_index(precos)
    if (not isinstance(volume.index, pd.DatetimeIndex) or volume.index.hasnans
            or volume.index.tz or not volume.index.is_unique):
        raise ValueError("Horários ausentes, com fuso ou duplicados no volume.")
    if any(x.attrs.get("ativo", ativo) != ativo for x in (precos, volume)):
        raise ValueError("Ativo invertido.")
    for campo in ("fonte", "vencimento"):
        if precos.attrs.get(campo) != volume.attrs.get(campo):
            raise ValueError(f"{campo} divergente.")
    faltas = precos.index.difference(volume.index)
    extras = volume.index.difference(precos.index)
    return volume.reindex(precos.index), dict(sem_volume=faltas.astype(str).tolist(),
                                             sem_preco=extras.astype(str).tolist())


def ler(ativo, minutos=5):
    if ativo not in {"WIN", "WDO"} or minutos not in {1, 5}:
        raise ValueError("Use WIN ou WDO em M1 ou M5.")
    caminho = DATABASE / f"{ativo}@N_t{minutos}.parquet"
    base = ds.dataset(str(caminho), format="parquet", partitioning="hive")
    filtro = (ds.field("anomesdia") >= 20190101) & (ds.field("anomesdia") <= 20261221)
    colunas = ["time", *OHLC, "volume", "tick_volume", "anomesdia"]
    frame = base.to_table(columns=colunas, filter=filtro).to_pandas()
    idx = pd.DatetimeIndex(frame.pop("time"))
    if idx.tz:
        idx = idx.tz_convert("America/Sao_Paulo").tz_localize(None)
    idx = idx.as_unit("ns")
    if (not idx.equals(idx.floor(f"{minutos}min")) or not np.array_equal(
            idx.year * 10000 + idx.month * 100 + idx.day, frame.pop("anomesdia"))):
        raise ValueError("Data da partição ou relógio incompatível.")
    frame.index = idx
    frame.attrs.update(ativo=ativo, fonte=str(caminho), vencimento="@N")
    return frame.sort_index()


def carregar(ativo):
    bruto = ler(ativo)
    precos = validate_prices(bruto, STEPS[ativo])
    volume, dif = alinhar(precos, bruto.volume, ativo)
    # Preservar a fotografia original mesmo em feriados com registros espúrios.
    dif["fora_calendario"] = precos.index[~precos.index.normalize().isin(calendario())].astype(str).tolist()
    meta = dict(**bruto.attrs, **dif, esquema={k: str(v) for k, v in bruto.dtypes.items()},
                ohlc_sha256=assinatura(precos), volume_sha256=assinatura(volume),
                campo="volume (real_volume do MT5)", unidade="contratos por M5",
                linhas=len(precos), inicio=str(precos.index.min()), fim=str(precos.index.max()),
                nulos=int(volume.isna().sum()), zeros=int(volume.eq(0).sum()),
                negativos=int(volume.lt(0).sum()), duplicatas=int(bruto.index.duplicated().sum()))
    return precos, volume, meta


def agregar_m1(frame):
    """Uma linha repetida invalida o bloco de cinco minutos correspondente."""
    idx = frame.index
    if not idx.equals(idx.floor("min")):
        raise ValueError("M1 fora da grade.")
    if not idx.is_monotonic_increasing:
        raise ValueError("M1 fora de ordem.")
    grupo = idx.floor("5min")
    colunas = [*OHLC, "volume"]
    g = frame[colunas].groupby(grupo)
    ok = g.count().eq(5).all(axis=1) & g.size().eq(5)
    ok.loc[grupo[idx.duplicated()].unique()] = False
    return g.agg(dict(open="first", high="max", low="min", close="last",
                      volume="sum")).loc[ok]


def reconciliar(ativo):
    m5, m1 = ler(ativo), ler(ativo, 1)
    validate_index(m5)
    completo = agregar_m1(m1)
    mes = lambda df: df.index.to_period("M")
    mensal = pd.DataFrame(index=mes(m5).unique())
    for nome, f in [("m5", m5), ("m1", m1)]:
        v = f.volume
        q = pd.DataFrame(dict(nulos=v.isna(), zeros=v.eq(0), negativos=v.lt(0),
                              repetidos=f.index.duplicated()))
        q["quedas"] = v.astype(float).groupby(f.index.normalize()).diff().lt(0)
        mensal = mensal.join(q.groupby(mes(f)).sum().add_prefix(nome + "_"))
        mensal[nome + "_linhas"] = v.groupby(mes(f)).size()
        mensal[nome + "_mediana"] = v.groupby(mes(f)).median()
        mensal[nome + "_tick_mediano"] = f.tick_volume.groupby(mes(f)).median()
    pares = m5.index.intersection(completo.index)
    dif = (m5.loc[pares, [*OHLC, "volume"]].astype(float) - completo.loc[pares].astype(float)).abs()
    dif["ohlc"] = dif[OHLC].max(axis=1)
    mensal["pares"] = dif.groupby(mes(dif)).size()
    for col in dif:
        g = dif[col].groupby(mes(dif))
        mensal[col + "_erro_abs_max"] = g.max()
        mensal[col + "_erro_abs_medio"] = g.mean()
        mensal[col + "_coincidencia"] = dif[col].eq(0).groupby(mes(dif)).mean()
    mensal["ambos"] = (dif.ohlc.eq(0) & dif.volume.eq(0)).groupby(mes(dif)).sum()
    mensal["m1_completo_sem_m5"] = completo.loc[~completo.index.isin(m5.index)].groupby(
        lambda t: t.to_period("M")).size().reindex(mensal.index, fill_value=0)
    mensal["m5_sem_m1_completo"] = mensal.m5_linhas - mensal.pares.fillna(0)
    resumo = dict(ativo=ativo, pares=len(dif), volume_igual=int(dif.volume.eq(0).sum()),
                  ohlc_igual=int(dif.ohlc.eq(0).sum()), ambos=int(mensal.ambos.sum()),
                  m1_inicio=str(m1.index.min()), m1_fim=str(m1.index.max()),
                  m1_sha256=assinatura(m1), m5_sha256=assinatura(m5))
    return mensal.assign(ativo=ativo).rename_axis("mes"), dif[dif.ne(0).any(axis=1)].assign(
        ativo=ativo), resumo


if __name__ == "__main__":
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--salvar", type=Path, required=True)
    pasta = parser.parse_args().salvar
    pasta.mkdir(parents=True, exist_ok=False)
    tabelas, divergencias, registro = [], [], []
    for simbolo in ("WDO", "WIN"):
        tabela, detalhes, resumo = reconciliar(simbolo)
        tabelas.append(tabela)
        divergencias.append(detalhes)
        registro.append(resumo)
        print(resumo, flush=True)
    pd.concat(tabelas).to_csv(pasta / "mensal.csv")
    pd.concat(divergencias).to_csv(pasta / "diferencas_absolutas.csv")
    (pasta / "origem.json").write_text(json.dumps(registro, indent=2), encoding="utf-8")
