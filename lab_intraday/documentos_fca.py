"""Consulta pública dos formulários FCA da CVM ausentes do anexo anual."""
import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile

import pandas as pd
from .cadastro import ler


ENDERECO = ("https://www.rad.cvm.gov.br/ENETCONSULTA/frmDownloadDocumento.aspx"
            "?CodigoInstituicao=1&NumeroSequencialDocumento=")
MAXIMO_BYTES = 8 * 1024 * 1024
COLUNAS = ("CNPJ_Companhia Data_Referencia Versao ID_Documento Nome_Empresarial "
           "Valor_Mobiliario Sigla_Classe_Acao_Preferencial Classe_Acao_Preferencial "
           "Codigo_Negociacao Composicao_BDR_Unit Mercado Sigla_Entidade_Administradora "
           "Entidade_Administradora Data_Inicio_Negociacao Data_Fim_Negociacao Segmento "
           "Data_Inicio_Listagem Data_Fim_Listagem").split()
ESPECIES = {"1": "Ações Ordinárias", "2": "Debêntures", "3": "Debêntures Conversíveis",
            "4": "Bônus de Subscrição", "6": "Nota Comercial",
            "12": "Certificados de Recebíveis Imobiliários", "21": "Ações Preferenciais",
            "23": "Units"}
MERCADOS = {"1": "Balcão Não-Organizado", "2": "Balcão Organizado", "3": "Bolsa",
            "4": "Bolsa/Balcão Organizado"}
SEGMENTOS = {"3": "Nível 1 de Governança Corporativa", "4": "Nível 2 de Governança Corporativa",
             "5": "Novo Mercado", "6": "Básico"}
CLASSES = {"1": "PNA", "2": "PNB", "3": "PNC", "4": "PND", "5": "PNE", "6": "PNF"}


def url_oficial(numero, endereco):
    if not re.fullmatch(r"[0-9]{1,10}", numero):
        raise ValueError("Número de documento inválido")
    url = ENDERECO + numero
    if endereco not in (url, url.replace("https:", "http:", 1)):
        raise ValueError("URL não corresponde ao ID e ao domínio oficial")
    return url


def priorizar(arquivos, exposicao):
    """Um voto por bloco completo de cada papel da cesta, inclusive aquecimento."""
    partes = []
    for path in sorted(arquivos.glob("fca_cia_aberta_????.zip")):
        with zipfile.ZipFile(path) as z, z.open(path.stem + ".csv") as f:
            partes.append(pd.read_csv(f, encoding="latin1", sep=";", dtype=str))
    g = pd.concat(partes, ignore_index=True).rename(
        columns={"CNPJ_CIA": "emissor", "ID_DOC": "documento_geral"})
    d = pd.read_csv(exposicao, usecols=["data", "ticker", "emissor", "defasado",
                                        "documento", "documento_geral"],
                    dtype={"documento": str, "documento_geral": str})
    d = d.loc[d.defasado].copy()
    if d.duplicated(["data", "ticker"]).any():
        raise ValueError("Exposição duplicada")
    resumo = d.groupby(["emissor", "documento_geral"], as_index=False).agg(
        blocos=("data", "size"), inicio=("data", "min"), fim=("data", "max"),
        tickers=("ticker", lambda v: ",".join(sorted(set(v)))))
    r = resumo.merge(g, how="left", on=["emissor", "documento_geral"], validate="1:1")
    if not (r.CATEG_DOC.eq("FCA") & r.DT_RECEB.lt(r.inicio)).all():
        raise ValueError("Documento ausente no índice ou recebido tarde demais")
    r["url"] = [url_oficial(z.documento_geral, z.LINK_DOC) for z in r.itertuples()]
    r = r.sort_values(["blocos", "DT_REFER", "emissor", "documento_geral"],
                      ascending=[False, True, True, True]).reset_index(drop=True)
    return r, d


def ler_membro(z, nome):
    arqs = [i for i in z.infolist() if i.filename == nome]
    if len(arqs) != 1 or arqs[0].file_size > MAXIMO_BYTES:
        raise ValueError(f"Membro ausente, repetido ou muito grande ({nome})")
    return z.read(arqs[0])


