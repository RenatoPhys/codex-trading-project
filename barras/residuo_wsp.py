"""R3. O WSP é usado apenas para explicar o retorno simultâneo do WIN."""
import numpy as np
import pandas as pd

from .dados import DATABASE, load_bars, validate_index, validate_prices
from .sinais_volume import _Bloco, _aquecimento, _falha, _indice
from .volume import FIM, INICIO, assinatura, calendario


def carregar_wsp():
    caminho = DATABASE / "WSP@N_t5.parquet"
    fonte = load_bars(caminho, INICIO, FIM)
    validate_index(fonte)
    idx = fonte.index
    if not idx.equals(idx.floor("5min")):
        raise ValueError("WSP fora da grade M5.")
    barras = validate_prices(fonte, 0.25)
    barras.attrs.update(ativo="WSP", fonte=str(caminho), vencimento="@N")
    datas = idx.normalize().unique()
    dias = calendario()
    janela = barras.between_time("11:30", "12:00", inclusive="left")
    blocos = janela.groupby(janela.index.normalize()).size().reindex(datas, fill_value=0)
    meta = dict(**barras.attrs, passo=0.25, ohlc_sha256=assinatura(barras),
                inicio=str(idx[0]), fim=str(idx[-1]), linhas=len(idx), pregoes=len(datas),
                duplicatas=int(idx.duplicated().sum()), nulos=int(barras.isna().sum().sum()),
                fora_calendario=datas.difference(dias).strftime("%Y-%m-%d").tolist(),
                sem_barras=dias[dias >= datas[0]].difference(datas).strftime("%Y-%m-%d").tolist(),
                blocos_completos=int(blocos.eq(6).sum()), blocos_ausentes=int(blocos.eq(0).sum()),
                blocos_parciais=int(blocos.between(1, 5).sum()))
    return barras, meta


def _ajuste(x, y, x_atual, y_atual):
    """OLS com intercepto. Ambas as escalas provêm exatamente dos mesmos dias."""
    n = len(x)
    matriz = np.column_stack([np.ones(n), x])
    coef, _, posto, _ = np.linalg.lstsq(matriz, y, rcond=None)
    if posto < 2:
        return {"status": "posto_insuficiente", "posto": int(posto)}
    if np.ptp(y) == 0:
        return {"status": "escala_WIN_nula", "posto": 2}
    media, desvio = y.mean(), y.std(ddof=1)
    a, b = coef
    erros = y - matriz @ coef
    sse = erros @ erros
    # Uma relação afim exata ainda pode deixar ruído da ordem da precisão
    # da decomposição. Impedir que esse ruído sirva como denominador.
    if np.sqrt(sse) <= np.finfo(float).eps * n * np.linalg.norm(y):
        return {"status": "escala_residuo_nula", "posto": 2}
    sigma = np.sqrt(sse / (n - 2))
    residuo = y_atual - (a + b * x_atual)
    return dict(status="valido", posto=2, a=a, b=b, sse=sse, sigma=sigma,
                media_WIN=media, desvio_WIN=desvio, residuo=residuo,
                z=residuo / sigma, z_controle=(y_atual - media) / desvio)


def sinal_r3(win, wsp, dias):
    """Decisões ao meio-dia, sem consultar preços de entrada ou de saída."""
    _indice(dias, diario=True)
    t = pd.DataFrame({"status": "valido"}, index=dias.rename("data"))
    t["barra_sinal"] = dias + pd.Timedelta(hours=11, minutes=55)
    t["disponivel_em"] = dias + pd.Timedelta(hours=12)
    precos = {"WIN": win, "WSP": wsp}
    for ativo in ("WIN", "WSP"):
        bloco = _Bloco(t, ativo, 690, 720, precos)
        t["barras_" + ativo] = bloco.preco_ok.sum(axis=1)
        t["r_" + ativo] = bloco.corpo / bloco.o[:, 0]
        if ativo == "WSP":
            t["amplitude_WSP"] = bloco.h.max(axis=1) - bloco.l.min(axis=1)
            _falha(t, t.amplitude_WSP.le(0), "amplitude_WSP_nula")
    # Guardar observações de aquecimento para estimar as referências futuras.
    par = t.status.eq("valido")
    t["par_valido"] = par
    _aquecimento(t, t.barras_WSP.gt(0))
    t["n"] = par.shift(1, fill_value=False).rolling(60, min_periods=1).sum().astype(int)
    _falha(t, t.n.lt(40), "historico_pares")
    x, y = t.r_WSP.to_numpy(), t.r_WIN.to_numpy()
    mascara = par.to_numpy()
    campos = ["posto", "a", "b", "sse", "sigma", "media_WIN", "desvio_WIN",
              "residuo", "z", "z_controle"]
    t[campos] = np.nan
    for i in np.flatnonzero(t.status.eq("valido")):
        treino = slice(i-60, i)
        usar = mascara[treino]
        ajuste = _ajuste(x[treino][usar], y[treino][usar], x[i], y[i])
        for k, v in ajuste.items():
            t.at[t.index[i], k] = v
    for nome, coluna in [("candidata", "z"), ("controle", "z_controle")]:
        z = t[coluna]
        t[nome] = (-np.sign(z)).where(z.abs() >= 1.5, 0).where(t.status.eq("valido"))
    return t
