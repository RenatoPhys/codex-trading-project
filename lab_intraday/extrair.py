"""H43. Extração de preços por código, sem inferir emissores a partir do ticker."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from barras.dados import DATABASE, load_bars, validate_index
from barras.volume import calendario, assinatura


COLS = ["time", "open", "close", "volume", "tick_volume"]
SCHEMA = pa.schema([("time", pa.timestamp("ns")), ("ticker", pa.string()),
                    ("emissor", pa.string()), ("open", pa.float64()), ("close", pa.float64()),
                    ("fonte", pa.string()), ("volume", pa.int64()), ("tick_volume", pa.int64()),
                    ("sem_previa", pa.bool_())])


def hash_arquivo(caminho):
    h = sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(2**20), b""):
            h.update(bloco)
    return h.hexdigest()


def consultar_sqlite(c, ticker):
    if not re.fullmatch("[A-Z0-9]+", ticker):
        raise ValueError(ticker)
    tabela = f'"{ticker}_t5"'
    inicio, fim, linhas = c.execute(f"SELECT min(time),max(time),count(*) FROM {tabela}").fetchone()
    # A indicação de falta anterior é exclusivamente diagnóstica.
    f = pd.read_sql_query(f"""
        SELECT time, open, close, volume, tick_volume,
               NOT EXISTS (SELECT 1 FROM {tabela} b WHERE b.time >= substr(a.time,1,10)
                    AND b.time < substr(a.time,1,10)||' 10:30:00') AS sem_previa
        FROM {tabela} a WHERE time >= '2019-01-02' AND time < '2026-12-22'
          AND substr(time,12,5) BETWEEN '10:30' AND '10:55'""", c)
    f.time = pd.to_datetime(f.time, format="%Y-%m-%d %H:%M:%S")
    f.sem_previa = f.sem_previa.astype(bool)
    # A publicação local já identificou repetições integrais no SQLite bruto.
    # Não aceitar dois registros distintos da mesma fonte para o mesmo horário.
    n = len(f)
    f = f.drop_duplicates()
    return f, dict(inicio=inicio, fim=fim, linhas_brutas=linhas, repetidas_janela=n-len(f))


def consultar_rico(caminho):
    f = pd.read_parquet(caminho, columns=COLS, use_threads=False)
    meta = dict(inicio=str(f.time.min()), fim=str(f.time.max()), linhas_brutas=len(f),
                repetidas_janela=0)
    horas = f.time.dt.hour * 60 + f.time.dt.minute
    previas = f.time[horas.lt(630)].dt.normalize().unique()
    f = f.loc[horas.between(630, 655) & f.time.between("2019-01-02", "2026-12-21 23:59")].copy()
    f["sem_previa"] = ~f.time.dt.normalize().isin(previas)
    return f, meta


def validar(f):
    if f.time.duplicated().any() or f.time.isna().any() or f.time.dt.tz is not None:
        raise ValueError("Horários repetidos, vazios ou com fuso.")
    if not f.time.dt.floor("5min").equals(f.time):
        raise ValueError("Grade M5 inválida.")
    p = f[["open", "close"]].to_numpy(dtype=float)
    if not np.isfinite(p).all() or (p <= 0).any():
        raise ValueError("Preço inválido.")


def combinar(sql, rico):
    """Fonte fixada quando chega a primeira barra. Empate favorece o arquivo histórico."""
    validar(sql)
    validar(rico)
    a = sql.time.dt.normalize()
    b = rico.time.dt.normalize()
    primeiro_sql = sql.time.groupby(a).min()
    primeiro_rico = rico.time.groupby(b).min()
    usar_sql = primeiro_sql.le(primeiro_rico.reindex(primeiro_sql.index).fillna(pd.Timestamp.max))
    datas_sql = usar_sql.index[usar_sql]
    partes = [sql.loc[a.isin(datas_sql)].assign(fonte="SQLite"),
              rico.loc[~b.isin(datas_sql)].assign(fonte="Rico-DEMO")]
    presentes = [parte for parte in partes if len(parte)]
    f = pd.concat(presentes or partes[:1], ignore_index=True).sort_values("time")
    validar(f)
    return f


def relogio(base, c, dias):
    """Compare aberturas/fechamentos agregados a partir dos cinco M1 completos."""
    amostras = []
    for fonte, ticker in [("SQLite", "VALE3"), ("Rico-DEMO", "VALE3"),
                          ("Rico-DEMO", "ITUB4"), ("Rico-DEMO", "PETR4")]:
        def precos(tf):
            if fonte == "SQLite":
                q = f'''SELECT time,open,high,low,close FROM "{ticker}_t{tf}"
                        WHERE time >= '2019-01-02' AND time < '2026-12-22'
                        AND substr(time,12,5) BETWEEN '10:25' AND '11:04' '''
                df = pd.read_sql_query(q, c, parse_dates=["time"]).drop_duplicates()
                x = df.set_index("time").sort_index()
            else:
                x = load_bars(base / f"{ticker}_t{tf}.parquet", dias[0].date(), dias[-1].date())
                x = x.between_time("10:25", "11:04")
            validate_index(x)
            return x.loc[x.index.normalize().isin(dias)]

        m1, m5 = precos(1), precos(5).between_time("10:30", "10:55")
        if not m1.index.floor("min").equals(m1.index):
            raise ValueError("M1 fora da grade")
        grupos = m1.groupby(m1.index.floor("5min"))
        blocos = grupos.agg(dict(open="first", high="max", low="min", close="last"))
        blocos = blocos.loc[grupos.size() == 5]
        for deslocamento in [-5, 0, 5]:
            m1_eq = blocos.shift(-deslocamento, freq="min")
            idx = m5.index.intersection(m1_eq.index)
            iguais = m5.loc[idx].eq(m1_eq.loc[idx]).all(axis=1)
            diferenca = (m5.loc[idx] - m1_eq.loc[idx]).abs()
            amostras.append(dict(fonte=fonte, ticker=ticker, inicio=m5.index.min(),
                                 fim=m5.index.max(), deslocamento_m1_min=deslocamento,
                                 pares=len(idx), ohlc_identicos=int(iguais.sum()),
                                 aberturas_iguais=int(diferenca.open.eq(0).sum()),
                                 fechamentos_iguais=int(diferenca.close.eq(0).sum()),
                                 desvio_max_close=diferenca.close.max(),
                                 sha256_m1=assinatura(m1), sha256_m5=assinatura(m5)))
    return pd.DataFrame(amostras)


def reservar(parquet, saida):
    if parquet.exists() or saida.exists():
        raise FileExistsError("Use uma pasta e um Parquet inéditos.")
    saida.mkdir(parents=True, exist_ok=False)
    parquet.parent.mkdir(parents=True, exist_ok=True)


def extrair(raiz, parquet, saida):
    base = raiz / "acoes_b3"
    bd = (raiz / "sqlite/acoes_b3.db").resolve(strict=True)
    catalogo = base / "_controle/series.csv"
    inventario = Path("historico/2026-12-23/evidencias/ativos_sqlite.csv")
    fichas = pd.read_csv(catalogo).query("tempo == 'M5'")
    rico = fichas.loc[fichas.fonte.eq("Rico-DEMO")].set_index("ativo", verify_integrity=True)
    hist = pd.read_csv(inventario)
    hist = hist.loc[hist.fonte.eq("SQLite ações")]
    m5 = hist.loc[hist.tempo.eq("M5")].set_index("ativo", verify_integrity=True)
    dias = calendario()
    dias = dias[(dias >= "2019-01-02") & (dias <= "2026-12-21")]
    info = dict(banco=str(bd), bytes=bd.stat().st_size, mtime_ns=bd.stat().st_mtime_ns,
                inventario=str(inventario), sha256_inventario=hash_arquivo(inventario),
                catalogo=str(catalogo.resolve()), sha256_catalogo=hash_arquivo(catalogo),
                codigos_historicos=hist.ativo.nunique(), fim_geral=hist.fim.max(),
                fonte_id="sem cadastro por data nesta etapa", time="abertura em São Paulo")
    reservar(parquet, saida)
    fontes, cobertura, comuns = [], [], []
    with closing(sqlite3.connect(bd.as_uri()+"?mode=ro", uri=True)) as c:
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        tabelas = [t for t, in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        tabelas_m5 = {t[:-3] for t in tabelas if re.fullmatch("[A-Z0-9]+_t5", t)}
        info.update(tabelas=len(tabelas), tabelas_m5=len(tabelas_m5),
                    schema=c.execute('PRAGMA table_info("PETR4_t5")').fetchall(),
                    exemplo=c.execute("SELECT typeof(time),time FROM PETR4_t5 LIMIT 1").fetchone())
        universo = sorted(tabelas_m5 | set(rico.index))
        if not set(m5.index) <= tabelas_m5:
            raise ValueError("Tabelas do inventário ausentes no banco")
        with parquet.open("xb") as dest, pq.ParquetWriter(dest, SCHEMA, compression="zstd") as out:
            for i, ticker in enumerate(universo, 1):
                frames = {}
                for fonte in ["SQLite", "Rico-DEMO"]:
                    if fonte == "SQLite" and ticker in tabelas_m5:
                        f, meta = consultar_sqlite(c, ticker)
                        origem = f"{bd}#{ticker}_t5"
                        esperado = m5.at[ticker, "linhas"] if ticker in m5.index else 0
                    elif fonte == "Rico-DEMO" and ticker in rico.index:
                        origem = str((base / rico.at[ticker, "caminho"]).resolve())
                        f, meta = consultar_rico(origem)
                        esperado = rico.at[ticker, "linhas"]
                    else:
                        continue
                    if meta["linhas_brutas"] != esperado:
                        raise ValueError(f"{ticker} {fonte} difere do catálogo")
                    validar(f)
                    f = f.sort_values("time")
                    dentro = f.time.dt.normalize().isin(dias)
                    fontes.append(dict(ticker=ticker, fonte=fonte, caminho=origem, **meta,
                                       janela=len(f), fora_calendario=int((~dentro).sum()),
                                       sha256_janela=assinatura(f.reset_index(drop=True))))
                    frames[fonte] = f.loc[dentro].copy()
                vazio = next(iter(frames.values())).iloc[:0].copy()
                a = frames.get("SQLite", vazio)
                b = frames.get("Rico-DEMO", vazio)
                if len(a) and len(b):
                    for minutos in [-5, 0, 5]:
                        pares = a.set_index("time").join(
                            b.set_index("time").shift(-minutos, freq="min"),
                            how="inner", rsuffix="_rico")
                        comuns.append(dict(ticker=ticker, deslocamento_rico_min=minutos,
                                           n=len(pares), mesmo_volume=pares.volume.eq(pares.volume_rico).sum(),
                                           mesmos_precos=(pares.open.eq(pares.open_rico) &
                                                          pares.close.eq(pares.close_rico)).sum(),
                                           mesmo_sinal=(np.sign(pares.close-pares.open) ==
                                                        np.sign(pares.close_rico-pares.open_rico)).sum()))
                f = combinar(a, b)
                if len(f):
                    f["ticker"] = ticker
                    f["emissor"] = None
                    out.write_table(pa.Table.from_pandas(f, schema=SCHEMA, preserve_index=False))
                    for fonte, g in f.groupby("fonte"):
                        por_dia = g.groupby(g.time.dt.normalize())
                        completo = por_dia.size().eq(6)
                        parado = g.open.eq(g.close).groupby(g.time.dt.normalize()).all()
                        cobertura.append(dict(ticker=ticker, fonte=fonte, inicio=g.time.min(),
                                              fim=g.time.max(), linhas=len(g), dias=len(completo),
                                              completos=int(completo.sum()),
                                              completos_sem_previa=int((completo & por_dia.sem_previa.first()).sum()),
                                              completos_6_neutros=int((completo & parado).sum()),
                                              sem_volume=int(g.volume.le(0).sum())))
                if i % 100 == 0:
                    print(f"{i}/{len(universo)}", flush=True)
        relogio(base, c, dias).to_csv(saida/"relogio.csv", index=False)
    fontes = pd.DataFrame(fontes)
    cobertura = pd.DataFrame(cobertura)
    fontes.to_csv(saida/"fontes.csv", index=False)
    cobertura.to_csv(saida/"cobertura.csv", index=False)
    pd.DataFrame(comuns).to_csv(saida/"sobreposicao.csv", index=False)
    linhas = pq.ParquetFile(parquet).metadata.num_rows
    if linhas != cobertura.linhas.sum():
        raise RuntimeError("Perda de linhas na gravação")
    info.update(arquivo=str(parquet.resolve()), sha256=hash_arquivo(parquet), linhas=linhas,
                tickers=cobertura.ticker.nunique(), inicio=cobertura.inicio.min(),
                fim=cobertura.fim.max())
    (saida/"manifesto.json").write_text(json.dumps(info, indent=2, default=str,
                                                  ensure_ascii=False), encoding="utf-8")
    print(info["linhas"], info["tickers"], info["sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raiz", type=Path, default=DATABASE.parent)
    parser.add_argument("--parquet", type=Path, required=True)
    parser.add_argument("--saida", type=Path, required=True)
    cfg = parser.parse_args()
    extrair(cfg.raiz, cfg.parquet, cfg.saida)