def xml(dados):
    # Há arquivos que anunciam UTF-8, mas contêm texto Windows-1252.
    try:
        texto = dados.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = dados.decode("latin1")
    if re.search(r"<!DOCTYPE|<!ENTITY", texto, re.IGNORECASE):
        raise ValueError("Declaração XML não admitida")
    return ET.fromstring(texto)


def data(v):
    if not v or v.startswith("0001-01-01"):
        return ""
    formato = "%d/%m/%Y" if "/" in v else "%Y-%m-%d"
    return datetime.strptime(v.split("T")[0].split(" ")[0], formato).date().isoformat()


def ler_texto(n, chave):
    return (n.findtext(chave) or "").strip()


def conferir(doc, z, tipo):
    if tipo == "novo":
        chaves = ("./DadosEmpresa/CnpjEmpresa", "./DadosEmpresa/CodigoCVM",
                  "./Documento/VersaoDocumento", ".//AnoReferencia")
    else:
        chaves = ("CompanhiaAberta/NumeroCnpjCompanhiaAberta", "CompanhiaAberta/CodigoCvm",
                  "NumeroVersaoDocumento", "DataReferenciaDocumento")
    cnpj, cod, versao, ref = [ler_texto(doc, k) for k in chaves]
    campos = [(cnpj, z.emissor, "CNPJ"), (cod, z.CD_CVM, "código CVM"),
              (versao, z.VERSAO, "versão")]
    for obtido, esperado, nome in campos:
        if re.sub(r"\D", "", obtido) != re.sub(r"\D", "", esperado):
            raise ValueError(f"{nome} divergente ({obtido}, {esperado})")
    if tipo == "novo":
        if ref != z.DT_REFER[:4]:
            raise ValueError("Ano divergente")
    elif data(ref) != z.DT_REFER:
        raise ValueError("Referência divergente")
    if tipo == "externo":
        if ler_texto(doc, "NumeroSequencialDocumento") != z.documento_geral:
            raise ValueError("ID divergente")
        if data(ler_texto(doc, "DataEntrega")) != z.DT_RECEB:
            raise ValueError("Data de entrega divergente")


def antigo(n):
    def opcao(base, parte):
        return ler_texto(base, parte + "/Dominio/CodigoOpcao")
    classe = opcao(n, "ClasseAcao")
    sigla = CLASSES.get(classe, "")
    descricao = ler_texto(n, "ClasseAcao/DescricaoOpcaoDominio")
    if descricao and not sigla:
        raise ValueError(f"Classe desconhecida {classe} {descricao}")
    mercados = n.findall("MercadosNegociacao/MercadoNegociacao")
    for m in mercados or [ET.Element("vazio")]:
        yield [ler_texto(n, "ValorMobiliarioNegociado/DescricaoOpcaoDominio"),
               sigla, descricao, ler_texto(n, "CodigoNegociacao"), ler_texto(n, "ComposicaoBDRUnit"),
               ler_texto(n, "MercadoNegociacao/DescricaoOpcaoDominio"),
               ler_texto(m, "EntidadeAdministradora/SiglaOpcaoDominio"),
               ler_texto(m, "EntidadeAdministradora/DescricaoOpcaoDominio"),
               data(m.findtext("DataInicioNeg")), data(m.findtext("DataFimNeg")),
               ler_texto(m, "Segmento/DescricaoOpcaoDominio"),
               data(m.findtext("DataInicioRelc")), data(m.findtext("DataFimRelc"))]


