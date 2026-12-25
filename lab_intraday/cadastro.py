"""Vínculo conservador por documento estruturado da CVM conhecido antes do dia."""
import argparse
import hashlib
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from barras.volume import calendario

URL = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/FCA/DADOS/"
CLASSES = ["Ações Ordinárias", "Ações Preferenciais", "Units"]


def ler(pasta):
    docs, inventario = [], []
    for arq in sorted(pasta.glob("fca_cia_aberta_????.zip")):
        ano = arq.stem[-4:]
        with zipfile.ZipFile(arq) as z:
            def tabela(nome):
                with z.open("fca_cia_aberta" + nome + "_" + ano + ".csv") as f:
                    return pd.read_csv(f, sep=";", dtype=str, encoding="latin1")
            geral = tabela("")
            ativos = tabela("_valor_mobiliario")
        inventario.append(dict(fonte=URL + arq.name, arquivo=str(arq.resolve()),
                               sha256=hashlib.sha256(arq.read_bytes()).hexdigest(),
                               linhas=len(ativos), documentos=len(geral),
                               primeira_entrega=geral.DT_RECEB.min(), ultima_entrega=geral.DT_RECEB.max()))
        d = ativos.merge(geral[["ID_DOC", "DT_RECEB", "CNPJ_CIA", "DT_REFER", "VERSAO"]],
                         left_on="ID_Documento", right_on="ID_DOC", how="left", validate="m:1")
        if not ((d.DT_REFER == d.Data_Referencia) & (d.Versao == d.VERSAO)).all():
            raise ValueError("Documento FCA sem correspondência integral")
        docs.append(d)
    return pd.concat(docs, ignore_index=True), pd.DataFrame(inventario)


def intervalos(d):
    # A entrega tardia de um ano antigo não substitui um ano mais novo.
    d = d.rename(columns={"CNPJ_CIA": "emissor", "Codigo_Negociacao": "ticker",
                          "Valor_Mobiliario": "especie", "ID_DOC": "documento"}).copy()
    d["ticker"] = d.ticker.str.strip().str.upper()
    d["recebido"] = pd.to_datetime(d.DT_RECEB)
    d["efetivo"] = pd.concat([d.recebido + pd.Timedelta(days=1),
                              pd.to_datetime(d.DT_REFER)], axis=1).max(axis=1)
    d["versao"] = d.VERSAO.astype(int)
    d["ordem"] = d.DT_REFER.str.replace("-", "", regex=False).astype("int64") * 10000 + d.versao
    docs = d.drop_duplicates("documento").sort_values(["emissor", "efetivo", "ordem"])
    docs = docs.drop_duplicates(["emissor", "efetivo"], keep="last")
    docs = docs[docs.ordem.eq(docs.groupby("emissor").ordem.cummax())].copy()
    docs["substituido"] = docs.groupby("emissor").efetivo.shift(-1)
    f = d.merge(docs[["documento", "substituido"]], on="documento", validate="m:1")
    f["classe"] = f.especie + " " + f.Sigla_Classe_Acao_Preferencial.fillna("")
    f["classe"] = f.classe.str.strip()
    f["inicio"] = pd.concat([f.efetivo, pd.to_datetime(f.Data_Inicio_Negociacao),
                             pd.to_datetime(f.Data_Inicio_Listagem)], axis=1).max(axis=1)
    f["fim_exclusivo"] = pd.concat([f.substituido, pd.to_datetime(f.Data_Fim_Negociacao),
                                     pd.to_datetime(f.Data_Fim_Listagem)], axis=1).min(axis=1)
    ok = (f.emissor.eq(f.CNPJ_Companhia) & f.Mercado.eq("Bolsa")
          & f.Sigla_Entidade_Administradora.isin(["B3", "BM&FBOVESPA"])
          & f.especie.isin(CLASSES) & f.ticker.str.fullmatch("[A-Z0-9]{4}[0-9]{1,2}B?", na=False)
          & f.Data_Inicio_Negociacao.notna() & (f.fim_exclusivo.isna() | (f.fim_exclusivo > f.inicio)))
    f["aceito"] = ok
    return f[["emissor", "ticker", "classe", "Nome_Empresarial", "documento", "DT_REFER",
              "recebido", "inicio", "fim_exclusivo", "aceito", "Data_Inicio_Negociacao",
              "Data_Fim_Negociacao", "Data_Inicio_Listagem", "Data_Fim_Listagem"]]


def mapa(f, dias):
    vig = f[f.aceito].copy()
    ini = dias.searchsorted(vig.inicio)
    fim = dias.searchsorted(vig.fim_exclusivo.fillna(pd.Timestamp.max))
    repeticoes = fim - ini
    m = vig.iloc[np.repeat(np.arange(len(vig)), repeticoes)][
        ["ticker", "emissor", "classe", "documento", "recebido"]].copy()
    m["data"] = np.concatenate([dias.values[a:b] for a, b in zip(ini, fim)])
    m = m.drop_duplicates(["data", "ticker", "emissor", "classe"])
    ambigua = m.duplicated(["ticker", "data"], keep=False)
    if not (m.recebido < m.data).all():
        raise ValueError("FCA futuro")
    return m[~ambigua], m[ambigua]


def vincular(base, cvm, pasta, destino):
    if destino.exists():
        raise FileExistsError(destino)
    pasta.mkdir(parents=True, exist_ok=False)
    d, inv = ler(cvm)
    inv.to_csv(pasta / "fontes.csv", index=False)
    d[d.CNPJ_Companhia != d.CNPJ_CIA].to_csv(pasta / "documentos_conflitantes.csv", index=False)
    f = intervalos(d)
    f.to_csv(pasta / "cadastro.csv", index=False)
    m, amb = mapa(f, calendario())
    amb.to_csv(pasta / "ambiguidades.csv", index=False)
    a = pd.read_parquet(base).drop(columns=["emissor"], errors="ignore")
    if a.duplicated(["time", "ticker"]).any():
        raise ValueError("Código e horário duplicados")
    a["data"] = a.time.dt.normalize()
    a = a.merge(m, on=["data", "ticker"], how="left", validate="m:1")
    a["ano"] = a.data.dt.year
    a["vinculado"] = a.emissor.notna()
    for keys, arq in [(["ano", "vinculado"], "anual"), (["ano", "ticker", "vinculado"], "codigos")]:
        a.groupby(keys, observed=True).agg(barras=("time", "size"), inicio=("time", "min"),
             fim=("time", "max"), tickers=("ticker", "nunique"), emissores=("emissor", "nunique")
             ).to_csv(pasta / (arq + ".csv"))
    v = a[a.vinculado].copy()
    v.groupby(["emissor", "ticker", "classe"], observed=True).agg(
        inicio=("data", "min"), fim=("data", "max"), dias=("data", "nunique"),
        documentos=("documento", "nunique")).to_csv(pasta / "vinculos.csv")
    v = v.drop(columns=["vinculado", "data", "ano"]).sort_values(["ticker", "time"])
    with destino.open("xb") as out:
        v.to_parquet(out, index=False, compression="zstd")
    print(len(v), len(a), v.emissor.nunique(), v.ticker.nunique(), len(amb))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("base", "cvm", "pasta", "destino"):
        p.add_argument(arg, type=Path)
    vincular(**vars(p.parse_args()))
