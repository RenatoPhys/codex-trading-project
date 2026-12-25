"""Conferência independente dos sinais, custos e do calendário de execução."""
import argparse
from pathlib import Path
import json

import numpy as np
import pandas as pd

from barras.dados import DATABASE, load_bars
from .fontes import recorte, sha

NOMES = ("H42", "H43", "H40", "H41")


def matriz(f, dias, hora, quantidade, campo="close"):
    idx = dias.values[:, None] + np.arange(hora, hora+5*quantidade, 5).astype("timedelta64[m]")
    return f[campo].reindex(idx.ravel()).to_numpy(float).reshape(idx.shape)


def ajustar(x, y, minimo):
    x, y = np.asarray(x), np.asarray(y)
    mask = np.isfinite(x[:-1]).all(axis=1) & np.isfinite(y[:-1])
    a, b = x[:-1][mask], y[:-1][mask]
    assert len(a) >= minimo
    coef = np.linalg.pinv(a) @ b
    erro = np.sqrt(((b-a@coef)**2).sum() / (len(a)-len(coef)))
    return (y[-1] - x[-1]@coef)/erro


def conferir_42(w, f, d):
    r = np.diff(matriz(w,d,870,6), prepend=matriz(w,d,870,1,"open"), axis=1)
    q = matriz(f,d,870,6,"quantidade")
    n = matriz(f,d,870,6,"negocios")
    a = matriz(w,d,870,6,"high") - matriz(w,d,870,6,"low")
    f_ok = (f.compativel & f.fonte.eq("B3") & f.contrato.str.fullmatch("WIN[A-Z][0-9]{2}")
            & f.negocios.gt(0) & f.negocios.le(f.quantidade))
    validos = matriz(f.assign(ok=f_ok), d, 870, 6, "ok")
    ok = (validos == 1).all(axis=1)
    assert ok[-1]
    z = []
    for j in range(6):
        X = np.c_[np.ones(len(d)), np.log(q[:,j]), np.log1p(a[:,j]), np.log1p(abs(r[:,j]))]
        z.append(ajustar(X[ok], np.log(n[ok,j]), 40))
    s = np.dot(r[-1], np.clip(z,-3,3))/np.linalg.norm(r[-1])
    assert abs(s) >= 1
    return np.sign(s), np.sign(sum(r[-1])), s


def conferir_40(w, d):
    dados = []
    for row, ini in zip(matriz(w,d,540,24), matriz(w,d,600,1,"open").ravel()):
        if np.isnan(row).any() or row[-1] == ini:
            dados.append([np.nan]*5)
            continue
        delta = np.diff(row)
        g = np.maximum(delta[:9],0).mean()
        l = np.maximum(-delta[:9],0).mean()
        votos = 0
        for j in range(9,23):
            g = (g*8 + max(0,delta[j]))/9
            l = (l*8 + max(0,-delta[j]))/9
            if j >= 11:
                rsi = 100*g/(g+l) if g+l else 50
                if delta[j] > 0 and rsi >= 65:
                    votos += 1
                if delta[j] < 0 and rsi <= 40:
                    votos -= 1
        dif = np.diff([ini, *row[12:]])
        D = row[-1]-ini
        dados.append([1,np.log1p(abs(D)),np.log1p(np.linalg.norm(dif)),abs(D)/sum(abs(dif)),np.sign(D)*votos])
    m = np.array(dados)
    z = ajustar(m[:,:4],m[:,4],80)
    lado = np.sign(D)
    return lado if z >= 1 and m[-1,-1] > 0 else 0, lado, z


def conferir_41(w, d, decisao):
    c = matriz(w,d,595,64)
    for i in range(60):
        saltos = c[:,i+1]-c[:,i]
        h = sorted(abs(x) for x in saltos[:-1] if np.isfinite(x))
        assert len(h) >= 80 and np.isfinite(saltos[-1])
        k = .95*(len(h)-1)
        pct = h[int(k)]+(k-int(k))*(h[int(k)+1]-h[int(k)])
        if abs(saltos[-1]) > pct:
            assert decisao == d[-1]+pd.Timedelta(minutes=620+i*5)
            r = (c[-1,i+4]-c[-1,i])/saltos[-1]
            assert r <= .5 or r >= 1
            b = np.sign(saltos[-1])
            return b if r >= 1 else -b, b, r
    raise AssertionError("Sem choque")


