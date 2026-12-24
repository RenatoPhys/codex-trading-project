"""Decisões V1–V5 em M5. Os preços de execução não participam dos sinais."""

import numpy as np
import pandas as pd

from .dados import OHLC


def vetor(x, n, positivo=False):
    a = np.asarray(x, dtype=float)
    if a.shape != (n,) or not np.isfinite(a).all() or (positivo and np.any(a <= 0)):
        raise ValueError("janela ou medida inválida")
    return a


def v1_faixa(L, H, closes, u):
    c, w = vetor(closes, 6), vetor(u, 6, True)
    if not np.isfinite([L, H]).all() or L > H:
        raise ValueError("faixa inválida")
    acima, abaixo = c > H, c < L
    fora = acima | abaixo
    if L == H or acima.any() == abaixo.any() or fora.all():
        return 0, 0
    s = 1 if acima.any() else -1
    k = int(fora.sum())
    base = s if k > 3 or (k == 3 and fora[-1]) else -s
    balanco = (w[fora].sum() - w[~fora].sum()) / w.sum()
    lado = base if abs(balanco) <= 1e-12 else (s if balanco > 0 else -s)
    return lado, base


def v2_recuos(abertura, closes, u, mediana):
    c, w = vetor(closes, 12), vetor(u, 12, True)
    if not np.isfinite([abertura, mediana]).all() or mediana < 0:
        raise ValueError("preço ou mediana inválida")
    d = np.diff(np.r_[abertura, c])
    D = c[-1] - abertura
    s = int(np.sign(D))
    favor, contra = s*d > 0, s*d < 0
    if abs(D) < mediana or not favor.any() or not contra.any():
        return 0, 0
    return (s if w[favor].mean() > w[contra].mean() + 1e-12 else 0), s


def v3_ancora(tp, volume, perfil, ultimo):
    p = vetor(tp, 24)
    v, m = vetor(volume, 24, True), vetor(perfil, 24, True)
    if not np.isfinite(ultimo):
        raise ValueError("fechamento ausente")
    def lado(pesos):
        gap = np.average(p - ultimo, weights=pesos)
        return 0 if abs(gap) <= 1e-9 else int(np.sign(gap))
    return lado(v), lado(m)


def v4_lider(corpos, medianas, u_win, u_wdo):
    d, m = vetor(corpos, 2), vetor(medianas, 2, True)
    a = vetor(u_win, 6, True).mean() - vetor(u_wdo, 6, True).mean()
    if d[0]*d[1] <= 0:
        return 0, 0
    s = int(np.sign(d[0]))
    f = np.abs(d)/m
    base = s if f[0] >= f[1] else -s
    return (base if abs(a) <= 1e-12 else (s if a > 0 else -s)), base


def v5_agressao(imb, corpo, p80, mediana):
    if (not np.isfinite([imb, corpo, p80, mediana]).all()
            or abs(imb) > 1 or not 0 <= p80 <= 1 or mediana < 0):
        raise ValueError("dados de negócios inválidos")
    base = -int(np.sign(corpo)) if 0 < abs(corpo) <= mediana else 0
    return (base if imb * corpo > 0 and abs(imb) >= p80 else 0), base


# Minutos desde a meia-noite em São Paulo, limites finais exclusivos.
JANELAS = {
    "V1": ("WDO", 600, 690),
    "V2": ("WDO", 840, 900),
    "V3": ("WIN", 600, 720),
    "V4": ("WIN", 840, 870),
    "V5": ("WIN", 840, 870),
}


def _indice(idx, diario=False):
    if (not isinstance(idx, pd.DatetimeIndex) or idx.tz is not None or idx.hasnans
            or not idx.is_monotonic_increasing or not idx.is_unique):
        raise ValueError("O índice deve ser local de São Paulo, crescente e sem duplicatas.")
    if diario and not idx.equals(idx.normalize()):
        raise ValueError("Calendário e negócios agregados exigem datas sem hora.")


def _fonte(dados, ativo, diario=False):
    _indice(dados.index, diario)
    if dados.attrs.get("ativo", ativo) != ativo:
        raise ValueError(f"Ativo incompatível com a chave {ativo}.")


def _passado(x, q=0.5):
    """Estatística por horário, preservando faltas nos últimos 60 pregões."""
    anterior = x.shift(1)
    contagem = anterior.notna().rolling(60, min_periods=1).sum().astype(int)
    movel = anterior.rolling(60, min_periods=40)
    estimativa = movel.median() if q == .5 else movel.quantile(q, interpolation="linear")
    estimativa.iloc[:60] = np.nan
    return estimativa, contagem


def _falha(tabela, mascara, motivo):
    # Não trocar uma falha na origem por falta de histórico na etapa seguinte.
    tabela.loc[tabela.status.eq("valido") & mascara, "status"] = motivo