def moderno(n):
    sub = "AcoesBdrsUnitsAdmitidosNegociacao/"
    classe = ler_texto(n, sub + "ClasseAcaoPreferencial")
    sigla = CLASSES.get(classe, "")
    if classe not in ("", "0") and not sigla:
        raise ValueError(f"Classe desconhecida {classe}")
    desc = "Preferencial Classe " + sigla[-1] if sigla else ""
    especie = ler_texto(n, "ValorMobiliarioNegociado")
    codigo = ler_texto(n, sub + "CodigoNegociacao")
    mercado = ler_texto(n, "MercadoVmCapitalNegociado")
    entidade = ler_texto(n, "EntidadeAdministradoraMercado")
    segmento = ler_texto(n, "SegmentoNegociacao")
    if codigo and (especie not in ESPECIES or mercado not in MERCADOS or entidade not in ("0", "75", "")):
        raise ValueError(f"Domínio não conferido para {codigo} ({especie}, {mercado}, {entidade})")
    yield [ESPECIES.get(especie, "Código " + especie), sigla, desc, codigo,
           ler_texto(n, sub + "ComposicaoBdrUnit"), MERCADOS.get(mercado, ""),
           "B3" if entidade == "75" else "",
           "B3 S.A. - Brasil, Bolsa, Balcão." if entidade == "75" else "",
           data(n.findtext("DtInicioNegociacao")), data(n.findtext("DtFimNegociacao")),
           SEGMENTOS.get(segmento, ""), data(n.findtext("DtInicioListagem")),
           data(n.findtext("DtFimListagem"))]


def extrair(caminho, z):
    with zipfile.ZipFile(caminho) as arq:
        doc = xml(ler_membro(arq, "FormularioCadastral.xml"))
        conferir(doc, z, "externo")
        nomes = [nome for nome in arq.namelist() if nome.lower().endswith(".fca")]
        if len(nomes) != 1:
            raise ValueError("Quantidade inesperada de arquivos FCA")
        dados = ler_membro(arq, nomes[0])
    with zipfile.ZipFile(io.BytesIO(dados)) as fca:
        if "ValorMobiliarioMercadoNegociacao.xml" in fca.namelist():
            tipo = "antigo"
            conferir(xml(ler_membro(fca, "Documento.xml")), z, tipo)
            secao = xml(ler_membro(fca, "ValorMobiliarioMercadoNegociacao.xml"))
            if secao.tag != "ArrayOfValorMobiliario":
                raise ValueError("Seção de valores desconhecida")
            linhas = [v for n in secao.findall("ValorMobiliario") for v in antigo(n)]
        elif {"Documento.xml", "FormularioCadastral.xml", "DRI.xml"}.issubset(fca.namelist()):
            # No leiaute antigo o próprio membro pode faltar. Registrar a falta
            # sem confundi-la com uma seção lida e explicitamente vazia.
            conferir(xml(ler_membro(fca, "Documento.xml")), z, "antigo")
            if any("mobiliario" in x.lower() for x in fca.namelist()):
                raise ValueError("Nome inesperado do membro de valores mobiliários")
            cab = [z.emissor, z.DT_REFER, z.VERSAO, z.documento_geral, z.DENOM_CIA]
            return [cab + [""]*13], "antigo_sem_anexo", 0, hashlib.sha256(dados).hexdigest()
        else:
            tipo = "novo"
            if len(fca.namelist()) != 1:
                raise ValueError("Conteúdo FCA desconhecido")
            root = xml(ler_membro(fca, fca.namelist()[0]))
            conferir(root, z, tipo)
            secao = root.find(".//ValoresMobiliarios")
            if secao is None:
                raise ValueError("Seção de valores ausente")
            linhas = [v for n in secao.findall("ValoresMobiliariosNegociados") for v in moderno(n)]
        if len(secao) and not linhas:
            raise ValueError("Seção preenchida em formato não reconhecido")
    # A linha sem valor mobiliário registra a existência de documento com seção vazia.
    cab = [z.emissor, z.DT_REFER, z.VERSAO, z.documento_geral, z.DENOM_CIA]
    return [cab + v for v in (linhas or [[""]*13])], tipo, len(linhas), hashlib.sha256(dados).hexdigest()


