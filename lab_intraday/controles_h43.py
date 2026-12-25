"""Controle positivo da extração Empresas.NET versus o anexo anual da CVM."""
import argparse
from pathlib import Path
import zipfile
import pandas as pd
from .documentos_fca import extrair, xml, ler_membro, COLUNAS, url_oficial
from .defasagem import indice
from .cadastro import ler
from .fontes import sha


def executar(args):
    g,_ = indice(args.cvm)
    anual,_ = ler(args.cvm)
    arqs = pd.read_csv(args.fila,dtype=str)
    controles = arqs.merge(g,on="documento_geral",validate="1:1",how="left")
    assert controles.detalhado.all()
    registros, docs = [],[]
    for z in controles.itertuples():
        assert url_oficial(z.documento_geral,z.LINK_DOC)==z.url
        arq = args.fila.parent/(z.documento_geral+".zip")
        valores,esquema,n,h = extrair(arq,z)
        with zipfile.ZipFile(arq) as pacote:
            doc = xml(ler_membro(pacote, "FormularioCadastral.xml"))
        docs.append(dict(documento=z.documento_geral,cnpj=z.emissor,url=z.url,esquema=esquema,
            n=n,sha_zip=sha(arq),sha_fca=h,pendencia=doc.findtext("IndicadorPendenciaDocumento"),
            valido=doc.findtext("IndicadorArquivoValido")))
        registros.extend(valores)
    novo = pd.DataFrame(registros,columns=COLUNAS)
    antigo = anual[anual.ID_DOC.isin(controles.documento_geral)]
    cols = ["CNPJ_Companhia","ID_Documento","Data_Referencia","Versao","Codigo_Negociacao",
            "Valor_Mobiliario","Sigla_Classe_Acao_Preferencial","Mercado",
            "Sigla_Entidade_Administradora","Data_Inicio_Negociacao","Data_Fim_Negociacao",
            "Data_Inicio_Listagem","Data_Fim_Listagem"]
    def acoes(x):
        mask = x.Valor_Mobiliario.isin(["Ações Ordinárias","Ações Preferenciais","Units"])
        return x.loc[mask,cols].fillna("").apply(lambda s:s.str.strip())
    c = acoes(novo).merge(acoes(antigo),how="outer",on=cols,indicator=True,validate="1:1")
    assert c.ID_Documento.nunique()==len(controles)
    args.saida.mkdir(parents=True,exist_ok=False)
    pd.DataFrame(docs).to_csv(args.saida/"documentos.csv",index=False)
    c.to_csv(args.saida/"comparacao.csv",index=False)
    print(c._merge.value_counts(),pd.DataFrame(docs).groupby(["esquema","pendencia","valido"]).size())
    print(c[c._merge!="both"].to_string(index=False))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cvm",type=Path,default=Path("dados/cvm_fca_001"))
    p.add_argument("--fila",type=Path,default=Path("dados/h43_fca_001/controles.csv"))
    p.add_argument("--saida",type=Path,required=True)
    executar(p.parse_args())