def _aquecimento(tabela, observado):
    # A fonte pode começar mais tarde. Nunca estender a janela através das faltas.
    desde_inicio = observado.cummax().cumsum()
    _falha(tabela, desde_inicio <= 60, "aquecimento")


class _Bloco:
    """Uma linha por pregão do calendário, uma coluna por abertura esperada."""

    def __init__(self, tabela, ativo, inicio, fim, precos):
        self.ativo = ativo
        self.datas = tabela.index
        self.horas = np.arange(inicio, fim, 5)
        self.indice = (self.datas.repeat(len(self.horas))
                       + pd.to_timedelta(np.tile(self.horas, len(self.datas)), unit="min"))
        fonte = precos[ativo]
        _fonte(fonte, ativo)
        m5 = fonte[OHLC].reindex(self.indice).to_numpy(dtype=float)
        self.o, self.h, self.l, self.c = m5.T.reshape(4, len(self.datas), len(self.horas))
        ok = (np.isfinite(m5) & (m5 > 0)).all(axis=1).reshape(self.o.shape)
        ok &= (self.l <= np.minimum(self.o, self.c)) & (np.maximum(self.o, self.c) <= self.h)
        self.preco_ok = ok
        self.corpo = pd.Series(self.c[:, -1] - self.o[:, 0], index=self.datas).where(ok.all(axis=1))
        _falha(tabela, ~ok.all(axis=1), "preco_incompleto_" + ativo)

    def quantidades(self, tabela, volumes, inicio=0):
        """Só estima mᵢ nos horários ponderados pela regra."""
        fonte = volumes[self.ativo]
        _fonte(fonte, self.ativo)
        usados = self.horas >= inicio
        v = fonte.reindex(self.indice).to_numpy(dtype=float).reshape(self.o.shape)
        nome = "_" + self.ativo
        _falha(tabela, np.isnan(v).any(axis=1), "volume_ausente" + nome)
        _falha(tabela, (v == 0).any(axis=1), "volume_zero" + nome)
        _falha(tabela, (~np.isfinite(v) | (v < 0)).any(axis=1), "volume_invalido" + nome)
        # Em V1, a faixa inicial exige origem íntegra, mas não usa perfil próprio.
        self.v = v = v[:, usados]
        ok = self.preco_ok[:, usados] & np.isfinite(v) & (v > 0)
        x = pd.DataFrame(v, index=self.datas, columns=self.horas[usados]).where(ok)
        _aquecimento(tabela, x.notna().any(axis=1))
        perfil, n = _passado(x)
        tabela["min_obs_volume" + nome] = n.min(axis=1)
        _falha(tabela, perfil.isna().any(axis=1), "historico_volume" + nome)
        self.m = perfil.to_numpy()
        self.u = x.to_numpy() / self.m

    def referencia_corpo(self, tabela, par=False):
        self.mediana, n = _passado(self.corpo.abs())
        tabela["obs_corpo_" + self.ativo] = n
        _falha(tabela, self.mediana.isna(), "historico_corpo_" + self.ativo)
        if par:
            _falha(tabela, self.mediana.eq(0), "mediana_zero_" + self.ativo)


def _v1(t, b):
    low, high = b.l[:, :12].min(axis=1), b.h[:, :12].max(axis=1)
    c = b.c[:, 12:]
    cima, baixo = c > high[:, None], c < low[:, None]
    fora = cima | baixo
    t["L"], t["H"] = low, high
    t["k"], t["p0"] = fora.sum(axis=1), fora.mean(axis=1)
    t["ultimo_fora"], t["duas_bordas"] = fora[:, -1], cima.any(axis=1) & baixo.any(axis=1)
    t["p"] = (b.u * fora).sum(axis=1) / b.u.sum(axis=1)
    return lambda i: v1_faixa(low[i], high[i], c[i], b.u[i])


def _v2(t, b):
    b.referencia_corpo(t)
    t["D"], t["mediana"] = b.corpo, b.mediana
    d = np.diff(b.c, axis=1, prepend=b.o[:, :1])
    quadrados = d ** 2
    t["K"] = pd.Series(quadrados.max(axis=1), index=t.index) / pd.Series(
        quadrados.sum(axis=1), index=t.index
    ).replace(0, np.nan)
    sentido = d * np.sign(b.corpo.to_numpy())[:, None]
    for nome, grupo in [("favor", sentido > 0), ("contra", sentido < 0)]:
        n = t["n_" + nome] = grupo.sum(axis=1)
        t["u_" + nome] = (b.u * grupo).sum(axis=1) / np.where(n, n, np.nan)
    return lambda i: v2_recuos(b.o[i, 0], b.c[i], b.u[i], b.mediana.iat[i])


