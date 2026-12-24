"""Livros de abertura a abertura com marcação M5 e disponibilidade separada."""
import numpy as np
import pandas as pd

from .motor import point_cents
from .volume import cinzas


def horario(hhmm):
    return pd.Timedelta(hhmm + ":00")


def grade(dias, entrada, saida, atraso):
    inicio = horario(entrada) + pd.Timedelta(minutes=atraso)
    fim = horario(saida)
    offsets = pd.timedelta_range(inicio, fim, freq="5min")
    if len(offsets) < 2 or offsets[-1] != fim:
        raise ValueError("Horizonte incompatível.")
    return dias.repeat(len(offsets)) + np.tile(offsets.to_numpy(), len(dias))


def cobertura(t, precos, regra, atraso):
    """Só a existência dos timestamps, sem consultar preços ou o resultado."""
    ativo, inicio, entrada, saida, _ = regra
    dias = t.index
    if not (t.disponivel_em == dias + horario(entrada)).all():
        raise ValueError("Disponibilidade incompatível com o plano.")
    idx = grade(dias, entrada, saida, atraso)
    falta = ~idx.isin(precos.index).reshape(len(dias), -1)
    c = t[["status", "disponivel_em", "candidata", "controle"]].copy()
    c["ativo"] = ativo
    c["atraso_min"] = atraso
    c["entrada"] = c.disponivel_em + pd.Timedelta(minutes=atraso)
    c["saida"] = dias + horario(saida)
    c["primeira_falta"] = pd.Series(idx.to_numpy().reshape(falta.shape)[
        np.arange(len(dias)), falta.argmax(axis=1)], index=dias).where(falta.any(axis=1))
    c["motivo"] = np.select(
        [dias.isin(cinzas()) & (horario(inicio) < pd.Timedelta(hours=13)),
         ~dias.isin(precos.index.normalize()), t.status.ne("valido"),
         falta[:, 0], falta[:, 1:-1].any(axis=1), falta[:, -1]],
        ["sem_sessao_matinal", "arquivo_sem_pregao", t.status,
         "abertura_ausente", "lacuna_em_posicao", "saida_ausente"], default="ok")
    c["elegivel"] = c.motivo.eq("ok")
    c["sinal_valido"] = t.status.eq("valido") & ~c.motivo.isin(
        ["sem_sessao_matinal", "arquivo_sem_pregao"])
    return c


def executar(t, c, precos, regra, atraso, custos):
    """Um lote por livro. Nunca deslocar eventos pela posição relativa no arquivo."""
    ativo, _, entrada, saida, _ = regra
    grid = grade(t.index, entrada, saida, atraso)
    caminho = precos.reindex(grid)
    o, f = (caminho[k].to_numpy().reshape(len(t), -1) for k in ("open", "close"))
    # Custo na entrada, depois fechamentos, depois abertura da saída. Sem H/L futuros.
    traj = np.column_stack([o[:, 0], f[:, :-1], o[:, -1]])
    pontos = (traj - o[:, :1]) * point_cents(ativo, None)
    lados = {"P": t.candidata, "B": t.controle}
    if "placebo" in t:
        lados["placebo"] = t.placebo
    mudanca = np.select(
        [~c.sinal_valido, t.candidata.eq(t.controle), t.candidata.eq(0), t.controle.eq(0)],
        ["indisponivel", "coincide", "pulou", "adicionou"], default="inverteu")
    for custo in custos:
        d = c[["ativo", "atraso_min", "candidata", "controle", "elegivel", "motivo"]].copy()
        d["mudanca"] = mudanca
        d["custo_centavos"] = custo
        livros, marcas = [], {}
        for nome, lado in lados.items():
            valido = c.sinal_valido & lado.notna()
            opera = valido & lado.ne(0)
            entrou = opera & c.motivo.ne("abertura_ausente")
            status = np.select([~valido, ~opera, ~entrou, ~c.elegivel],
                               ["indisponivel", "caixa", "expirou", "indeterminada"],
                               default="encerrada")
            bruto = pontos * lado.to_numpy()[:, None]
            bruto[~c.elegivel.to_numpy()] = np.nan
            bruto[status == "caixa"] = 0
            liquido = bruto - custo * entrou.to_numpy()[:, None]
            marcas[nome] = liquido
            d["status_" + nome] = status
            d["bruto_" + nome] = bruto[:, -1] / 100
            d[nome if nome != "placebo" else "placebo_liquido"] = liquido[:, -1] / 100
            sub = c[["ativo", "atraso_min", "disponivel_em", "entrada", "saida",
                     "primeira_falta", "motivo"]].copy()
            sub["livro"], sub["lado"], sub["status"] = nome, lado, status
            sub["preco_entrada"] = np.where(entrou, o[:, 0], np.nan)
            sub["preco_saida"] = np.where(status == "encerrada", o[:, -1], np.nan)
            sub["cenario_centavos"] = custo
            sub["custo_centavos"] = np.where(entrou, custo, 0)
            sub["bruto_centavos"] = bruto[:, -1]
            sub["liquido_centavos"] = liquido[:, -1]
            livros.append(sub.loc[opera])
        d["delta"] = d.P - d.B
        marcas["delta"] = marcas["P"] - marcas["B"]
        yield custo, d, pd.concat(livros), marcas


