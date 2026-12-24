"""Fichas sintéticas do painel. Não leem o histórico nem geram Painel.html."""
from pathlib import Path

import pytest


@pytest.fixture
def extrair(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "painel"))
    from painel import gerar

    monkeypatch.setattr(gerar, "ROOT", tmp_path.resolve())
    pasta = tmp_path / "fichas"
    pasta.mkdir()
    arquivo = pasta / "exemplo.md"

    def abrir(texto, codigo):
        arquivo.write_text(texto, encoding="utf-8-sig")
        return gerar.ficha(arquivo, codigo)

    return abrir


@pytest.mark.parametrize("codigo", ["H29", "H30", "H31"])
def test_ficha_multipla_separa_estudos_e_mantem_contexto(extrair, codigo):
    texto = """# Comparativo
Introdução geral
## Critério
Custo único
## Resultado
| Coluna A | Coluna B |
|---|---:|
| comum | 300 |
### H29
**Resultado alfa**
#### Detalhes
Só no primeiro.
### H30
**Resultado beta**
| Janela | Saldo |
|:---|---:|
| curta | -5 |
### H31
**Resultado gama**
## Limites
Verificar sempre
## Reprodução
Procedimento."""
    html = extrair(texto, codigo)
    rotulos = {"H29": "alfa", "H30": "beta", "H31": "gama"}
    assert html.startswith(f"<p><strong>Resultado {rotulos[codigo]}</strong></p>")
    assert all(rotulo not in html for chave, rotulo in rotulos.items() if chave != codigo)
    assert ("Só no primeiro." in html) == (codigo == "H29")
    assert ("<td>curta</td>" in html) == (codigo == "H30")
    for trecho in ["Introdução geral", "Custo único", "<td>comum</td>", "Verificar sempre", "Procedimento."]:
        assert html.count(trecho) == 1


def test_ficha_nivel_dois_mantem_apenas_secao_solicitada(extrair):
    html = extrair("""# Relatório
Introdução descartada
## H01
Precedente
## H02
Escolhido
### Detalhe
Informação
## H03
Seguinte
## Reprodução
Encerramento
""", "H02")
    assert html == "<p>Escolhido</p><h3>Detalhe</h3><p>Informação</p>"


@pytest.mark.parametrize("codigo", ["H38", "H39"])
def test_estudo_autonomo_conserva_subsecoes(extrair, codigo):
    texto = f"""# {codigo} · Estudo independente
**Conclusão** geral
## H24 · Exemplo de aplicação
Primeira parte
### Outras análises
Segunda parte"""
    html = extrair(texto, codigo)
    assert "Estudo independente" not in html
    assert "<strong>Conclusão</strong>" in html
    assert "<h3>H24 · Exemplo de aplicação</h3>" in html
    assert "Primeira parte" in html and "Segunda parte" in html


@pytest.mark.parametrize("cerca", ["```", "~~~"])
def test_codigo_literal_nao_interfere_com_secao_ou_tabela(extrair, cerca):
    texto = f"""# Conjunto
### H35
Esconder
### H36
Escolhido
{cerca}powershell
### H37
| nunca | tabela |
  <tag> & **literal** [url](https://example.org)

## H36
{cerca}
### H37
Outro
## Leituras
`[página](https://example.org)`
"""
    html = extrair(texto, "H36")
    assert html.startswith("<p>Escolhido</p>")
    assert "Esconder" not in html and "Outro" not in html
    assert "<table>" not in html and "<a " not in html and "<tag>" not in html
    assert "<code>### H37\n| nunca | tabela |\n  &lt;tag&gt; &amp; **literal**" in html
    assert "\n\n## H36</code></pre>" in html
    assert "<code>[página](https://example.org)</code>" in html


def test_links_tabelas_e_escape(extrair, tmp_path):
    (tmp_path / "leitura.md").write_text("ok", encoding="utf-8")
    html = extrair(r"""# Relatório
## H05
| nome | nome 2 |
|:---|---:|
| [Leia](../leitura.md#topo) | A\|B |
| **<script>** | [externo](https://example.org/d(a)?a=1&b=2) |

[ignorar](javascript:alert(1)) [arquivo](file:///etc/item) [fora](../../externo)
[ruim](https://[malformado) [ausente](ausente.md) <img src=x>
[Clique](#local)
""", "H05")
    assert html.count("<tr>") == 3 and html.count("<td>") == 4
    assert "<td>A|B</td>" in html and "<strong>&lt;script&gt;</strong>" in html
    assert html.count("<a ") == 3
    assert 'href="leitura.md#topo"' in html and 'href="fichas/exemplo.md#local"' in html
    assert 'href="https://example.org/d(a)?a=1&amp;b=2"' in html
    assert "javascript:" not in html and "file:" not in html
    assert "&lt;img src=x&gt;" in html and "ignorar" in html and "ruim" in html