def conferir_43(w, dias, arq, pasta):
    # Seleção por contagens em matrizes, sem usar os rankings como entrada.
    a = pd.read_parquet(arq, columns=["emissor","ticker","time","open","close","recebido"])
    assert (a.recebido < a.time.dt.normalize()).all()
    assert not a.duplicated(["time","ticker"]).any()
    a["k"] = (a.time.dt.hour*60+a.time.dt.minute-630)//5
    a["data"] = a.time.dt.normalize()
    a["var"] = (a.open != a.close).astype(int)
    chaves = ["data","emissor","ticker"]
    mov = a.pivot(index=chaves,columns="k",values="var").dropna().sum(axis=1).unstack([1,2])
    mov = mov.reindex(dias)
    op = a[a.k==0].set_index(chaves).open
    cl = a[a.k==5].set_index(chaves).close
    votos = np.sign(cl-op).unstack([1,2]).reindex_like(mov).where(mov.notna())
    fonte = pd.read_csv(pasta/"H43_universo.csv")
    A = np.full(len(dias), np.nan)
    meses = dias.strftime("%Y-%m")
    for mes in np.unique(meses):
        idx = np.where(meses==mes)[0]
        i = idx[0]
        if i < 60:
            continue
        t = mov.iloc[i-60:i]
        fila = sorted((-u,-v,e,k) for (e,k),u,v in zip(t.columns,t.sum(),t.count()) if v>=57)
        cesta, usados = [], set()
        for _,_,e,k in fila:
            if e not in usados and len(cesta)<40:
                usados.add(e)
                cesta.append((e,k))
        if len(cesta)<40:
            cesta = []
        escolhido = fonte[fonte.mes == mes]
        assert cesta == list(zip(escolhido.emissor,escolhido.ticker)), mes
        if cesta:
            acoes = votos.loc[dias[idx], cesta]
            A[idx] = acoes.mean(axis=1).where(acoes.count(axis=1)>=36)
    opens = matriz(w,dias,630,6,"open")
    closes = matriz(w,dias,630,6)
    x = closes[:,-1]/opens[:,0]-1
    x[np.isnan(closes+opens).any(axis=1)] = np.nan
    z = np.full(len(dias), np.nan)
    for i in np.flatnonzero(np.isfinite(A+x)):
        j = slice(max(0,i-120),i)
        ok = np.isfinite(A[j]+x[j])
        if ok.sum() >= 80:
            a, b = x[j][ok], A[j][ok]
            slope = ((a-a.mean())*(b-b.mean())).sum()/((a-a.mean())**2).sum()
            intercept = b.mean() - slope*a.mean()
            z[i] = (A[i] - intercept - slope*x[i])/np.sqrt(((b-intercept-slope*a)**2).sum()/(len(a)-2))
    s = pd.read_csv(pasta/"H43_sinais.csv")
    # A também pode existir em dias sem WIN. Esses dias não entram no ajuste.
    np.testing.assert_allclose(s.A, A, equal_nan=True, atol=1e-12)
    np.testing.assert_allclose(s.z, z, equal_nan=True, atol=1e-10)
    return pd.DataFrame(dict(z=z,x=x,A=A), index=dias)


