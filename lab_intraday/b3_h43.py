"""Auditoria independente de código, classe e ISIN. COTAHIST é usado só ex post."""
from pathlib import Path
import argparse
import json
import zipfile

import pandas as pd
import numpy as np

from .fontes import sha, recorte

URL = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist/"


def normalizar(linha):
    # O layout mede caracteres. O nome pode conter acentos multibyte.
    linha = linha.rstrip(b"\r\n")
    if len(linha) > 245:
        linha = linha.decode("utf8").encode("latin1")
    if len(linha) != 245 or linha[:2] != b"01":
        raise ValueError("Registro COTAHIST inválido")
    return linha


def ler_ano(arquivo, tickers, dias):
    rows = []
    datas = {d.strftime("%Y%m%d").encode() for d in dias}
    codigos = {k.encode() for k in tickers}
    with zipfile.ZipFile(arquivo) as z:
        nome, = z.namelist()
        ano = arquivo.stem[-4:]
        with z.open(nome) as f:
            header = f.readline()
            if not header.startswith(b"00COTAHIST." + ano.encode()):
                raise ValueError("Ano do COTAHIST")
            rodape = False
            for i,l in enumerate(f, start=2):
                if l.startswith(b"99"):
                    rodape = True
                    break
                l = normalizar(l)
                if l[24:27] != b"010" or l[2:10] not in datas:
                    continue
                k = l[12:24].strip()
                if k not in codigos:
                    continue
                rows.append((l[2:10],k,l[10:12],l[27:39],l[39:49],l[230:242]))
            if not rodape:
                raise ValueError("Arquivo truncado")
    dados = pd.DataFrame(rows, columns=["data","ticker","bdi","nome","especie","isin"])
    for k in dados.columns:
        dados[k] = dados[k].str.decode("latin1").str.strip()
    dados["data"] = pd.to_datetime(dados.data,format="%Y%m%d")
    return dados, dict(ano=ano, url=URL+arquivo.name, caminho=str(arquivo.resolve()), sha256=sha(arquivo),
                       linhas=i, filtradas=len(dados), inicio=dados.data.min(), fim=dados.data.max(),
                       pregoes=dados.data.nunique(), tickers=dados.ticker.nunique())


def extrair(pasta, base, saida):
    saida.mkdir(exist_ok=False, parents=True)
    dias = recorte()
    a = pd.read_parquet(base, columns=["ticker","time"])
    a["data"] = a.time.dt.normalize()
    chaves = ["data","ticker"]
    refs, fontes = [], []
    for arq in sorted(pasta.glob("COTAHIST_A????.ZIP")):
        b, meta = ler_ano(arq,a.ticker.unique(),dias)
        print(meta["ano"],len(b),meta["pregoes"],flush=True)
        refs.append(b)
        fontes.append(meta)
    b = pd.concat(refs, ignore_index=True)
    b["classe_b3"] = b.especie.str.split().str[0]
    repetidas = b.duplicated(chaves,keep=False)
    b.loc[repetidas].to_csv(saida/"repetidas.csv",index=False)
    std = b.drop_duplicates([*chaves,"classe_b3","isin"])
    std = std[~std.duplicated(chaves,keep=False)].sort_values(["ticker","data"])
    std.to_parquet(saida/"vista.parquet",index=False)
    pd.DataFrame(fontes).to_csv(saida/"arquivos.csv",index=False)
    x = a.groupby(chaves).size().rename("barras").reset_index().merge(std,on=chaves,how="left",validate="1:1")
    x["pregao_na_base"] = x.data.isin(b.data)
    x["status"] = np.select([~x.pregao_na_base,x["isin"].isna()],
                             ["data_ausente","ticker_nao_confirmado"],default="observado")
    x.to_parquet(saida/"local.parquet",index=False)
    x.groupby([x.data.dt.year,"status"]).agg(datas=("data","nunique"),codigos=("ticker","nunique"),
                                         blocos=("ticker","size"),barras=("barras","sum")).to_csv(saida/"cobertura.csv")
    x[x.status.ne("observado")].groupby(["status","ticker"]).agg(inicio=("data","min"),
         fim=("data","max"),dias=("data","nunique"),barras=("barras","sum")).to_csv(saida/"alertas.csv")
    std.groupby(["ticker","isin","nome","classe_b3"]).data.agg(["min","max","size"]).to_csv(saida/"historico.csv")
    std.groupby(["isin","ticker","classe_b3"]).data.agg(["min","max","size"]).reset_index().to_csv(
         saida/"isin.csv",index=False)
    m = {"codigo":sha(Path(__file__)), "precos":str(base), "sha256_precos":sha(base),
         "assinatura":sha(saida/"vista.parquet"),"repetidas":int(repetidas.sum()),
         "referencia":"COTAHIST anual. Comparação posterior ao pregão, sem filtrar o sinal."}
    (saida/"manifesto.json").write_text(json.dumps(m,ensure_ascii=False,indent=2),encoding="utf8")


