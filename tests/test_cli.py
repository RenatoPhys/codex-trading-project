import json
from pathlib import Path

import pandas as pd
import pytest

from barras.__main__ import main


def test_csv_example_and_no_overwrite(tmp_path):
    example = Path(__file__).resolve().parents[1] / "exemplo.csv"
    output = tmp_path / "saida"
    args = [
        "WIN",
        "--arquivo",
        str(example),
        "--janela",
        "2",
        "--zeragem",
        "09:30",
        "--taxa",
        "0.50",
        "--slippage",
        "1",
        "--salvar",
        str(output),
    ]
    main(args)
    report = json.loads((output / "resumo.json").read_text(encoding="utf-8"))
    trades = pd.read_csv(output / "operacoes.csv")
    curve = pd.read_csv(output / "curva.csv")
    assert report["parametros"]["estrategia"] == "donchian"
    assert report["resultado"]["drawdown_maximo"] == 23
    assert trades.bruto.tolist() == [-7, 10]
    assert trades.liquido.sum() == curve.acumulado.iat[-1] == report["resultado"]["liquido"] == -3
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 2