def conferir(pasta, fita, acoes, saida, raiz):
    saida.mkdir(exist_ok=False, parents=True)
    dias = recorte()
    resumo = pd.read_csv(pasta/"resumo.csv")
    limites = pd.read_csv(pasta/"limites.csv")
    f = pd.read_csv(fita, parse_dates=["time"]).set_index("time",verify_integrity=True)
    amostras, totais, efeito, extremos = [], [], [], []
    for ativo in ["WIN", "WDO"]:
        w = load_bars(raiz/(ativo+"@N_t5.parquet"),dias[0].date(),dias[-1].date())
        ponto = 10 if ativo=="WDO" else .2
        custos = [11,21,26] if ativo=="WDO" else [2,6,8]
        for h in NOMES:
            if (h=="H41") != (ativo=="WDO"):
                continue
            if h=="H43":
                alt = conferir_43(w,dias,acoes,pasta)
                alt.to_csv(saida/"participacao.csv")
            for espera in [5,10]:
                d = pd.read_csv(pasta/f"{h}_{espera}.csv", parse_dates=["data","entrada","saida","decisao"])
                d = d.set_index("data", verify_integrity=True)
                assert d.index.equals(dias[dias.year>=2020])
                assert not d.indeterminada.any()
                if espera==5:
                    antes = d
                else:
                    pd.testing.assert_frame_equal(d[["P","B","decisao"]], antes[["P","B","decisao"]])
                    for l in ("P","B"):
                        perda = ((d.preco_entrada-antes.preco_entrada)*d[l]*ponto).sum()
                        ganho = ((d.preco_saida-antes.preco_saida)*d[l]*ponto).sum()
                        dif = (d["bruto_"+l]-antes["bruto_"+l]).sum()
                        assert np.isclose(dif, ganho-perda)
                        efeito.append(dict(estudo=h,livro=l,janela_retirada=perda,janela_adicionada=ganho,
                                           variacao=dif))
                op = d[d.B != 0]
                for j in range(7):
                    t = op.decisao + pd.Timedelta(minutes=espera+5*j)
                    assert t.isin(w.index).all()
                    if j in [0,6]:
                        k = "entrada" if j==0 else "saida"
                        assert (op[k] == t).all()
                        np.testing.assert_array_equal(w.loc[t, "open"].to_numpy(), op["preco_"+k])
                if h != "H40":
                    assert d.P.abs().equals(d.B.abs())
                for custo in custos:
                    for l in ("P", "B"):
                        bruto = (op.preco_saida-op.preco_entrada)*ponto*op[l]
                        liquido = (bruto - op[l].abs()*custo).reindex(d.index,fill_value=0)
                        np.testing.assert_allclose(liquido,d[f"{l}_{custo}"])
                    if h != "H40":
                        np.testing.assert_allclose(d[f"P_{custo}"]-d[f"B_{custo}"],
                                                   np.where(d.P==d.B,0,2*d.bruto_P))
                    tab = resumo[(resumo.estudo==h)&(resumo.atraso==espera)&(resumo.custo==custo)]
                    delta = 0
                    for ano, g in [*d.groupby(d.index.year), ("Total",d)]:
                        r = tab[tab.ano == str(ano)].iloc[0]
                        n, m = g.P.abs().sum(),g.B.abs().sum()
                        p, b = g[f"P_{custo}"].sum(),g[f"B_{custo}"].sum()
                        if ano=="Total":
                            ex = delta
                        else:
                            ex = p-b*n/m if m else 0
                            delta += ex
                        assert (n,m)==(r.op_P,r.op_B)
                        if r.disponiveis:
                            np.testing.assert_allclose([r.P,r.B,r.excesso],[p,b,ex])
                        else:
                            assert pd.isna(r.P) and n==m==0
                        totais.append(dict(estudo=h,atraso=espera,custo=custo,ano=ano,op_P=n,op_B=m,
                                           P=r.P,B=r.B,excesso=r.excesso,conferido=True))
                    if espera==5 and custo==custos[1]:
                        z = limites[limites.estudo==h]
                        for campo, valor in [("P",p),("excesso",delta)]:
                            np.testing.assert_allclose(z[z.metrica==campo].media, valor/len(d))
                for _,g in op.groupby([op.index.year,op.P.eq(op.B)]):
                    for dia in g.index.unique()[[0,-1]].unique():
                        row = op.loc[dia]
                        i = dias.get_loc(dia)
                        rec = dias[max(0,i-120):i+1]
                        if h=="H42":
                            p,b,valor = conferir_42(w,f,rec[-61:])
                        elif h=="H43":
                            valor = alt.at[dia,"z"]
                            p,b = np.sign(valor),np.sign(alt.at[dia,"x"])
                            assert abs(valor)>=1
                        elif h=="H40":
                            p,b,valor = conferir_40(w,rec)
                        else:
                            p,b,valor = conferir_41(w,rec,row.decisao)
                        assert (p,b) == (row.P,row.B), (dia,h,p,b)
                        amostras.append(dict(estudo=h, atraso=espera, data=dia, P=p,B=b,
                            indicador=valor, entrada=row.entrada, saida=row.saida,
                            abertura=w.at[row.entrada,"open"], fechamento_posicao=w.at[row.saida,"open"],
                            custo=custos[1], liquido_P=row[f"P_{custos[1]}"],liquido_B=row[f"B_{custos[1]}"]))
                for tipo, g in [("melhores",d.nlargest(10,f"P_{custos[1]}")),
                                ("piores",d.nsmallest(10,f"P_{custos[1]}"))]:
                    extremos.append(g[["P","B",f"P_{custos[1]}"]].rename(
                        columns={f"P_{custos[1]}":"liquido"}).assign(estudo=h, atraso=espera, tipo=tipo))
            print(h, "conferido",flush=True)
    for nome, linhas in [("amostra",amostras),("totais",totais),("efeito_horario",efeito)]:
        pd.DataFrame(linhas).to_csv(saida/(nome+".csv"),index=False)
    pd.concat(extremos).to_csv(saida/"extremos.csv")
    info = dict(rodada=str(pasta), amostra=len(amostras), totais=len(totais),
                assinaturas={str(arq):sha(arq) for arq in [pasta/"manifesto.json",fita,acoes,Path(__file__)]})
    (saida/"conferencia.json").write_text(json.dumps(info,indent=2),encoding="utf8")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("pasta", "fita", "acoes", "saida"):
        p.add_argument(arg,type=Path)
    p.add_argument("--raiz",default=DATABASE,type=Path)
    conferir(**vars(p.parse_args()))
