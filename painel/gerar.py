"""Gera Painel.html na raiz usando o acervo desta máquina. Uso: python painel/gerar.py."""

import json
import re
from html import escape, unescape
from itertools import groupby
from pathlib import Path
from urllib.parse import urlsplit

from acervo import acervo
from fabrica import fabrica

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def ficha(arquivo, codigo):
    """Põe o estudo selecionado antes do material comum às demais hipóteses."""
    def partes():
        linhas = iter(arquivo.read_text(encoding="utf-8-sig").splitlines())
        for linha in linhas:
            cerca = re.match(r"^ {0,3}(`{3,}|~{3,})", linha)
            if cerca:
                # Dentro do código até um título "### Hxx" é texto literal.
                bloco = []
                for trecho in linhas:
                    fim = trecho.strip()
                    if fim.startswith(cerca[1]) and not fim.strip(cerca[1][0]):
                        break
                    bloco.append(trecho)
                yield "pre", "\n".join(bloco)
                continue
            titulo = re.fullmatch(r" {0,3}(#{1,6})\s+(.+?)\s*", linha)
            if titulo:
                yield titulo[1], titulo[2]
            elif linha.lstrip().startswith("|"):
                yield "tabela", linha.strip()
            else:
                yield "p", linha.strip().removeprefix("- ")

    itens = list(partes())
    if itens and itens[0][0] == "#":
        itens.pop(0)
    if ("##", codigo) in itens:
        inicio = itens.index(("##", codigo)) + 1
        fim = next((i for i in range(inicio, len(itens)) if itens[i][0] == "##"), len(itens))
        itens = itens[inicio:fim]
    elif ("###", codigo) in itens:
        especificos, comuns = [], []
        secao = None
        for tipo, valor in itens:
            if tipo in {"#", "##", "###"}:
                secao = None
                if tipo == "###" and re.fullmatch(r"H\d+", valor):
                    secao = valor
                    continue
            if secao == codigo:
                especificos.append((tipo, valor))
            elif secao is None:
                comuns.append((tipo, valor))
        itens = especificos + [("p", "")] + comuns

    def referencia(titulo, destino):
        destino = unescape(destino.strip())
        try:
            url = urlsplit(destino)
            if url.scheme == "https" and url.hostname:
                return f'<a href="{escape(destino)}" target="_blank" rel="noopener noreferrer">{titulo}</a>'
            if url.scheme or url.netloc or destino.startswith(("/", "\\")):
                return titulo
            local, _, ancora = destino.partition("#")
            caminho = (arquivo.parent / local).resolve() if local else arquivo.resolve()
            if ROOT not in caminho.parents or not caminho.is_file():
                return titulo
        except (OSError, ValueError):
            return titulo
        url = caminho.relative_to(ROOT).as_posix() + ("#" + ancora if ancora else "")
        return f'<a href="{escape(url)}" target="_blank" rel="noopener">{titulo}</a>'

    def inline(linha):
        padrao = r"`([^`]+)`|\[([^\]]+)\]\(((?:[^()]|\([^()]*\))+)\)|\*\*(.+?)\*\*"
        saida, fim = [], 0
        for m in re.finditer(padrao, linha):
            saida.append(escape(linha[fim:m.start()]))
            if m[1]:
                saida.append(f"<code>{escape(m[1])}</code>")
            elif m[2]:
                saida.append(referencia(inline(m[2]), m[3]))
            else:
                saida.append(f"<strong>{inline(m[4])}</strong>")
            fim = m.end()
        return "".join(saida) + escape(linha[fim:])

    blocos = []
    for tipo, linhas in groupby(itens, key=lambda item: item[0]):
        if tipo == "tabela":
            blocos.append('<div class="scroll"><table>')
            for i, (_, linha) in enumerate(linhas):
                celulas = [c.strip().replace(r"\|", "|")
                           for c in re.split(r"(?<!\\)\|", linha.strip("|"))]
                if i == 1 and all(re.fullmatch(r":?-+:?", c) for c in celulas):
                    continue
                tag = "td" if i else "th"
                blocos.append("<tr>" + "".join(
                    f"<{tag}>{inline(c)}</{tag}>" for c in celulas
                ) + "</tr>")
            blocos.append("</table></div>")
        else:
            for _, linha in linhas:
                if tipo == "pre":
                    blocos.append(f'<pre class="scroll"><code>{escape(linha)}</code></pre>')
                elif linha:
                    tag = "h3" if tipo.startswith("#") else "p"
                    blocos.append(f"<{tag}>{inline(linha)}</{tag}>")
    return "".join(blocos)


def gerar():
    dados = {**fabrica(ROOT), **acervo(ROOT)}
    guia = (ROOT / "planos/README.md").read_text(encoding="utf-8")
    dados["regras"] = {
        chave: texto.replace("`", "")
        for chave, texto in re.findall(r"^\| `(\w+)` \| (.*) \|$", guia, re.M)
    }
    for estudo in dados["estudos"]:
        caminho = (ROOT / estudo["link"].split("#")[0]).resolve()
        if ROOT not in caminho.parents or not caminho.is_file():
            raise ValueError(f"Verifique o link de {estudo['id']}")
        estudo["ficha"] = ficha(caminho, estudo["id"])
    payload = json.dumps(dados, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    html = (HERE / "modelo.html").read_text(encoding="utf-8")
    html = html.replace("/*estilo*/", (HERE / "estilo.css").read_text(encoding="utf-8"))
    html = html.replace("/*app*/", (HERE / "app.js").read_text(encoding="utf-8"))
    html = html.replace("/*dados*/", payload.replace("<", r"\u003c"))
    destino = ROOT / "Painel.html"
    temporario = destino.with_suffix(".html.part")
    temporario.write_text(html, encoding="utf-8")
    temporario.replace(destino)
    print(f"{destino} | {len(dados['estudos'])} estudos | até {dados['datas'][-1]}")


if __name__ == "__main__":
    gerar()
