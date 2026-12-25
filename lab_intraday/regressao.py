"""Mínimos quadrados em janelas fixas do calendário."""
import numpy as np


def ols(X, y, janela, minimo):
    """As linhas devem incluir até os dias sem observação. X inclui a constante."""
    X, y = np.asarray(X, float), np.asarray(y, float)
    m, p = X.shape
    if y.shape != (m,) or not p < minimo <= janela:
        raise ValueError("Dimensões ou mínimo incompatíveis")
    z, n = np.full(m, np.nan), np.zeros(m, int)
    beta, motivo = np.full((m, p), np.nan), np.full(m, "", dtype=object)
    validos = np.isfinite(X).all(axis=1) & np.isfinite(y)
    for t in range(m):
        recorte = slice(max(0, t - janela), t)
        ok = validos[recorte]
        n[t] = ok.sum()
        if not validos[t]:
            motivo[t] = "observacao_ausente"
        elif n[t] < minimo:
            motivo[t] = "treino_insuficiente"
        else:
            a, b = X[recorte][ok], y[recorte][ok]
            coef, _, posto, _ = np.linalg.lstsq(a, b, rcond=None)
            if posto != p:
                motivo[t] = "posto_insuficiente"
                continue
            escala = np.linalg.norm(b - a @ coef) / np.sqrt(n[t] - p)
            if not np.isfinite(escala) or escala <= 1e-12 * max(1, np.max(abs(b))):
                motivo[t] = "escala_degenerada"
                continue
            beta[t] = coef
            z[t] = (y[t] - X[t] @ coef) / escala
    return z, n, beta, motivo
