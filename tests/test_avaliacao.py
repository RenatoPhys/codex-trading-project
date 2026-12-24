import pandas as pd
import pytest

from barras.avaliacao import walk_forward
from barras.motor import Result


def _result(sessions, fee=1, hedge_day=None):
    """Dois intervalos por pregão. Cada valor é o líquido de um trade ou None."""
    marks, trades = [], []
    for day, (first, second) in sessions.items():
        times = pd.date_range(pd.Timestamp(day) + pd.Timedelta(hours=10), periods=4, freq="5min")
        if day == hedge_day:
            # Compra, venda simultânea após queda de R$ 3, fecha a venda, recupera R$ 1.
            trades.extend([(times[0], times[3], 1, first), (times[1], times[2], -1, second)])
            marks.extend(zip(times, [-1, -4, 0, 1], [1, 0, 1, 0], [1, 2, 1, 0]))
            continue
        for i, net in ((0, first), (2, second)):
            if net is None:
                marks.extend([(times[i], 0, 0, 0), (times[i + 1], 0, 0, 0)])
            else:
                trades.append((times[i], times[i + 1], 1, net))
                marks.extend([(times[i], -fee, 1, 1), (times[i + 1], net + fee, 0, 0)])

    curve = pd.DataFrame(marks, columns=["time", "fluxo", "posicao", "abertas"]).set_index("time")
    curve["acumulado"] = curve.pop("fluxo").cumsum()
    ledger = pd.DataFrame(trades, columns=["entrada", "saida", "lado", "liquido"])
    return Result(ledger, curve, {})


@pytest.mark.parametrize("future", [-1000, 1000])
def test_january_tie_break_ignores_future_and_grid_order(future):
    a = ({"janela": 7}, _result({"2021-12-29": (5, -1), "2022-01-03": (future, 1)}))
    b = ({"janela": 9}, _result({"2021-12-29": (5, -1), "2022-01-03": (-future, 1)}))
    for grid in ([a, b], [b, a]):
        out = walk_forward(grid, [2022], min_trades=2, extras=[])
        train = out["treino"]
        assert train.liquido.tolist() == [4, 4]
        assert train.loc[train.escolhida, "parametros"].tolist() == ['{"janela":7}']
        assert out["anual"].liquido.item() == future + 1


def test_switch_preserves_drawdown_and_charges_each_entry_with_gross_exposure():
    a = _result({"2021-12-29": (10, -1), "2022-01-03": (10, -4), "2023-01-02": (50, 50)})
    b = _result(
        {"2021-12-29": (5, -1), "2022-01-03": (30, 30), "2023-01-02": (-3, -1)},
        hedge_day="2023-01-02",
    )
    out = walk_forward([({"id": "A"}, a), ({"id": "B"}, b)], [2022, 2023], 2, [2, 4])
    annual = out["anual"]
    assert annual.parametros.tolist() == ['{"id":"A"}', '{"id":"B"}'] * 3
    assert annual.loc[annual.extra == 0, "drawdown"].tolist() == [4, 5]
    summary = out["resumo"].set_index("extra")
    assert summary.pico_contratos.tolist() == [2, 2, 2]
    assert summary.operacoes.tolist() == [4, 4, 4]
    # Sem extra, o pico de 10 em 2022 cai até 1 em 2023, com três entradas após o pico.
    for extra in (0, 2, 4):
        assert summary.loc[extra, "liquido"] == 2 - 4 * extra
        assert summary.loc[extra, "drawdown"] == 9 + 3 * extra
    days = out["diario"]
    assert days.loc[days.extra == 0, "acumulado"].tolist() == [6, 2]


def test_cash_until_two_hundred_trades_and_positive_profit_and_drawdown():
    days = pd.bdate_range("2021-01-04", periods=100)
    sessions = {day: (2, -1) for day in days}
    sessions[days[-1]] = (2, None)
    sessions.update({"2022-01-03": (3, None), "2023-01-02": (4, 2)})
    grid = [
        ({"id": "A"}, _result(sessions)),
        ({"id": "B"}, _result(dict.fromkeys(sessions, (1, -1)))),
        ({"id": "C"}, _result(dict.fromkeys(sessions, (2, 1)), fee=0)),
    ]
    out = walk_forward(grid, [2022, 2023], min_trades=200, extras=[])
    train = out["treino"]
    assert train.loc[train.parametros == '{"id":"A"}', "operacoes"].tolist() == [199, 200]
    assert train.loc[train.elegivel, "ano_teste"].tolist() == [2023]
    assert out["anual"].parametros.tolist() == [None, '{"id":"A"}']
    daily = out["diario"]
    assert daily.data.tolist() == [pd.Timestamp("2022-01-03"), pd.Timestamp("2023-01-02")]
    assert daily.operacoes.tolist() == [0, 2]
    assert daily.acumulado.tolist() == [0, 6]
    assert out["resumo"].anos_ativos.item() == 1