def conferir(regra, d, custo):
    base = d.loc[d.delta.notna()]
    iguais = base.candidata.eq(base.controle)
    if not base.loc[iguais, "delta"].eq(0).all():
        raise ValueError("Decisões idênticas com diferença financeira.")
    outra = base.loc[~iguais]
    if regra in ("V1", "V4"):
        if (not outra.candidata.eq(-outra.controle).all()
                or not outra.delta.eq(2 * outra.bruto_P).all()):
            raise ValueError("Inversão não conciliada.")
    if regra in ("V2", "V5"):
        if (not outra.candidata.eq(0).all() or not outra.delta.eq(-outra.B).all()
                or not outra.delta.eq(-outra.bruto_B + custo / 100).all()):
            raise ValueError("Descarte não conciliado.")


def drawdown(marcas):
    """Centavos por dia desde a entrada, incluindo a primeira marca de custo."""
    anteriores = np.r_[0, marcas[:-1, -1].cumsum()]
    serie = np.r_[0, (marcas + anteriores[:, None]).ravel()]
    if not np.isfinite(serie).all():
        raise ValueError("Não calcular drawdown com posição indeterminada.")
    return (np.maximum.accumulate(serie) - serie).max() / 100


def resumir(d, marcas, usar):
    z = d.loc[usar]
    if z.empty:
        return {}
    out = dict(pregoes=len(z), desacordos=int(z.candidata.ne(z.controle).sum()),
               coincidencias=int(z.candidata.eq(z.controle).sum()))
    for tipo in ("inverteu", "pulou", "adicionou"):
        out[tipo] = int(z.mudanca.eq(tipo).sum())
    for livro in ("P", "B", "delta"):
        pnl = z[livro]
        if livro != "delta":
            n = int(z["status_" + livro].eq("encerrada").sum())
            bruto = z["bruto_" + livro].sum()
            out["operacoes_" + livro] = n
            out["bruto_" + livro] = bruto
            out["equilibrio_" + livro] = bruto / n if n else np.nan
        marks = marcas[livro][np.asarray(usar)]
        if not np.array_equal(marks[:, -1], pnl.to_numpy() * 100):
            raise ValueError("Marca final diverge do livro.")
        out.update({livro: pnl.sum(), "media_" + livro: pnl.mean(),
                    "dd_m5_" + livro: drawdown(marks), "pior_" + livro: pnl.min(),
                    "sem_melhor_ano_" + livro: pnl.sum() - pnl.groupby(z.index.year).sum().max(),
                    "sem_10_melhores_" + livro: pnl.sum() - pnl.nlargest(10).clip(lower=0).sum()})
    return out
