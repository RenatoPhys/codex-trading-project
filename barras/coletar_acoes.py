"""Coleta nativa de candles no terminal já configurado da Rico (sem ordens)."""

import argparse
import json
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

TEMPOS = (16408, 1, 2, 5, 10, 15, 30, 16385)
SERVIDOR = "Rico-DEMO"


def acao(s):
    if not s.path.startswith("BOVESPA\\A VISTA\\") or "TESTE" in s.description:
        return False
    classe = s.description[12:15].strip()
    if re.fullmatch(r"[A-Z0-9]{4}[3-8]B?", s.name):
        return classe.startswith(("ON", "PN"))
    return bool(re.fullmatch(r"[A-Z0-9]{4}11", s.name) and classe == "UNT")


def gravar_json(path, obj):
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def consultar(mt, ticker, limite, fim, revisao=False):
    # O primeiro pedido pode devolver o cache de anos atrás enquanto sincroniza.
    # Conferir novamente D1 após solicitar M1 e repetir em caso de divergência.
    fim_epoch = int((fim + timedelta(days=1) - date(1970, 1, 1)).days * 86400)
    for tentativa in range(3):
        dados = {}
        for tf in TEMPOS:
            rates = mt.copy_rates_from_pos(ticker, tf, 0, limite)
            if rates is None:
                raise RuntimeError(f"t{tf} {mt.last_error()}")
            if len(rates) >= limite:
                raise RuntimeError(f"t{tf} atingiu o limite de barras do terminal")
            dados[tf] = rates[:np.searchsorted(rates["time"], fim_epoch)]
        d1 = mt.copy_rates_from_pos(ticker, 16408, 0, limite)
        if d1 is not None:
            d1 = d1[d1["time"] < fim_epoch]
        fins = {int(r[-1]["time"]) // 86400 if len(r) else None for r in dados.values()}
        if (np.array_equal(d1, dados[16408]) and len(fins) == 1 and len(d1) and
                (d1[-1]["time"] >= fim_epoch - 10 * 86400 or tentativa == 2 or revisao)):
            return dados
        time.sleep(0.5)
    raise RuntimeError("último dia divergente entre tempos ou cache em sincronização")


def revisar(mt, pasta, fim, universo, limite):
    """Segunda leitura independente após a sincronização do histórico local."""
    relatorio = pasta / "revisao.json"
    registro = json.loads(relatorio.read_text(encoding="utf-8")) if relatorio.exists() else {}
    corte = (fim + timedelta(days=1) - date(1970, 1, 1)).days * 86400
    for i, s in enumerate(universo, 1):
        if not mt.terminal_info().connected or mt.account_info().server != SERVIDOR:
            raise RuntimeError("Conexão interrompida durante a conferência.")
        out = pasta / (s + ".npz")
        selecionado = mt.symbol_info(s).select
        try:
            if not selecionado:
                mt.symbol_select(s, True)
            anterior = None
            if out.exists():
                with np.load(out, allow_pickle=False) as ar:
                    anterior = ar["16408"]
                d1 = mt.copy_rates_from_pos(s, 16408, 0, limite)
                if d1 is not None and len(anterior) and np.array_equal(d1[d1["time"] < corte], anterior):
                    registro[s] = "conferido"
                    continue
            try:
                dados = consultar(mt, s, limite, fim, revisao=True)
            except RuntimeError as exc:
                if anterior is not None:
                    raise
                # Confirmar também a indisponibilidade de outros tempos.
                falhas = []
                for tf in TEMPOS:
                    r = mt.copy_rates_from_pos(s, tf, 0, limite)
                    if r is not None and len(r):
                        break
                    falhas.append(mt.last_error()[0])
                if len(falhas) == len(TEMPOS) and set(falhas) <= {-1, 1}:
                    registro[s] = f"sem retorno nos 8 tempos ({exc})"
                    print(s, registro[s], flush=True)
                    continue
                dados = consultar(mt, s, limite, fim, revisao=True)
            if mt.account_info().server != SERVIDOR:
                raise RuntimeError("Mudança de servidor na revisão.")
            if anterior is not None and len(anterior) and (
                    dados[16408][-1]["time"] < anterior[-1]["time"] or
                    len(dados[16408]) < len(anterior) and
                    dados[16408][-1]["time"] == anterior[-1]["time"]):
                raise RuntimeError(f"Histórico recuou para {s}. Verifique a conexão.")
            tmp = out.with_suffix(".part")
            with tmp.open("wb") as fp:
                np.savez(fp, **{str(tf): r for tf, r in dados.items()})
            tmp.replace(out)
            registro[s] = "recuperado" if anterior is None else "ressincronizado"
            print(s, registro[s], len(dados[16408]), flush=True)
        finally:
            if not selecionado:
                if not mt.symbol_select(s, False):
                    print("Verifique a seleção de", s)
            if i % 20 == 0:
                gravar_json(relatorio, registro)
    gravar_json(relatorio, registro)
    print("Revisados", len(registro), flush=True)


def coletar(mt, pasta, fim, tickers, conferir=False):
    pasta.mkdir(parents=True, exist_ok=True)
    config = pasta / "universo.json"
    info = mt.terminal_info()
    conta = mt.account_info()
    if not info.connected or conta is None or conta.server != SERVIDOR:
        raise RuntimeError("Conecte o terminal à Rico-DEMO antes da coleta.")
    syms = {s.name: s for s in mt.symbols_get() if acao(s)}
    if not syms:
        raise RuntimeError("Nenhuma ação identificada no segmento à vista.")
    if config.exists():
        meta = json.loads(config.read_text(encoding="utf-8"))
        if meta["fim"] != fim.isoformat() or meta["servidor"] != SERVIDOR:
            raise ValueError("Use uma pasta de coleta nova para outra data ou servidor.")
    else:
        meta = dict(fim=fim.isoformat(), servidor=SERVIDOR, maxbars=info.maxbars,
                    inicio=datetime.now().isoformat(timespec="seconds"),
                    ativos={k: v.description for k, v in sorted(syms.items())})
        gravar_json(config, meta)
    universo = list(meta["ativos"])
    prioritarios = "PETR4 VALE3 ITUB4 B3SA3 BBAS3 BBDC4 ABEV3 WEGE3 PRIO3 AALR3".split()
    fila = [s for s in dict.fromkeys(prioritarios + universo) if s in universo and
            (not tickers or s in tickers) and not (pasta / (s + ".npz")).exists()]
    if set(tickers) - set(universo):
        raise ValueError(f"Fora do universo {set(tickers) - set(universo)}")
    if conferir:
        return revisar(mt, pasta, fim, tickers or universo, info.maxbars - 1)
    print("Universo", len(universo), "pendentes", len(fila), "fim", fim, flush=True)
    abertos = set()

    def restaurar(s):
        if s in abertos and mt.symbol_select(s, False):
            abertos.remove(s)

    try:
        for i, s in enumerate(fila):
            inicio = time.monotonic()
            if mt.account_info() is None or mt.account_info().server != SERVIDOR:
                raise RuntimeError("Conexão com a Rico-DEMO interrompida")
            # Antecipar a sincronização de um lote pequeno no Observador de Mercado.
            for proximo in fila[i:i+10]:
                if proximo not in abertos and not mt.symbol_info(proximo).select:
                    if mt.symbol_select(proximo, True):
                        abertos.add(proximo)
            try:
                dados = consultar(mt, s, info.maxbars - 1, fim)
                if mt.account_info().server != SERVIDOR:
                    raise RuntimeError("Mudança de servidor")
                out = pasta / (s + ".npz")
                tmp = out.with_suffix(".part")
                with tmp.open("wb") as fp:
                    np.savez(fp, **{str(tf): r for tf, r in dados.items()})
                tmp.replace(out)
                d1 = dados[16408]
                datas = [datetime.utcfromtimestamp(int(t)).date().isoformat()
                         for t in d1["time"][[0, -1]]] if len(d1) else []
                status = f"{datas} M1={len(dados[1])} D1={len(d1)}"
            except RuntimeError as exc:
                status = f"falha {exc}"
            finally:
                restaurar(s)
            print(f"{i+1}/{len(fila)} {s} {status} {time.monotonic()-inicio:.2f}s", flush=True)
    finally:
        for s in list(abertos):
            restaurar(s)
        if abertos:
            print("Não foi possível ocultar novamente", sorted(abertos))
    faltam = [s for s in fila if not (pasta / (s + ".npz")).exists()]
    if faltam:
        print("Pendências do primeiro passe", len(faltam), faltam)
    print("Execute novamente com --conferir para validar o cache e recuperar pendências.")


def main():
    import MetaTrader5 as mt

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pasta", type=Path, help="Pasta temporária exclusiva desta coleta")
    parser.add_argument("--terminal", default=r"C:\Program Files\MetaTrader 5\terminal64.exe")
    parser.add_argument("--fim", type=date.fromisoformat, default=date.today()-timedelta(days=1))
    parser.add_argument("--ativos", nargs="+", default=[])
    parser.add_argument("--conferir", action="store_true",
                        help="Após o primeiro passe, validar novamente e recuperar pendências")
    args = parser.parse_args()
    if not mt.initialize(args.terminal, timeout=30000):
        raise RuntimeError(mt.last_error())
    try:
        coletar(mt, args.pasta, args.fim, args.ativos, args.conferir)
    finally:
        mt.shutdown()


if __name__ == "__main__":
    main()
