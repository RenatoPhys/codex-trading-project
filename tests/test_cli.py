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


def test_pattern_exports_and_fixed_rules(tmp_path):
    example = Path(__file__).resolve().parents[1] / "exemplo.csv"
    output = tmp_path / "pattern"
    args = ["WIN", "--arquivo", str(example), "--estrategia", "pattern_rsi"]
    main(args + ["--salvar", str(output)])
    report = json.loads((output / "resumo.json").read_text(encoding="utf-8"))
    assert report["parametros"]["janela"] == 9
    assert report["resultado"]["capital_final"] == 5000
    assert pd.read_csv(output / "anual.csv").operacoes.tolist() == [0]
    assert pd.read_csv(output / "curva_diaria.csv").capital.tolist() == [5000]
    fast = tmp_path / "rapido"
    main(args + ["--rapido", "--salvar", str(fast)])
    assert [f.name for f in fast.iterdir()] == ["resumo.json"]
    assert json.loads((fast / "resumo.json").read_text(encoding="utf-8")) == report
    for bad in [["WDO", *args[1:]], [*args, "--minutos", "10"], [*args, "--taxa", "1"]]:
        with pytest.raises(SystemExit):
            main(bad)