def comparar(a, b):
    # Exigir a classe específica quando informada. PN pode ter subtipo não documentado na CVM.
    s = a.merge(b, on=["data","ticker"],how="left",validate="m:1")
    s["especie_cvm"] = s.classe.replace({"Ações Ordinárias":"ON","Ações Preferenciais":"PN",
                                         "Units":"UNT"}).str.replace("Ações Preferenciais ","",regex=False)
    k = s.classe_b3.fillna("")
    igual = s.especie_cvm.eq(k)
    basica = s.especie_cvm.eq("PN") & k.str.startswith("PN")
    s["status"] = np.select([~s.data.isin(b.data),s["isin"].isna(),igual,basica],
              ["data_ausente","sem_codigo_unico","coincide","pn_sem_subclasse"],default="classe_divergente")
    return s


def auditar(entrada, b3, componentes, saida):
    saida.mkdir(parents=True,exist_ok=False)
    b = pd.read_parquet(b3)
    a = pd.read_parquet(entrada, columns=["time","ticker","classe","emissor","documento"])
    a["data"] = a.time.dt.normalize()
    a = a.groupby(["data","ticker","classe","emissor","documento"]).size().rename("barras").reset_index()
    c = pd.read_csv(componentes,parse_dates=["data"],usecols=["data","ticker","emissor","ausente"])
    c = c[(c.data.dt.year>=2020)&~c.ausente].drop(columns="ausente")
    s = comparar(a,b)
    s = s.merge(c.assign(cesta=True),on=["data","emissor","ticker"],how="left",validate="1:1")
    s["cesta"] = s.cesta.eq(True)
    if s.cesta.sum()!=len(c):
        raise ValueError("Vínculos ausentes")
    s.to_parquet(saida/"diario.parquet",index=False)
    s[~s.status.isin(["coincide","pn_sem_subclasse"])].groupby(
        ["ticker","emissor","classe","classe_b3","isin","status","cesta"],dropna=False
        ).agg(inicio=("data","min"),fim=("data","max"),datas=("data","size"),
              barras=("barras","sum")).to_csv(saida/"alertas.csv")
    s.groupby(["cesta","status"]).agg(codigos=("ticker","nunique"),datas=("data","nunique"),
        papeis_dia=("data","size"),barras=("barras","sum")).to_csv(saida/"resumo.csv")
    conflito = s.groupby("isin").emissor.transform("nunique").gt(1)
    s[conflito].groupby(["isin","ticker","emissor","classe","nome"]).data.agg(
        ["min","max","size"]).to_csv(saida/"isin_varios_cnpjs.csv")
    s.groupby(["emissor","ticker","classe","isin","nome","classe_b3"],dropna=False).data.agg(
        ["min","max","size"]).to_csv(saida/"vinculos.csv")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--zip",type=Path)
    p.add_argument("--base",type=Path,default=Path("dados/acoes_tickers.parquet"))
    p.add_argument("--b3",type=Path)
    p.add_argument("--componentes",type=Path)
    p.add_argument("--saida",type=Path,required=True)
    cfg = p.parse_args()
    if cfg.zip:
        extrair(cfg.zip,cfg.base,cfg.saida)
    else:
        auditar(cfg.base,cfg.b3,cfg.componentes,cfg.saida)