def confrontar(exp, ativos, anteriores, vazios):
    chaves = ["data", "ticker", "emissor", "documento"]
    e = exp.merge(anteriores[chaves + ["classe"]], on=chaves, how="left", validate="1:1")
    if e.classe.isna().any():
        raise ValueError("Exposição sem classe na base anterior")
    d = e.merge(ativos, left_on=["documento_geral", "emissor", "ticker"],
                right_on=["ID_Documento", "CNPJ_Companhia", "Codigo_Negociacao"], how="left")
    d["classe_nova"] = (d.Valor_Mobiliario.fillna("") + " " +
                         d.Sigla_Classe_Acao_Preferencial.fillna("")).str.strip()
    d["situacao"] = "confirmado"
    d.loc[d.classe.ne(d.classe_nova), "situacao"] = "classe_divergente"
    valido = d.Data_Inicio_Negociacao.fillna("").ne("")
    for campo in ["Negociacao", "Listagem"]:
        ini = d["Data_Inicio_" + campo].fillna("")
        fim = d["Data_Fim_" + campo].fillna("")
        valido &= (ini <= d.data) & (fim.eq("") | (d.data < fim))
    d.loc[~valido, "situacao"] = "vigencia_nao_confirmada"
    d.loc[~d.Sigla_Entidade_Administradora.isin(["B3", "BM&FBOVESPA"]) |
          ~d.Mercado.eq("Bolsa"), "situacao"] = "mercado_nao_confirmado"
    d.loc[d.ID_Documento.isna(), "situacao"] = "ticker_ausente"
    d.loc[d.documento_geral.isin(vazios), "situacao"] = "secao_vazia"
    d.loc[d.duplicated(chaves, keep=False), "situacao"] = "ambiguo"
    return d.drop_duplicates(chaves)


def volumes_repetidos(exposicao, acoes):
    """Audita os seis volumes e contagens da cesta. Não usa preços nem rendimentos."""
    cols = ["data", "ticker", "emissor", "documento_geral", "defasado"]
    cesta = pd.read_csv(exposicao, usecols=cols, parse_dates=["data"], dtype={"documento_geral": str})
    a = pd.read_parquet(acoes, columns=["time", "ticker", "emissor", "fonte", "volume", "tick_volume"])
    a["data"] = a.time.dt.normalize()
    b = cesta.merge(a, on=["data", "ticker", "emissor"], validate="1:m").sort_values("time")
    if not len(b) == len(cesta) * 6 or b.duplicated(["ticker", "time"]).any():
        raise ValueError("Blocos incompatíveis com os componentes da cesta")
    q = b.groupby(cols+["fonte"], as_index=False).agg({"volume": tuple, "tick_volume": tuple})
    if not q.volume.str.len().eq(6).all():
        raise ValueError("Bloco sem seis volumes de uma mesma fonte")
    repetidos = q[q.duplicated(["data", "volume", "tick_volume"], keep=False)]
    return repetidos, len(q)