def _v3(t, b):
    tp = (b.h + b.l + b.c) / 3
    t["C"], t["simples"] = b.c[:, -1], tp.mean(axis=1)
    validos = t.status.eq("valido").to_numpy()
    for coluna, pesos in [("A", b.v), ("A0", b.m)]:
        t[coluna] = np.nan
        t.loc[validos, coluna] = np.average(tp[validos], axis=1, weights=pesos[validos])
    t["distancia_ticks"] = (t.A - t.A0).abs() / 5
    return lambda i: v3_ancora(tp[i], b.v[i], b.m[i], b.c[i, -1])


def _v4(t, win, wdo):
    atividade_ok = np.ones(len(t), bool)
    for b in (win, wdo):
        b.referencia_corpo(t, par=True)
        t["D_" + b.ativo] = b.corpo
        t["F_" + b.ativo] = b.corpo.abs() / b.mediana.replace(0, np.nan)
        t["A_" + b.ativo] = b.u.mean(axis=1)
        atividade_ok &= np.isfinite(b.u).all(axis=1)
    diferenca = t.A_WIN - t.A_WDO
    t["lider"] = np.select([diferenca > 1e-12, diferenca < -1e-12], ["WIN", "WDO"], "empate")
    t.loc[~atividade_ok, "lider"] = None
    placebo = np.full(len(t), np.nan)

    def calcular(i):
        d = [win.corpo.iat[i], wdo.corpo.iat[i]]
        m = [win.mediana.iat[i], wdo.mediana.iat[i]]
        # As forças continuam as de hoje. O placebo não salta uma sessão ausente.
        if i > 0 and atividade_ok[i-1]:
            placebo[i] = v4_lider(d, m, win.u[i-1], wdo.u[i-1])[0]
        return v4_lider(d, m, win.u[i], wdo.u[i])

    return calcular, placebo


def _v5(t, b, negocios):
    campos = ["compra", "venda", "total", "n"]
    if negocios is None:
        negocios = pd.DataFrame(index=t.index, columns=campos, dtype=float)
    _fonte(negocios, "WIN", diario=True)
    x = negocios[campos].reindex(t.index).astype(float)
    classificados = x.compra + x.venda
    fracao = classificados / x.total.where(x.total > 0)
    imb = (x.compra - x.venda) / classificados.where(classificados > 0)
    _falha(t, x.isna().any(axis=1), "negocios_ausentes")
    erro = (~np.isfinite(x).all(axis=1) | (x < 0).any(axis=1)
            | (x.total == 0) | (x.n == 0) | (classificados > x.total))
    _falha(t, erro, "negocios_invalidos")
    _falha(t, fracao < .95, "lado_insuficiente")
    pares = t.status.eq("valido")
    _aquecimento(t, x.total.notna())
    mediana, n = _passado(b.corpo.abs().where(pares))
    p80, _ = _passado(imb.abs().where(pares), .8)
    _falha(t, mediana.isna() | p80.isna(), "historico_pares")
    t["mediana"], t["p80"], t["obs_pares"] = mediana, p80, n
    t["D"], t["I"], t["fracao"] = b.corpo, imb, fracao
    t[campos] = x
    return lambda i: v5_agressao(imb.iat[i], b.corpo.iat[i], p80.iat[i], mediana.iat[i])


def decisoes(regra, precos, volumes, calendario, negocios=None):
    """Eventos sobre o índice original e decisões diárias, sem olhar a execução.

    As chaves são WIN e/ou WDO. Preços OHLC e quantidades por M5 já devem
    estar reconciliados na origem. Para V5, negócios são totais do intervalo
    [14h,14h30), com compra, venda, total e n, por data de pregão.
    """
    if regra not in JANELAS:
        raise ValueError("Regra desconhecida. Use V1, V2, V3, V4 ou V5.")
    _indice(calendario, diario=True)
    ativo, inicio, fim = JANELAS[regra]
    t = pd.DataFrame({"status": "valido"}, index=calendario)
    t["disponivel_em"] = calendario + pd.Timedelta(minutes=fim)
    t["barra_sinal"] = t.disponivel_em - pd.Timedelta(minutes=5)
    b = _Bloco(t, ativo, inicio, fim, precos)
    if regra != "V5":
        b.quantidades(t, volumes, 660 if regra == "V1" else inicio)

    if regra == "V4":
        dolar = _Bloco(t, "WDO", inicio, fim, precos)
        dolar.quantidades(t, volumes)
        calcular, placebo = _v4(t, b, dolar)
    elif regra == "V5":
        calcular = _v5(t, b, negocios)
    else:
        calcular = {"V1": _v1, "V2": _v2, "V3": _v3}[regra](t, b)

    linhas = np.flatnonzero(t.status.eq("valido"))
    lados = np.full((len(t), 2), np.nan)
    for i in linhas:
        lados[i] = calcular(i)
    t[["candidata", "controle"]] = lados
    if regra == "V4":
        t["placebo"] = placebo
    eventos = pd.Series(0, index=precos[ativo].index, dtype="int8")
    eventos.loc[t.barra_sinal.iloc[linhas]] = lados[linhas, 0].astype("int8")
    return eventos, t
