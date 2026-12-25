"""Auditoria descritiva do relógio M5 e de vencimentos. Não remenda o @N."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

import numpy as np
import pandas as pd

from barras.dados import DATABASE, OHLC, validate_index, validate_prices
from barras.volume import agregar_m1, assinatura, calendario, cinzas, ler


VOLUME = Path("resultados/volume")
WDO = VOLUME / "fontes_ticks_001/reconciliacao/WDO_m5.csv"
JANELAS = {
    "WIN": {"h40": (540, 655), "h43": (630, 655), "win_11": (665, 700),
            "h42": (870, 895), "win_15": (905, 940)},
    "WDO": {"wdo_ampla": (595, 955)},
}


def _grade(dias, inicio, fim):
    minutos = pd.to_timedelta(np.arange(inicio, fim + 1, 5), unit="min")
    return dias.repeat(len(minutos)) + np.tile(minutos, len(dias))


def _soma(mask, dias):
    return mask.groupby(mask.index.normalize()).sum().reindex(dias, fill_value=0)


def _diario(ativo, dias, m5, fita):
    """Fita final de um código explícito por dia. Ausência de prova fica nula."""
    g = fita.groupby(fita.index.normalize())
    if g.contrato.nunique().gt(1).any() or g.fonte.nunique().gt(1).any():
        raise ValueError("Mais de um contrato ou origem na fita diária")
    f = fita.reindex(columns=OHLC)
    comp = f.eq(m5[OHLC].reindex(f.index)).all(axis=1)
    comp &= fita.quantidade.eq(m5.volume.reindex(f.index))
    if not comp.eq(fita.compativel).all():
        raise ValueError("Conciliação histórica mudou, conferir fontes")

    diario = pd.DataFrame(index=dias)
    diario["ativo"] = ativo
    diario["cinzas"] = dias.isin(cinzas())
    grupos = m5.index.to_series().groupby(m5.index.normalize())
    diario["primeira"] = grupos.min()
    diario["ultima"] = grupos.max()
    diario["m5"] = grupos.size().reindex(dias, fill_value=0)
    diario["fonte"] = g.fonte.first()
    nomes = g.contrato.first().astype("string")
    diario["contrato"] = nomes.where(nomes.str.fullmatch(ativo + r"[FGHJKMNQUVXZ]\d{2}"))
    diario["anterior"] = diario.contrato.shift()
    diario["troca_fita"] = diario.contrato.ne(diario.anterior)
    diario["m5_fita"] = g.size()
    diario["m5_compativeis"] = g.compativel.sum()
    for nome, (ini, fim) in JANELAS[ativo].items():
        grade = _grade(dias, ini, fim)
        necessario = (fim - ini) // 5 + 1
        diario[nome + "_faltas"] = necessario - _soma(m5.open.reindex(grade).notna(), dias)
        n = _soma(comp.reindex(grade, fill_value=False), dias)
        diario[nome + "_iguais"] = n.where(diario.contrato.notna())
        ok = n.eq(necessario)
        diario[nome + "_troca"] = diario.troca_fita.where(ok & ok.shift(fill_value=False))

    # Confronto estrito em toda a faixa horária de cada pesquisa, em pregões vizinhos.
    for h, blocos in ({"H40": ["h40", "win_11"], "H43": ["h43", "win_11"],
                       "H42": ["h42", "win_15"]} if ativo == "WIN"
                      else {"H41": ["wdo_ampla"]}).items():
        pares = diario[[b + "_troca" for b in blocos]].notna().all(axis=1)
        diario[h + "_troca_compativel"] = diario.troca_fita.where(pares)
    return diario


def _lacunas(ativo, diario, m5, m1, completo, fita):
    """Relata as faltas internas e também as de borda nas faixas pesquisadas."""
    dias = diario.index
    idx = _grade(dias, 0, 1435)
    dentro = idx.to_series().between(diario.primeira.reindex(idx.normalize()).to_numpy(),
                                     diario.ultima.reindex(idx.normalize()).to_numpy())
    falta = idx[~idx.isin(m5.index)]
    x = pd.DataFrame(index=falta, data={"ativo": ativo, "interna": dentro.reindex(falta)})
    mm = falta.hour * 60 + falta.minute
    janelas = []
    for nome, (ini, fim) in JANELAS[ativo].items():
        x[nome] = (mm >= ini) & (mm <= fim)
        janelas.append(nome)
    x["pesquisa"] = x[janelas].any(axis=1)
    x = x[x.interna | x.pesquisa].copy()
    x["cinzas"] = x.index.normalize().isin(cinzas())
    x["dia_sem_m5"] = ~x.index.normalize().isin(m5.index.normalize())
    x["m1"] = m1.groupby(m1.index.floor("5min")).size().reindex(x.index, fill_value=0)
    x["cinco_m1"] = x.index.isin(completo.index)
    x["fonte"] = fita.fonte
    x["contrato"] = fita.contrato
    m, f = completo.reindex(x.index), fita.reindex(x.index)
    pares = m.open.notna() & f.open.notna()
    x["m1_fita_ohlc"] = m[OHLC].eq(f[OHLC]).all(axis=1).astype("boolean").where(pares)
    x["m1_fita_volume"] = m.volume.eq(f.quantidade).astype("boolean").where(pares)
    # Os demais códigos contínuos são diagnósticos do fornecedor, não independentes.
    for sufixo in ("@", "$", "$D", "$N"):
        valores = []
        for dia in x.loc[x.pesquisa & ~x.cinzas].index.normalize().unique():
            path = DATABASE / f"{ativo}{sufixo}_t5.parquet" / f"anomesdia={dia:%Y%m%d}"
            if path.is_dir():
                valores.extend(pd.read_parquet(path, columns=["time"]).time)
        x[ativo + sufixo] = pd.Series(x.index.isin(valores), index=x.index, dtype="boolean").where(
            x.pesquisa & ~x.cinzas)
    diario["internas"] = _soma(x.interna, dias)
    diario["faltas_pesquisa"] = _soma(x.pesquisa, dias)
    return x.rename_axis("time")


def _wdo_2021():
    """Amostras auxiliares para a lacuna entre 13h55 e 15h05 de 11/10/2021."""
    data = pd.Timestamp("2021-10-11")
    grade = _grade(pd.DatetimeIndex([data]), 835, 905)
    db = DATABASE.parent / "futuros_b3.db"
    ticks = DATABASE.parents[1] / "tick data WDO"
    brutos = ticks / "mt5/WDO@N_Trade_11-10-2021.csv"
    segundos = ticks / "wdofut_segundos/main_wdo.parquet"
    rel = pd.DataFrame(index=grade)

    def registrar(nome, tempos):
        rel[nome] = pd.DatetimeIndex(tempos).floor("5min").value_counts().reindex(grade, fill_value=0)

    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as con:
        for minutos in [1, 2, 5]:
            tabela = f"WDO@N_t{minutos}"
            x = pd.read_sql_query(f'SELECT time FROM "{tabela}" WHERE time >= ? AND time < ?',
                                  con, params=("2021-10-11", "2021-10-12"), parse_dates=["time"])
            registrar(f"sqlite_m{minutos}", x.time)
            parquet = DATABASE / (tabela + ".parquet") / "anomesdia=20211011"
            registrar(f"parquet_m{minutos}", pd.read_parquet(parquet, columns=["time"]).time)
    raw = pd.read_csv(brutos, parse_dates=["time"], usecols=["time", "flags"])
    registrar("ticks_mt5", raw.loc[raw["flags"] & 24 != 0, "time"])
    segundo = pd.read_parquet(segundos, filters=[("anomesdia", "=", 20211011)],
                              columns=["data_trade"])
    registrar("segundos", segundo.data_trade)
    return rel.rename_axis("time"), dict(
        sqlite=str(db), segundos=str(segundos), ticks=str(brutos),
        ticks_sha256=sha256(brutos.read_bytes()).hexdigest(), segundos_data_sha256=assinatura(segundo))


def auditar(saida, fita_win):
    if saida.exists():
        raise FileExistsError(saida)
    dias = calendario()
    dias = dias[(dias >= "2019-01-02") & (dias <= "2026-12-21")]
    antigo = json.loads((VOLUME / "fontes_m1_001/origem.json").read_text("utf8"))
    diarios, faltas, extras, origens = [], [], [], []
    for ativo, arquivo in [("WIN", fita_win), ("WDO", WDO)]:
        m5, m1 = ler(ativo), ler(ativo, 1)
        validate_index(m5)
        validate_prices(m5, 5 if ativo == "WIN" else .5)
        completo = agregar_m1(m1)
        fita = pd.read_csv(arquivo, parse_dates=["time"],
                           usecols=["time", "fonte", "contrato", "compativel", "quantidade", *OHLC])
        fita = fita.set_index("time", verify_integrity=True)
        diario = _diario(ativo, dias, m5, fita)
        gaps = _lacunas(ativo, diario, m5, m1, completo, fita)
        extras.append(m5.loc[~m5.index.normalize().isin(dias)].assign(ativo=ativo))
        diarios.append(diario)
        faltas.append(gaps)
        anterior = next(x for x in antigo if x["ativo"] == ativo)
        d = dict(ativo=ativo, fita=str(arquivo), fita_sha256=sha256(arquivo.read_bytes()).hexdigest(),
                 fita_linhas=len(fita), fonte_m5=m5.attrs["fonte"], fonte_m1=m1.attrs["fonte"],
                 m5_linhas=len(m5), m1_linhas=len(m1), m5_sha256=assinatura(m5),
                 m1_sha256=assinatura(m1), m1_repeticoes=int(m1.index.duplicated().sum()),
                 m1_inicio=str(m1.index.min()), m1_fim=str(m1.index.max()))
        d["mesma_fotografia_m1_m5"] = all(d[k] == anterior[k] for k in ["m1_sha256", "m5_sha256"])
        origens.append(d)
        print(ativo, d, flush=True)
    wdo, busca = _wdo_2021()
    saida.mkdir(exist_ok=False, parents=True)
    geral = pd.concat(diarios)
    geral.to_csv(saida / "sessoes.csv")
    geral.loc[geral.troca_fita.fillna(False)].to_csv(saida / "trocas.csv")
    pd.concat(faltas).to_csv(saida / "lacunas.csv")
    pd.concat(extras).to_csv(saida / "fora_calendario.csv")
    wdo.to_csv(saida / "wdo_20211011.csv")
    meta = dict(inicio=str(dias[0]), fim=str(dias[-1]), sessoes=len(dias),
                codigo_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                arquivos=origens, fontes_wdo=busca)
    (saida / "fontes.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saida", type=Path, required=True)
    parser.add_argument("--fita-win", type=Path, required=True, help="Fita final de pregões inteiros")
    args = parser.parse_args()
    auditar(args.saida, args.fita_win)