def auditar(args, ranking, exp):
    lote = ranking.head(args.limite)
    itens, controle = [], []
    for z in lote.itertuples():
        arquivo = args.cache / (z.documento_geral + ".zip")
        linhas, tipo, qtde, sha = extrair(arquivo, z)
        with zipfile.ZipFile(arquivo) as pacote:
            doc = xml(ler_membro(pacote, "FormularioCadastral.xml"))
        itens.extend(linhas)
        controle.append(dict(documento_geral=z.documento_geral, emissor=z.emissor, url=z.url,
            DT_RECEB=z.DT_RECEB, DT_REFER=z.DT_REFER, VERSAO=z.VERSAO, CD_CVM=z.CD_CVM,
            protocolo=doc.findtext("ProtocoloEntrega"), data_entrega=doc.findtext("DataEntrega"),
            pendencia_xml=doc.findtext("IndicadorPendenciaDocumento"),
            arquivo_valido_xml=doc.findtext("IndicadorArquivoValido"),
            arquivo=str(arquivo), bytes=arquivo.stat().st_size, esquema=tipo, valores=qtde,
            sha256_fca=sha, sha256_zip=hashlib.sha256(arquivo.read_bytes()).hexdigest()))
    ativos = pd.DataFrame(itens, columns=COLUNAS)
    protocolo = pd.DataFrame(controle)
    ausentes = protocolo.loc[protocolo.esquema.eq("antigo_sem_anexo"), "documento_geral"]
    vazios = protocolo.loc[protocolo.valores.eq(0) & ~protocolo.documento_geral.isin(ausentes), "documento_geral"]
    anteriores = pd.read_parquet(args.acoes, columns=["time", "ticker", "emissor", "documento", "classe"])
    anteriores = anteriores[anteriores.time.dt.minute.eq(30) & anteriores.time.dt.hour.eq(10)].copy()
    anteriores["data"] = anteriores.time.dt.strftime("%Y-%m-%d")
    d = confrontar(exp[exp.documento_geral.isin(lote.documento_geral)], ativos, anteriores, vazios)
    d.loc[d.documento_geral.isin(ausentes), "situacao"] = "anexo_ausente"
    if len(d) != lote.blocos.sum() or ativos.ID_Documento.nunique() != len(lote):
        raise ValueError("Perda de registros no cruzamento")
    resumo = d.groupby(["emissor", "ticker", "documento_geral", "situacao"]).agg(
        primeiro=("data", "min"), ultimo=("data", "max"), blocos=("data", "size"),
        avaliacao=("data", lambda datas: datas.ge("2020-01-01").sum())).reset_index()
    geral = d.groupby([d.data.str[:4].rename("ano"), "situacao"]).agg(
        blocos=("data", "size"), documentos=("documento_geral", "nunique"),
        emissores=("emissor", "nunique"), pregoes=("data", "nunique"))
    padrao, fontes = ler(args.cvm)
    if list(padrao.columns[:18]) != COLUNAS:
        raise ValueError("Esquema FCA mudou")
    if padrao.ID_DOC.isin(lote.documento_geral).any():
        raise ValueError("Anexo anual já contém versão solicitada")
    repetidos, total = volumes_repetidos(args.exposicao, args.acoes)
    historico = padrao[padrao.Codigo_Negociacao.isin(repetidos.ticker)]
    args.saida.mkdir(parents=True, exist_ok=False)
    for arq, df in [("valor_mobiliario", ativos), ("protocolos", protocolo), ("fontes", fontes),
                    ("prioridade", ranking), ("blocos", d), ("confronto", resumo),
                    ("volumes_coincidentes", repetidos), ("historico_coincidencias", historico)]:
        df.to_csv(args.saida / (arq + ".csv"), index=False)
    geral.to_csv(args.saida/"anual.csv")
    caminhos = [args.acoes, args.exposicao, Path(__file__), args.saida/"valor_mobiliario.csv",
                args.cache/"prioridade.csv", args.cache/"coletar.ps1", args.cache/"complementar.ps1"]
    info = dict(gerado=datetime.now(timezone.utc).isoformat(), documentos=len(lote),
                emissores=lote.emissor.nunique(), vazios=vazios.tolist(), blocos=len(d),
                blocos_cesta=total, datas_volume_identico=repetidos.data.nunique(),
                bytes=int(protocolo.bytes.sum()), faltantes=len(ranking)-len(lote), sem_anexo=ausentes.tolist(),
                assinaturas={str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in caminhos if p.is_file()})
    (args.saida/"manifesto.json").write_text(json.dumps(info, indent=2, ensure_ascii=False),
                                              encoding="utf-8")
    print(geral.to_string())
    print(resumo.groupby("situacao")[["blocos", "avaliacao"]].sum().to_string())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cvm", type=Path, default=Path("dados/cvm_fca_001"))
    p.add_argument("--exposicao", type=Path, default=Path("resultados/lab_defasagem_001/exposicao_principal.csv"))
    p.add_argument("--cache", type=Path, default=Path("dados/h43_fca_001"))
    p.add_argument("--acoes", type=Path, default=Path("dados/acoes_historicas.parquet"))
    p.add_argument("--limite", type=int, default=293)
    p.add_argument("--fila", action="store_true")
    p.add_argument("--saida", type=Path)
    args = p.parse_args()
    ranking, exp = priorizar(args.cvm, args.exposicao)
    if not 1 <= args.limite <= len(ranking):
        p.error("Limite fora da quantidade de documentos")
    if args.fila:
        args.cache.mkdir(parents=True, exist_ok=True)
        ranking.head(args.limite)[["documento_geral", "url"]].to_csv(
            args.cache / "prioridade.csv", index=False, mode="x")
    elif args.saida:
        auditar(args, ranking, exp)
    else:
        print(ranking.head(args.limite)[["documento_geral", "tickers", "blocos"]].to_string())


if __name__ == "__main__":
    main()
