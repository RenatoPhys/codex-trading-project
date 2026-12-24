"""Conferência de horários USD do BCB. A regra não lê cotação ou hora de divulgação."""
from pathlib import Path
from hashlib import sha256

import pandas as pd

from .volume import cinzas


def programa(dias):
    # Datas anuais dos comunicados. Demais exceções de fim de ano já não têm pregão.
    return pd.Series(~dias.isin(cinzas()), index=dias, name="regular")


def verificar_horarios(dias, pasta):
    fontes = pd.read_csv(Path(pasta) / "fontes.csv")
    arquivos = {f"{ano}-{mes:02}.csv" for ano in range(2019, 2027) for mes in (1, 7)}
    if set(fontes.arquivo) != arquivos or fontes.arquivo.duplicated().any():
        raise ValueError("Inventário BCB incompleto.")
    partes = []
    for r in fontes.itertuples():
        path = Path(pasta) / r.arquivo
        if sha256(path.read_bytes()).hexdigest() != r.sha256.lower():
            raise ValueError("Hash divergente em " + r.arquivo)
        f = pd.read_csv(path)
        if len(f) != r.linhas or set(f) != {"dataHoraCotacao", "tipoBoletim"}:
            raise ValueError("Extrato BCB inválido.")
        partes.append(f)
    f = pd.concat(partes, ignore_index=True)
    hora = pd.to_datetime(f.dataHoraCotacao, format="ISO8601")
    data = hora.dt.normalize()
    b = pd.crosstab(data, f.tipoBoletim).rename_axis("data")
    fechamentos = hora.where(f.tipoBoletim.eq("Fechamento")).groupby(data)
    b["primeiro_fechamento"] = fechamentos.min()
    b["ultimo_fechamento"] = fechamentos.max()
    b["pregao_b3"] = b.index.isin(dias)
    b["regular"] = programa(b.index) & b.pregao_b3
    b["registro_ate_1315"] = b.primeiro_fechamento.le(b.index + pd.Timedelta(hours=13, minutes=15))
    b["fechamentos_extras"] = b.Fechamento - 1
    # O extrato valida a coerência do calendário em conjunto, sem selecionar
    # dias em função do boletim divulgado ou do horário da publicação.
    if len(dias.difference(b.index)):
        raise ValueError("Pregão sem data BCB. Revisar o calendário antes da atribuição.")
    if not (b.loc[b.regular, "Intermediário"].eq(3) & b.loc[b.regular, "Abertura"].eq(1)
            & b.loc[b.regular, "Fechamento"].ge(1)).all():
        raise ValueError("Horário excepcional no calendário regular. Revisar antes de calcular.")
    return b
