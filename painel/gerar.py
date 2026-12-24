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
    """Extrai o texto e as tabelas do estudo. Mantém os vínculos com o acervo."""
    texto = arquivo.read_text(encoding="utf-8-sig")
    partes = re.split(rf"^## {codigo}\s*$", texto, flags=re.M)
    if len(partes) > 1:
        texto = re.split(r"^## ", partes[1], flags=re.M)[0]
    else:
        texto = texto.partition("\n")[2]

    def referencia(match):
        titulo, destino = match.groups()
        destino = unescape(destino)
        url = urlsplit(destino)
        if url.scheme == "https" and url.hostname:
            return f'<a href="{escape(destino)}" target="_blank" rel="noopener noreferrer">{titulo}</a>'
        if url.scheme or url.netloc:
            return titulo
        local, _, ancora = destino.partition("#")
        caminho = (arquivo.parent / local).resolve()
        if ROOT not in caminho.parents or not caminho.is_file():
            return titulo
        url = caminho.relative_to(ROOT).as_posix() + ("#" + ancora if ancora else "")
        return f'<a href="{escape(url)}" target="_blank" rel="noopener">{titulo}</a>'

    def inline(linha):
        linha = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escape(linha))
        return re.sub(r"\[([^\]]+)\]\(([^)]+)\)", referencia, linha.replace("`", ""))

    blocos = []
    for tabela, linhas in groupby(texto.splitlines(), key=lambda x: x.startswith("|")):
        if tabela:
            blocos.append('<div class="scroll"><table>')
            for i, linha in enumerate(linhas):
                if i == 1:
                    continue
                tag = "td" if i else "th"
                celulas = linha.strip().strip("|").split("|")
                blocos.append("<tr>" + "".join(
                    f"<{tag}>{inline(c.strip())}</{tag}>" for c in celulas
                ) + "</tr>")
            blocos.append("</table></div>")
        else:
            for linha in linhas:
                if linha.strip():
                    tag = "h3" if linha.startswith("#") else "p"
                    conteudo = inline(linha.lstrip("# ").removeprefix("- "))
                    blocos.append(f"<{tag}>{conteudo}</{tag}>")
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
