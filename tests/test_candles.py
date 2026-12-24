import pandas as pd
import pytest

from barras.candles import compressao, engolfo, falso_rompimento, rejeicao


def _bars(last):
    # Canal anterior de 95 a 105. A barra mais recente cai de 103 para 99.
    index = pd.to_datetime(["2025-02-03 17:55", "2025-02-03 18:00", "2025-02-04 09:00"])
    return pd.DataFrame(
        [(100, 105, 95, 103), (103, 104, 96, 99), last],
        columns=["open", "high", "low", "close"],
        index=index,
    )


@pytest.mark.parametrize(
    "signal,last",
    [
        (falso_rompimento, (99, 104, 94, 96)),
        (engolfo, (99, 104, 94, 103)),  # Bordas do corpo coincidem.
        (rejeicao, (100, 104, 94, 103)),  # Pavio de 6 em amplitude de 10.
        (compressao, (100, 106, 95, 105)),  # Amplitude anterior 8, ante 10.
    ],
)
def test_both_directions_and_causal_prefixes(signal, last):
    bars = _bars(last)
    mirror = (200 - bars).rename(columns={"low": "high", "high": "low"})
    for data, side in ((bars, 1), (mirror, -1)):
        expected = pd.Series([0, 0, side], index=data.index, dtype="int8")
        for end in range(len(data) + 1):
            pd.testing.assert_series_equal(signal(data.iloc[:end], 2), expected.iloc[:end])
    with pytest.raises(ValueError, match="janela"):
        signal(bars, 1)


@pytest.mark.parametrize(
    "signal,last",
    [
        (falso_rompimento, (99, 106, 94, 100)),  # Viola os dois lados.
        (falso_rompimento, (99, 104, 95, 100)),  # Apenas toca.
        (falso_rompimento, (99, 104, 94, 95)),  # Fecha na borda.
        (engolfo, (99, 104, 95, 103)),  # Sem nova mínima.
        (engolfo, (99, 104, 94, 102)),  # Corpo insuficiente.
        (rejeicao, (99, 104, 94, 103)),  # Apenas 50%.
        (rejeicao, (94, 94, 94, 94)),  # Amplitude zero.
        (compressao, (100, 106, 95, 104)),  # Fecha no limite.
    ],
)
def test_invalid_setups(signal, last):
    assert signal(_bars(last), 2).tolist() == [0, 0, 0]


def test_compression_accepts_ties_but_excludes_wider_previous_bar():
    bars = _bars((100, 106, 95, 105))
    bars.iloc[0] = (100, 104, 96, 103)
    assert compressao(bars, 2).tolist() == [0, 0, 1]
    bars.iloc[0] = (100, 104, 97, 103)
    assert compressao(bars, 2).tolist() == [0, 0, 0]
