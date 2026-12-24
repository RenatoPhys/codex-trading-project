"use strict";
const $=id=>document.getElementById(id);
const data=JSON.parse($("base").textContent);
const names={
  pattern_rsi:"Pattern RSI",rompimento:"Rompimento",reversao:"Reversão por bandas",
  cruzamento:"Cruzamento",pullback:"Pullback",impulso:"Impulso",rsi_retorno:"Retorno do RSI",
  sequencia:"Sequência",falso_rompimento:"Falso rompimento",engolfo:"Engolfo",
  rejeicao:"Rejeição",compressao:"Compressão",faixa_abertura:"Faixa de abertura",
  canal_diario:"Canal diário",gap:"Gap de abertura",
  forca_abertura:"Força inicial",exaustao_abertura:"Exaustão inicial",continua_gap:"Segue o gap",
  corrige_gap:"Correção do gap",primeiro_rompimento:"1º rompimento",falha_faixa:"Retorno à faixa",
  lider_win:"Sinal do WIN",confirma_par:"Confirmação",reverte_par:"Reversão do par",
  diverge_par:"Divergência",segue_par:"Continuação",controle_compra:"Só compra",controle_venda:"Só venda",
  dia_estreito:"Dia estreito",varre_canal:"Varredura",gap_tendencia:"Gap a favor",falha_trend:"Falha de tendência",
  reteste:"Reteste",exaustao_dia:"Exaustão do dia",choque_duplo:"Choque duplo",choque_win:"Choque no WIN",
  dolar_lider:"Dólar líder",isolado_wdo:"Reversão isolada",hora_forte:"Força horária",hora_fraca:"Reversão horária",
  segue_fluxo:"Viés horário",contra_fluxo:"Contra o viés",fluxo_duplo:"Duas janelas",fluxo_mediana:"Mediana",
  fluxo_persistente:"Persistência",fluxo_recuo:"Recuo",fluxo_acordo:"Confirmação do viés"
};
const paths={
 home:"M3 3h7v7H3zm11 0h7v7h-7zM3 14h7v7H3zm11 0h7v7h-7z",
 sliders:"M6 3v7m0 4v7M3 10h6v4H3zm14-7v12m0 4v2m-3-6h6v4h-6z",
 wallet:"M4 7h16v13H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h13v3m4 4h-6a2.5 2.5 0 0 0 0 5h6z",
 book:"M4 18V5a2 2 0 0 1 2-2h14v18H6a2 2 0 0 1 0-4h14M8 7h8M8 11h5",
 folder:"M2 6a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2v10H2z",
 help:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 2.83q-1 .5-1 2.17m0 3h.01",
 data:"M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0",
 arrow:"M5 12h14m-6-6 6 6-6 6",down:"m6 9 6 6 6-6",next:"m9 6 6 6-6 6",
 out:"M7 17 18 6M7 6h11v11",search:"M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6",
 export:"M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",x:"m6 6 12 12M6 18 18 6",
 chart:"M3 4v16h18M6 14l4-5 4 3 6-8",file:"M5 3h9l5 5v13H5zM14 3v6h5M8 13h8m-8 4h6",
 check:"m4 12 5 5L20 6",plus:"M4 12h16M12 4v16",minus:"M4 12h16",
 calendar:"M4 5h16v16H4zm0 5h16M8 3v4m8-4v4"
};
const icon=(id,n=18)=>`<svg width="${n}" height="${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[id]}"/></svg>`;
const fmt=new Intl.NumberFormat("pt-BR"),int=x=>fmt.format(x),
money=x=>(x<0?"−":"")+"R$ "+int(Math.abs(x)),
dec=x=>Number.isFinite(x)?x.toFixed(2).replace(".",","):"—",
day=s=>s.split("-").reverse().join("/"),
esc=s=>String(s).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;"),
clean=s=>s.normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase(),
sum=a=>a.reduce((t,x)=>t+x,0),color=x=>x>0?"pos":x<0?"neg":"muted",
ratio=m=>m.dd?m.liquido/m.dd:null,
acc=a=>{let t=0;return a.map(v=>t+=v)},
drops=curve=>{let peak=0;return curve.map(v=>v-(peak=Math.max(v,peak)))};
const tones=["#01886f","#5867dc","#d98c26","#c45b92","#3888c0"];
const pages={inicio:["Visão geral","home"],estrategias:["Estratégias","sliders"],carteira:["Carteira","wallet"],
  ...(data.mix?{diversificacao:["WIN + WDO","chart"]}:{}),
  ...(data.h39?{h39:["Impulso H24","sliders"]}:{}),historico:["Histórico","book"],
  ...(data.ativos.length?{ativos:["Ativos","data"]}:{}),arquivos:["Arquivos","folder"]};
const mix={a:"H22/segue_fluxo",b:"H24/impulso",cost:"11",view:"saldo"};
const s={page:"inicio",run:0,limit:"5",cost:2,status:"todas",query:"",sort:"liquido",desc:true,
  focus:["pattern_rsi","rompimento","gap"],graph:"saldo",portfolio:"combinada",hist:0,wf:2,bag:[],search:""};
const run=()=>data.rodadas[s.run],rows=()=>run().cenarios.filter(c=>c.limite===s.limit),
get=name=>rows().find(r=>r.nome===name),stats=r=>r.custos[s.cost],
flow=r=>r.diario.map((x,i)=>x-(s.cost-run().base)*r.contagem[i]),
tier=i=>({H14:"Alvos longos",H15:"Alvos curtos",H16:"Alvos longos",H17:"Alvos curtos",H18:"Abertura",H19:"Intermercado",
  H20:"10 min",H21:"15 min",H22:"30 min",H23:"60 min",H24:"120 min",H25:"Viés · 15 min",H26:"Viés · 30 min"})[data.rodadas[i].id],
cap=x=>x==="livre"?"Sem teto":x+" "+run().ativo;
const btn=(label,act,cls="plain")=>`<button type="button" class="${cls}" data-do="${act}">${label}</button>`;
const link=(ref,label)=>`<a target="_blank" rel="noopener" href="${esc(ref)}">${label}${icon("out",15)}</a>`;
const opts=(label,id,choices,current)=>`<label class="select"><span>${label}</span><select id="${id}" aria-label="${label}">${choices.map(([k,v])=>`<option value="${k}" ${String(current)===String(k)?"selected":""}>${v}</option>`).join("")}</select>${icon("down",15)}</label>`;
const price=(id,v)=>opts("Custo por operação",id,(id==="wf"?[2,4,6,8]:[run().base,...run().plano.extras.map(x=>run().base+x)]).map(x=>[x,money(x)]),v);
const filters=()=>`<div class="filters">${opts("Grade","grade",data.rodadas.map((r,i)=>[i,tier(i)]).filter(([i])=>data.rodadas[i].ativo===run().ativo),s.run)}${opts("Limite por estratégia","limit",run().plano.limites.map(x=>[x??"livre",cap(x??"livre")]),s.limit)}${price("cost",s.cost)}</div>`;
const head=(sub,controls="")=>`<div class="heading"><div><h1>${pages[s.page][0]}</h1><div class="sub">${sub}</div></div>${controls}</div>`;
const tabs=(items,active,action)=>`<div class="tabs">${items.map(([v,label])=>btn(label,`${action}:${v}`,v===active?"on":"")).join("")}</div>`;
const badge=r=>`<span class="badge ${r.status==="passou"?"pass":r.status==="fora"?"fail":""}">${({"passou":"Passou","fora":"Fora","anos em caixa":"Parcial","sem seleção":"Em caixa"})[r.status]}</span>`;
const metrics=items=>`<div class="metrics">${items.map(([a,b])=>`<div><small>${a}</small><strong>${b}</strong></div>`).join("")}</div>`;
const search=(id,placeholder,value)=>`<label class="search">${icon("search",16)}<input aria-label="${placeholder}" id="${id}" type="search" value="${esc(value)}" placeholder="${placeholder}"></label>`;
const note=txt=>`<p class="note">${icon("help",16)}<span>${txt}</span></p>`;
const empty=txt=>`<div class="empty">${txt}</div>`;
function showModal(title,html){
  const dialog=$("modal");
  const tip=$("tip");tip.hidden=true;
  dialog.innerHTML=`<div class="dialogbar"><h2 id="dtitle">${esc(title)}</h2><button class="plain" aria-label="Fechar" data-do="close">${icon("x",21)}</button></div><div class="dialogcontent">${html}</div>`;
  dialog.append(tip);
  if(!dialog.open)dialog.showModal();
  dialog.scrollTop=0;
}
function graph(id,dates,lines){
  const root=$(id); if(!root)return;
  const w=root.clientWidth,h=root.clientHeight;if(!w||!h)return;
  const a=w<450?52:63,b=w-14,top=12,bottom=h-29;
  const max=Math.max(0,...lines.map(l=>Math.max(...l.v))),min=Math.min(0,...lines.map(l=>Math.min(...l.v)));
  let interval=(max-min||4)/4,mag=10**Math.floor(Math.log10(interval));
  const step=[1,1.5,2,2.5,3,4,5,6,8,10].find(k=>k*mag>=interval)*mag;
  const low=Math.floor(min/step)*step,high=Math.ceil(max/step)*step||(!min?step:0);
  const X=i=>a+(b-a)*i/(dates.length-1),Y=v=>top+(high-v)/(high-low)*(bottom-top);
  const label=n=>Math.abs(n)>=1000?int(n/1000)+" mil":int(n);
  let grid="",axis="";
  for(let y=low;y<=high+.0001;y+=step) {
    grid+=`<path d="M${a} ${Y(y)}H${b}" stroke="${y===0?"#cad5de":"#e4e9ef"}" ${y?"stroke-dasharray='3 4'":""}/><text text-anchor="end" x="${a-10}" y="${Y(y)+4}">${label(y)}</text>`;
  }
  const ticks=dates.map((d,i)=>i===0||d.slice(0,4)!==dates[i-1].slice(0,4)?i:-1).filter(i=>i>=0);
  ticks.forEach((i,k)=>{if(k%Math.ceil(ticks.length*55/(b-a))===0)axis+=`<text x="${X(i)}" y="${h-4}" text-anchor="${k?"middle":"start"}">${dates[i].slice(0,4)}</text>`});
  const fill=id+"-shade";
  const plots=lines.map((l,j)=>{
    const d=l.v.map((v,i)=>(i?"L":"M")+X(i).toFixed(1)+","+Y(v).toFixed(1)).join("");
    const col=l.col||tones[j];
    return (j===0?`<path fill="url(#${fill})" d="${d}L${b} ${Y(0)}H${a}Z"/>`:"")+`<path d="${d}" stroke="${col}" stroke-width="${j?1.65:1.95}" stroke-linejoin="round" fill="none"/><circle cx="${b}" cy="${Y(l.v.at(-1))}" r="4" fill="${col}" stroke="white" stroke-width="1.5"/>`;
  }).join("");
  root.innerHTML=`<svg width="${w}" height="${h}" aria-hidden="true"><defs><linearGradient id="${fill}" x1="0" y1="0" x2="0" y2="1"><stop stop-color="${lines[0].col||tones[0]}" stop-opacity=".14"/><stop offset="1" stop-color="${lines[0].col||tones[0]}" stop-opacity=".005"/></linearGradient></defs>${grid}${plots}${axis}<g class="cursor"></g></svg>`;
  const cursor=root.querySelector(".cursor"),tip=$("tip");
  function hide(){tip.hidden=true;cursor.innerHTML=""}
  root.onpointerleave=hide;root.onpointercancel=hide;
  root.onpointermove=ev=>{
    const i=Math.round(Math.min(1,Math.max(0,(ev.clientX-root.getBoundingClientRect().left-a)/(b-a)))*(dates.length-1));
    cursor.innerHTML=`<path d="M${X(i)} ${top}V${bottom}" stroke="#8295a6" stroke-dasharray="4 3"/>`+lines.map((l,j)=>`<circle cx="${X(i)}" cy="${Y(l.v[i])}" r="4" fill="${l.col||tones[j]}" stroke="white"/>`).join("");
    tip.innerHTML=`<b>${day(dates[i])}</b>`+lines.map((l,j)=>`<div><span>${dot(l.col||tones[j])}${l.name}</span><b>${money(l.v[i])}</b></div>`).join("");
    tip.hidden=false;tip.style.left=Math.max(6,ev.clientX+tip.offsetWidth+24>innerWidth?ev.clientX-tip.offsetWidth-12:ev.clientX+12)+"px";
    tip.style.top=Math.max(6,Math.min(innerHeight-tip.offsetHeight-6,ev.clientY-44))+"px";
  };
}
const dot=col=>`<i class="dot" style="background:${col}"></i>`;
function updateFocus(){
  if(run().plano.minutos>5){
    s.focus=rows().slice().sort((a,b)=>Number(!!b.custos[11].operados)-Number(!!a.custos[11].operados)||
      b.custos[11].liquido-a.custos[11].liquido).slice(0,3).map(r=>r.nome);return;
  }
  const presets={H16:["rompimento","impulso"],H18:["forca_abertura","corrige_gap","primeiro_rompimento"],H19:["confirma_par","lider_win","diverge_par"]};
  s.focus=presets[run().id]||["pattern_rsi","rompimento","gap"];
}
function changeRun(i){
  const old=run();s.run=i;
  if(old.ativo!==run().ativo){s.cost=run().base;s.limit="5"}
  const caps=run().plano.limites.map(x=>String(x??"livre"));
  if(!caps.includes(s.limit))s.limit=caps[0];
  if(old.ativo!==run().ativo)s.bag=[];
  s.bag=s.bag.filter(k=>get(k));
  s.query="";s.status="todas";s.graph="saldo";updateFocus();
}
function switchAsset(k){
  const i=data.rodadas.findIndex(r=>r.id===(k==="WDO"?"H19":"H14"));
  if(i>=0&&run().ativo!==k)changeRun(i);
}
function spark(a){
  const min=Math.min(0,...a),max=Math.max(0,...a),inc=a.at(-1)>0;
  const d=a.map((v,i)=>`${(i*92/a.length).toFixed(1)},${(25-(v-min)*22/(max-min||1)).toFixed(1)}`).join(" ");
  return `<svg class="spark" viewBox="0 0 94 28" aria-hidden="true"><polyline points="${d}" fill="none" stroke="${inc?tones[0]:"#d45c5f"}" stroke-width="1.35" stroke-linejoin="round"/></svg>`;
}
const totalInfo=()=>`${run().id} · ${rows().length} estratégias · ${int(run().configuracoes)} configurações na grade`;
function auditLink(){
  return data.estudos.some(study=>study.id==="H28")
    ?btn(icon("book",15)+"Auditoria de execução e seleção · H28","read:H28","textbtn"):"";
}
function triage(){
  const counts=["passou","fora","anos em caixa","sem seleção"].map(k=>rows().filter(r=>r.status===k).length);
  const n=rows().length;let offset=0;
  const ring=counts.map((v,i)=>{
    const share=100*v/n,el=v?`<circle cx="54" cy="54" r="44" fill="none" stroke="${["#07947b","#6980c9","#dd9d4b","#e0e6ef"][i]}" stroke-width="11" pathLength="100" stroke-dasharray="${share-(share===100?0:1.2)} 100" stroke-dashoffset="${-offset}" transform="rotate(-90 54 54)"/>`:"";
    offset+=share;return el;
  }).join("");
  return `<section class="panel triage"><div class="line"><h2>Triagem exploratória</h2><span class="code">${run().id}</span></div>
  <div class="breakdown"><div class="ring"><svg viewBox="0 0 108 108" aria-hidden="true">${ring}</svg><div><strong>${counts[0]}</strong><small>de ${n}</small></div></div>
  <div class="keys">${["Passaram","Fora do critério","Anos em caixa","Sem seleção"].map((v,i)=>`<div>${dot(["#07947b","#6980c9","#dd9d4b","#e0e6ef"][i])}${v}<b>${counts[i]}</b></div>`).join("")}</div></div>
  <p>Lucro em todos os anos a ${money(run().base)} e no período completo a ${money(run().estresse)} por operação. O filtro de custo não altera o critério. ${auditLink()}</p>
  ${btn((counts[0]?"Ver selecionadas":"Ver todas as estratégias")+icon("arrow",16),"selected","triagelink")}</section>`;
}
function compare(){
  if(!rows().some(r=>stats(r).operados)){
    const best=Math.max(...rows().map(r=>r.melhorTreino));
    const selected=rows().some(r=>stats(r).ativos);
    return `<section class="panel comparison"><div class="line"><h2>Resultado do treino</h2><span class="code">${run().id}</span></div>
      <div class="noresult">${icon("chart",32)}<h2>${selected?"Sem operações de teste":"Nenhuma estratégia elegível"}</h2>
      <p>${selected?"Houve seleção de parâmetros.":"Todos os anos em caixa para este limite."} Não há operações de teste para construir a curva.</p>
      <strong>Maior líquido no treino · ${money(best)}</strong>
      <small>Entre todas as configurações e cortes de treino deste limite.</small></div></section>`;
  }
  return `<section class="panel comparison"><div class="line"><h2>${s.graph==="saldo"?"Lucro acumulado":"Drawdown diário"}</h2>
    ${tabs([["saldo","Resultado"],["dd","Drawdown"]],s.graph,"graph")}</div>
    <div class="legend">${s.focus.map((key,i)=>{
      const r=get(key),m=stats(r);
      return btn(`<span>${dot(tones[i])}${names[key]}</span><strong>${m.operados?money(s.graph==="saldo"?m.liquido:Math.min(...drops(acc(flow(r))))):m.ativos?"Sem operações":"Em caixa"}</strong>`,"detail:"+key,"legenditem");
    }).join("")}</div>
    <div class="plot" id="overviewplot"></div>
    <div class="caption"><span>Fechamentos diários · ${int(data.datas.length)} pregões</span>${btn(icon("sliders",14)+"Comparar","compare")}</div></section>`;
}
function list(){
  const key=r=>s.sort==="nome"?names[r.nome]:s.sort==="status"?r.status:s.sort==="ratio"?ratio(stats(r)):stats(r)[s.sort];
  return rows().filter(r=>(s.status==="todas"||s.status===r.status)&&clean(names[r.nome]+" "+r.nome).includes(clean(s.query.trim()))).sort((a,b)=>{
    if(!["nome","status"].includes(s.sort)&&!!stats(a).operados!==!!stats(b).operados)return stats(a).operados?-1:1;
    const x=key(a),y=key(b);
    return (s.desc?-1:1)*(typeof x==="string"?x.localeCompare(y,"pt-BR"):x-y);
  });
}
function renderTable(){
  const all=list();
  const th=(label,k)=>`<th>${btn(`${label} <span>${s.sort===k?s.desc?"↓":"↑":"↕"}</span>`,"sort:"+k)}</th>`;
  $("grid").innerHTML=!all.length?empty("Nenhuma estratégia corresponde aos filtros. "+btn("Limpar filtros","reset","textbtn")):`<table><thead><tr>
   ${th("Estratégia","nome")}<th class="mini">Curva</th>${th("Líquido","liquido")}${th("DD máximo","dd")}${th("Lucro/DD","ratio")}${th("Operações","operacoes")}${th("Pico","pico")}${th("Anos +","positivos")}${th("Triagem","status")}<th></th>
  </tr></thead><tbody>${all.map(r=>{
    const m=stats(r),k=r.nome,on=m.operados>0;
    return `<tr data-do="detail:${k}"><td>${btn(names[k],"detail:"+k,"name")}</td>
    <td class="mini">${on?spark(acc(flow(r))):"—"}</td><td class="em ${color(m.liquido)}">${on?money(m.liquido):"—"}</td>
    <td>${on?money(m.dd):"—"}</td><td class="em">${dec(ratio(m))}</td><td>${int(m.operacoes)}</td><td>${m.pico}</td>
    <td><span class="years" title="${m.positivos} de ${m.anual.length} anos positivos · ${yearsInfo(m)}">${m.anual.map(y=>`<i class="${!y.parametros?"":y.liquido>0?"good":y.liquido<0?"bad":""}" title="${y.ano} · ${y.operacoes?money(y.liquido):y.parametros?"Com seleção, sem operações":"Sem seleção"}"></i>`).join("")}<b>${m.positivos}/${m.anual.length}</b></span></td><td>${badge(r)}</td><td>${icon("next",15)}</td></tr>`;
  }).join("")}</tbody></table>`;
}
function tablePanel(){
  return `<section class="panel results"><div class="line tblhead"><h2>Resultados por estratégia</h2><div class="controls">${search("query","Buscar estratégia",s.query)}
  <select id="status" aria-label="Triagem">${[["todas","Toda a triagem"],["passou","Passaram"],["fora","Fora do critério"],["anos em caixa","Anos em caixa"],["sem seleção","Sem seleção"]].map(([k,v])=>`<option value="${k}" ${s.status===k?"selected":""}>${v}</option>`).join("")}</select>
  ${btn(icon("export",16)+"CSV","export","outline")}</div></div><div class="scroll" id="grid"></div><div class="tfooter">DD máximo nas barras de 5 minutos · Pico em contratos brutos · Clique em uma linha para ver a regra e os anos.</div></section>`;
}
function strategyView(){
  const selected=rows().filter(r=>stats(r).ativos),active=rows().filter(r=>stats(r).operados);
  return head(s.page==="inicio"?totalInfo():`${run().id} · ${int(run().configuracoes)} configurações · ${int(data.datas.length)} pregões de teste`,filters())+
  (data.h39&&run().id==="H24"?`<div class="focuslink">${btn("Comparar o impulso com os filtros de concentração · H39 "+icon("arrow",16),"study:H39","textbtn")}</div>`:"")+
  (s.page==="inicio"?`<div class="duo">${compare()}${triage()}</div>`:
  metrics([["Com seleção",selected.length+" de "+rows().length],["Com operações",active.length+" de "+rows().length],["Líquido positivo",active.filter(r=>stats(r).liquido>0).length],["Sem seleção",rows().length-selected.length]]))+tablePanel();
}
const yearsInfo=m=>`Anos com parâmetros selecionados · ${m.ativos} de ${m.anual.length} · Anos com operações · ${m.operados} de ${m.anual.length}`;
function params(p){
  if(!p)return "Em caixa";
  const keys={window:"N",z:"z",lower:"Venda",upper:"Compra",stop:"Stop",target:"Alvo",min_gap:"Gap mín."};
  return Object.keys(keys).filter(k=>k in p).map(k=>`${keys[k]} ${String(p[k]).replace(".",",")}`).join(" · ");
}
function detail(k){
  const r=get(k),m=stats(r),inBag=s.bag.includes(k);
  showModal(names[k],`<div class="line">${badge(r)}<span class="sub">${run().id} · ${run().ativo} · ${tier(s.run)} · ${cap(s.limit)} · ${money(s.cost)} por operação</span></div>
    <p>${esc(data.regras[k]||"").replace("upper","corte de compra").replace("lower","corte de venda")}</p>
    ${k==="confirma_par"?note('Consulte a concentração por ano e o teste de atraso da entrada às 13h05. '+btn("Ler estudo H19","read:H19","textbtn")):""}
    ${m.operados?metrics([["Líquido",money(m.liquido)],["DD de 5 min",money(m.dd)],["Lucro/DD",dec(ratio(m))],["Pico bruto",m.pico+" "+run().ativo]])+`<div id="detailplot" class="plot"></div>`:note(m.ativos?"Houve seleção de parâmetros, mas nenhuma operação nos anos de teste.":"Nenhuma configuração elegível nos treinos. A estratégia ficou em caixa em todos os anos.")}
    <h3>Escolha anual e resultados</h3><p>${yearsInfo(m)}</p><div class="scroll"><table><thead><tr><th>Ano</th><th>Líquido</th><th>DD de 5 min</th><th>Operações</th><th>Parâmetros escolhidos</th></tr></thead><tbody>
    ${m.anual.map(y=>`<tr><td>${y.ano}</td><td class="${color(y.liquido)}">${money(y.liquido)}</td><td>${money(y.dd)}</td><td>${int(y.operacoes)}</td><td class="params">${params(y.parametros)}</td></tr>`).join("")}</tbody></table></div>
    <h3>Sensibilidade aos custos</h3>${metrics(Object.entries(r.custos).map(([c,t])=>[money(+c)+" por operação",money(t.liquido)]))}
    <p>${int(r.elegiveis)} de ${int(r.testes)} treinos elegíveis. Maior líquido em treino de qualquer janela anual, ${money(r.melhorTreino)}. ${int(m.operacoes)} operações · ${int(m.descartados)} sinais descartados pelo teto. Stops e alvos em pontos. N indica a janela do sinal.</p>
    <div class="line">${link(run().pasta+"/treino.csv","Treinos da grade")}${btn(icon(inBag?"minus":"plus",16)+(inBag?"Retirar do simulador":"Adicionar ao simulador"),"bag:"+k,"primary")}</div>`);
  if(m.operados)graph("detailplot",data.datas,[{name:names[k],v:acc(flow(r))}]);
}
function comparePicker(){
  showModal("Comparar estratégias",`<p>Escolha de uma a três estratégias para o gráfico da visão geral.</p><div class="checklist">${rows().map(r=>`<label><input name="pick" value="${r.nome}" type="checkbox" ${s.focus.includes(r.nome)?"checked":""}>${names[r.nome]}</label>`).join("")}</div><div class="line"><span id="picked"></span>${btn("Aplicar ao gráfico","apply","primary")}</div>`);
  picks();
}
function picks(){
  const group=[...document.querySelectorAll('input[name=pick]')],count=group.filter(el=>el.checked).length;
  group.forEach(el=>el.disabled=!el.checked&&count>=3);
  $("picked").textContent=count+" de 3";
  $("modal").querySelector('[data-do="apply"]').disabled=!count;
  return group.filter(el=>el.checked).map(el=>el.value);
}
function portfolio(){
  const historical=s.portfolio==="combinada";
  const intro=head(historical?"Pattern RSI · Quatro horários de entrada":"Soma exploratória dos resultados diários",tabs([["combinada","Combinada histórica"],["sim","Simular composição"]],s.portfolio,"portfolio"));
  if(!historical)return intro+simulate();
  const h=data.limites,item=h.series[s.hist],wf=data.wf.filter(x=>x.custo===s.wf),total=wf.find(x=>x.ano==="Total");
  return intro+`<section class="panel pad"><div class="line"><div><h2>Combinada por horário <span class="code">H13</span></h2><p>2019–2026 · Seleção retrospectiva · Entrada no fechamento · Custo de R$ 2</p></div>${opts("Limite bruto","hist",h.series.map((r,i)=>[i,i?r.nome:"Sem teto"]),s.hist)}</div>
    ${metrics([["Lucro líquido",money(item.liquido)],["DD de 5 min",money(item.dd)],["Pico bruto",item.pico+" WIN"],["Operações",int(item.operacoes)]])}
    <div id="histplot" class="plot"></div><div class="line"><span class="sub">Curva acumulada diária · ${int(item.descartados)} sinais descartados</span>${link("resultados/win_limites/output/pdf/win_limites.pdf","Relatório de limites")}</div>
    ${note("Um conjunto fixo de quatro regras foi escolhido com todo o período. Estes resultados incluem os dados usados na seleção.")}</section>
    <section class="panel pad"><div class="line"><div><h2>Seleção anual da combinada <span class="code">H11</span></h2><p>2022–2026 · Abertura seguinte · Sem teto · Stop no toque e ajuste por gap</p></div>${price("wf",s.wf)}</div>
    <div class="scroll"><table><thead><tr><th>Período</th><th>Líquido</th><th>DD de 5 min</th><th>Lucro/DD</th><th>Operações</th></tr></thead>
    <tbody>${[...wf.filter(x=>x!==total),total].map(x=>`<tr class="${x===total?"sumrow":""}"><td>${x.ano}</td><td class="${color(x.liquido)}">${money(x.liquido)}</td><td>${money(x.dd)}</td><td>${dec(ratio(x))}</td><td>${int(x.operacoes)}</td></tr>`).join("")}</tbody></table></div>${note("A seleção é refeita por horário a cada janeiro. O limite de H13 não se aplica a este estudo.")}</section>`;
}
function bagSeries(){
  const parts=s.bag.map(k=>flow(get(k)));
  return data.datas.map((_,i)=>sum(parts.map(x=>x[i])));
}
function simulate(){
  const v=bagSeries(),curve=acc(v),net=sum(v),dd=-Math.min(...drops(curve)),members=s.bag.map(get);
  return `<section class="panel pad"><div class="line"><h2>Estratégias na composição</h2>${filters()}</div><div class="checklist">${rows().map(r=>`<label><input type="checkbox" name="bag" value="${r.nome}" ${s.bag.includes(r.nome)?"checked":""}>${names[r.nome]}${stats(r).operados?"":stats(r).ativos?" · sem operações":" · caixa"}</label>`).join("")}</div>
  <div class="line">${btn("Selecionar as que passaram","survivors","outline")}${btn("Limpar composição","clearbag","textbtn")}</div></section>
  <section class="panel pad"><h2>Composição exploratória</h2>${note("Cada estratégia conserva seu próprio limite. A soma ignora teto global, margem e compensação de posições. O drawdown usa apenas fechamentos diários.")}
  ${!members.length?empty("Selecione uma ou mais estratégias acima."):metrics([["Líquido combinado",money(net)],["DD diário",money(dd)],["Pior dia",money(Math.min(...v))],["Operações",int(sum(members.map(r=>stats(r).operacoes)))]])+`<div id="bagplot" class="plot"></div><div class="scroll"><table><thead><tr><th>Composição</th><th>Líquido</th><th>Operações</th><th>Pico individual</th></tr></thead><tbody>${members.map(r=>`<tr><td>${names[r.nome]}</td><td class="${color(stats(r).liquido)}">${money(stats(r).liquido)}</td><td>${int(stats(r).operacoes)}</td><td>${stats(r).pico} ${run().ativo}</td></tr>`).join("")}</tbody></table></div>`}</section>`;
}
const mixSeries=new Map(data.rodadas.flatMap((r,i)=>r.plano.minutos>5?
  r.cenarios.filter(c=>c.custos[11].liquido>0).map(c=>[r.id+"/"+c.nome,{r,c,i}]):[]));
function mixData(){
  const m=data.mix[mix.cost],keys=[mix.a,mix.b].filter(Boolean).sort();
  const stat=m.testes[keys.join("+")];
  const basket=keys.map(k=>mixSeries.get(k).c);
  const wdo=data.datas.map((_,i)=>sum(basket.map(c=>c.diario[i]-(+mix.cost-11)*c.contagem[i])));
  return {m,stat,wdo,combined:m.win.map((v,i)=>v+wdo[i])};
}
function diversification(){
  const {m,stat,wdo,combined}=mixData();
  const choices=[...mixSeries].map(([key,{r,c}])=>[key,names[c.nome]+" · "+r.plano.minutos+" min"]);
  const delta=stat.dd-m.dd;
  const dailyDD=v=>-Math.min(...drops(acc(v)));
  const annual=[...new Set(data.datas.map(d=>d.slice(0,4)))].map(year=>{
    const total=values=>sum(values.filter((_,i)=>data.datas[i].startsWith(year)));
    return [year,total(m.win),total(wdo),total(combined)];
  });
  const columns=[["WIN + WDO",combined,tones[0]],["WIN sozinho",m.win,tones[1]]];
  return head("H27 · Combinada anual do WIN e até duas regras de WDO",
    tabs([["11","Base · R$ 2 / 11"],["21","Estresse · R$ 6 / 21"]],mix.cost,"mixcost"))+
    `<div class="duo mix"><section class="panel comparison">
    <div class="line"><h2>${mix.view==="saldo"?"Lucro acumulado":"Drawdown diário"}</h2>
      ${tabs([["saldo","Resultado"],["dd","Drawdown"]],mix.view,"mixview")}</div>
    <div class="legend">${columns.map(([name,v,col])=>`<div class="legenditem"><span>${dot(col)}${name}</span><strong>${money(mix.view==="saldo"?sum(v):Math.min(...drops(acc(v))))}</strong></div>`).join("")}</div>
    <div class="plot" id="mixplot"></div><div class="caption"><span>${int(wdo.length)} pregões · Fechamentos diários</span>${btn("Ler estudo H27","read:H27","textbtn")}</div></section>
    <section class="panel triage"><div class="line"><h2>Composição</h2><span class="code">Simulação</span></div>
    ${opts("Primeira regra do WDO","mixa",choices,mix.a)}
    ${opts("Segunda regra do WDO","mixb",[["","Sem segunda regra"],...choices.filter(([k])=>k!==mix.a)],mix.b)}
    <p>H11 sem teto comum com o WDO. Cada regra opera até 1 WDO. Pico observado de ${stat.pico} WDO. A lista usa o lucro retrospectivo no custo base. Custos na ordem WIN / WDO. ${auditLink()}</p>
    <div class="pairactions">${btn("Viés 30 + Impulso 120","pair:fluxo","outline")}${btn("Choque 60 + Impulso 120","pair:choque","outline")}</div>
    ${btn(icon("book",15)+"Regras e parâmetros","mixrules","textbtn")}</section></div>
    ${metrics([["Líquido do WDO",money(sum(wdo))],["DD do WIN · 5 min",money(m.dd)],["DD conjunto · 5 min",money(stat.dd)],["Variação do DD",(delta>0?"+":"")+money(delta)]])}
    <section class="panel pad"><div class="line"><h2>Contribuição do WDO</h2><span class="badge ${delta<0?"pass":"fail"}">${delta<0?"Reduziu o DD de 5 min":delta>0?"Aumentou o DD de 5 min":"DD de 5 min inalterado"}</span></div>
    <p>Nos fechamentos diários, o drawdown máximo do WIN foi de <strong>${money(dailyDD(m.win))}</strong>. Com o WDO, foi de <strong>${money(dailyDD(combined))}</strong>.</p>
    <div class="scroll"><table><thead><tr><th>Período</th><th>WIN</th><th>WDO</th><th>Carteira</th></tr></thead>
    <tbody>${[...annual,["Total",sum(m.win),sum(wdo),sum(combined)]].map(([year,...values])=>`<tr class="${year==="Total"?"sumrow":""}"><td>${year}</td>${values.map(v=>`<td class="${color(v)}">${money(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
    ${metrics([["Correlação diária",dec(stat.corr)],["WDO quando WIN perde",money(stat.aporte)],["DD do WDO · 5 min",money(stat.ddWdo)],["WDO sem os 10 melhores dias",money(stat.semDez)]])}
    ${note("Seleção retrospectiva entre "+mixSeries.size+" regras com saldo positivo no custo-base e "+(mixSeries.size*(mixSeries.size-1)/2)+" pares. Posições simultâneas independentes, sem compensação nem margem. O DD de 5 minutos usa o resultado conjunto a cada barra. O gráfico considera o fechamento de cada pregão.")}</section>
    <section class="panel results"><div class="line tblhead"><h2>Uma estratégia de cada vez</h2><span class="sub">Selecione para comparar com o WIN</span></div>
    <div class="scroll"><table><thead><tr><th>Estratégia</th><th>WDO</th><th>Correlação</th><th>WDO quando WIN perde</th><th>DD conjunto</th><th>Variação do DD</th></tr></thead><tbody>
    ${choices.slice().sort(([a],[b])=>m.testes[a].dd-m.testes[b].dd).map(([k,name])=>{
      const t=m.testes[k],d=t.dd-m.dd;
      return `<tr data-do="single:${k}"><td>${btn(name,"single:"+k,"name")}</td><td>${money(mixSeries.get(k).c.custos[mix.cost].liquido)}</td><td>${dec(t.corr)}</td><td>${money(t.aporte)}</td><td>${money(t.dd)}</td><td class="${color(-d)}">${d>0?"+":""}${money(d)}</td></tr>`;
    }).join("")}</tbody></table></div></section>`;
}
const catalog={query:"",source:"",frame:"",page:0};
const frames=["tick","1s","M1","M2","M5","M10","M15","M30","H1","D1"];
function inventory(){
  const choices=options=>[["","Todos"],...options.map(v=>[v,v])];
  const sources=[...new Set(data.ativos.map(r=>r.fonte))];
  const periods=frames.filter(t=>data.ativos.some(r=>r.tempo===t));
  return head("Dados disponíveis por fonte, série e tempo gráfico",link("ATIVOS.md","Guia do acervo"))+
    `<section class="panel pad"><div class="line catalog">
     ${search("symbol","Buscar ativo ou série",catalog.query)}
     ${opts("Fonte","source",choices(sources),catalog.source)}
     ${opts("Tempo gráfico","frameFilter",choices(periods),catalog.frame)}</div>
     <p>A fábrica opera WIN e WDO em M5. BIT também tem suporte no motor individual. As demais séries precisam de validação e configuração de execução.</p></section>
    <div id="coverage"></div>`;
}
function showInventory(){
  const list=data.ativos.filter(r=>(!catalog.source||r.fonte===catalog.source)&&
    (!catalog.frame||r.tempo===catalog.frame)&&clean(r.ativo+" "+r.serie).includes(clean(catalog.query.trim())));
  const total=new Set(list.map(x=>x.ativo)).size;
  const priority=r=>r.fonte==="Parquet futuros"&&r.serie.endsWith("@N")&&r.tempo==="M5"?0:1;
  list.sort((a,b)=>priority(a)-priority(b)||a.ativo.localeCompare(b.ativo)||
    a.serie.localeCompare(b.serie)||frames.indexOf(a.tempo)-frames.indexOf(b.tempo));
  const start=catalog.page*50, end=Math.min(start+50,list.length);
  $("coverage").innerHTML=list.length?`<section class="panel results catalogtable">
    <div class="line tblhead"><h2>${int(total)} ${total===1?"ativo":"ativos"} · ${int(list.length)} registros</h2>
    <div class="controls">${start?btn("Anterior","catalog:prev","outline"):""}<span class="sub">${start+1}–${end}</span>
    ${end<list.length?btn("Próxima","catalog:next","outline"):""}</div></div>
    <div class="scroll"><table><thead><tr><th>Ativo</th><th>Fonte</th><th>Série</th><th>Tempo</th><th>Início</th><th>Fim</th><th>Cobertura</th></tr></thead>
    <tbody>${list.slice(start,end).map(r=>`<tr><td class="em">${esc(r.ativo)}</td><td>${esc(r.fonte)}</td>
    <td title="${esc(r.serie)}">${esc(r.serie)}${r.duplicatas?' <span class="badge fail" title="Horário repetido na amostra">Duplicata</span>':""}</td>
    <td>${esc(r.tempo)}</td><td>${day(r.inicio)}</td><td>${day(r.fim)}</td>
    <td>${r.linhas?int(r.linhas)+" linhas":int(r.particoes)+" partições"}</td></tr>`).join("")}</tbody></table></div>
    <div class="tfooter">Candles Parquet verificados por amostragem. Os extremos não garantem continuidade. Fontes sobrepostas e cópias não devem ser somadas.</div></section>`:empty("Nenhuma série para esses filtros.");
}
// A comparação da H39 conserva os preços de execução e os parâmetros da H24.
const impulse={cost:data.h39?.estresse,view:"saldo",metric:"liquido"};
const impulseNames=["H24 original","K > 0,30 · 60 min","K > 0,30 · 120 min"];
const impulseColors=["#426080","#00836b","#b86912"];
function impulseView(){
  const {resumo}=data.h39.custos[impulse.cost], total=resumo.Total;
  const diff=v=>(v>0?"+":"")+int(v);
  const graphDD=impulse.view==="dd", field=impulse.metric;
  const title=graphDD?"Drawdown diário":"Lucro acumulado";
  const compare=([ref,...alt])=>`<td>${int(ref[field])}</td>${alt.map(r=>{
    const d=r[field]-ref[field];
    return `<td>${int(r[field])}</td><td class="${field==="operacoes"?"muted":color(field==="dd"?-d:d)}">${diff(d)}</td>`;
  }).join("")}`;
  const costs=Object.keys(data.h39.custos).map(c=>[c,money(+c)+(c===data.h39.estresse?" · estresse":"")]);
  const years=Object.entries(resumo).map(([year,items])=>
    `<tr class="${year==="Total"?"sumrow":""}"><td>${year}</td>${compare(items)}</tr>`).join("");
  return head("H39 · Impulso da H24 com filtro de concentração no WDO",
    opts("Custo por operação","impulseCost",costs,impulse.cost))+
    `<section class="panel comparison impulse">
      <div class="line"><h2>${title}</h2>${tabs([["saldo","Resultado"],["dd","Drawdown"]],impulse.view,"impulseView")}</div>
      <div class="legend">${total.map((r,i)=>`<div class="legenditem">
        <span>${dot(impulseColors[i])}${impulseNames[i]}</span><strong>${money(r.liquido)}</strong>
        <small>${int(r.operacoes)} operações · DD M5 ${money(r.dd)}</small>
        <small class="${color(r.delta)}">${i?diff(r.delta)+" reais frente à original":"Referência sem filtro"}</small>
      </div>`).join("")}</div>
      <div id="impulsePlot" class="plot"></div>
      <div class="caption"><span>${int(data.datas.length)} pregões · ${graphDD?"Queda desde o pico nos fechamentos diários":"Líquido acumulado no fim de cada pregão"}</span>
      ${btn(icon("book",15)+"Estudo H39","read:H39","textbtn")}</div>
    </section>
    <section class="panel pad impulse">
      <div class="line"><h2>Comparação anual</h2>
        ${opts("Métrica","impulseMetric",[["liquido","Líquido"],["bruto","Bruto"],["dd","Drawdown M5"],["operacoes","Operações"]],field)}</div>
      <div class="scroll"><table>
        <thead><tr><th>Ano</th><th>Original</th><th>60 min</th><th>Δ 60 min</th><th>120 min</th><th>Δ 120 min</th></tr></thead>
        <tbody>${years}</tbody>
      </table></div>
      <div class="sub">Δ indica a diferença frente à H24 original. ${field==="dd"?"O drawdown anual recomeça em janeiro. O total considera a curva contínua.":field==="operacoes"?"A comparação considera uma vaga por vez.":"Valores em reais."}</div>
      ${note("Cada filtro exige K acima de 30% na sua janela até o fechamento do sinal. O lado do impulso permanece igual. A avaliação é retrospectiva e inclui a lacuna de 13/03/2026. Consulte a H39 para ver o efeito dessa data e os limites estatísticos.")}
      <div class="controls">${btn("Regra original · H24","read:H24","textbtn")}${data.estudos.some(e=>e.id==="H38")?btn("Filtro K ≤ 0,30 · H38","read:H38","textbtn"):""}
      ${link(data.h39.pasta+"/resumo.csv","Resumo CSV")}${link(data.h39.pasta+"/operacoes.csv","Operações CSV")}</div>
    </section>`;
}
function studies(){
  const matches=data.estudos.filter(o=>clean([o.id,o.pergunta,o.resultado].join(" ")).includes(clean(s.search.trim()))).reverse();
  $("studies").innerHTML=matches.map(o=>{
    const internal=["H13","H11","H27"].includes(o.id)||data.rodadas.some(r=>r.id===o.id)||(o.id==="H39"&&data.h39);
    const open=internal?btn("Ver no painel "+icon("arrow",15),"study:"+o.id,"textbtn"):o.painel?link(o.painel,"Comparar no painel"):"";
    return `<article><span class="code">${o.id}</span><div><h3>${esc(o.pergunta)}</h3><p>${esc(o.resultado)}</p><div class="controls">${btn(icon("book",15)+"Ler estudo","read:"+o.id,"textbtn")}${open}</div></div></article>`;
  }).join("")||empty("Nenhum estudo encontrado.");
}
function files(){
  const group=(title,items)=>`<section class="panel pad files"><h2>${title}</h2>${items.map(([name,url])=>link(url,icon("file",17)+`<span>${name}</span><small>${url.split(".").at(-1).toUpperCase()}</small>`)).join("")}</section>`;
  const recent=data.estudos.filter(o=>o.painel).reverse().map(o=>[o.id+" · "+o.pergunta,o.painel]);
  if(data.h39)for(const [nome,arq] of [["Anos e custos","resumo"],["Curvas diárias","diario"],["Operações","operacoes"],["Diagnóstico","diagnostico"]]){
    recent.push(["H39 · "+nome,data.h39.pasta+"/"+arq+".csv"]);
  }
  return head("Dados, relatórios e documentação deste projeto")+`<div class="resources">
  ${recent.length?group("Concentração no WDO",recent):""}
  ${data.rodadas.map((r,i)=>group(r.id+" · "+r.ativo+" · "+tier(i),[["Resumo","resumo.csv"],["Ano a ano","anual.csv"],["Curva diária","diario.csv"],["Operações","operacoes.csv"],["Grade de treino","treino.csv"],["Plano executado","plano.json"],["Origem dos dados","origem.json"]].map(([n,f])=>[n,r.pasta+"/"+f]))).join("")}
  ${data.mix?group("Diversificação · H20 a H27",[
    ["Estudo dos tempos gráficos","tempos.md"],["Triagem dos cinco tempos","evidencias/triagem_tempos.csv"],
    ["Triagem do viés horário","evidencias/triagem_fluxo.csv"],["WIN de referência","evidencias/base_win.csv"],
    ["Efeito na carteira","evidencias/carteira_wdo.csv"],["Efeito dos filtros","evidencias/carteira_fluxo.csv"],
    ["Pares de estratégias","evidencias/pares_wdo.csv"],["Reexecução M1","evidencias/execucao_m1.csv"],
    ["Pares com WIN H11 e H14","evidencias/referencias_pares.csv"],["Reamostragem dos pares","evidencias/blocos_pares.csv"],
    ["Filtros em M1","evidencias/execucao_fluxo.csv"],["Reamostragem","evidencias/blocos_tempos.csv"],
    ["Parâmetros fixos","evidencias/sensibilidade_tempos.csv"]
    ].map(([title,file])=>[title,"historico/2026-12-23/"+file])):""}
  ${group("Carteira e estudos anteriores",[
    ["Combinada por horário","resultados/win_combinado/output/pdf/win_combinado.pdf"],
    ["Limites de contratos","resultados/win_limites/output/pdf/win_limites.pdf"],
    ["Comparativo do Pattern RSI","resultados/comparacao_pattern_win/output/pdf/comparativo_win.pdf"],
    ["Cenários de execução e custos","historico/2026-12-23/evidencias/cenarios.csv"],
    ["Parâmetros anuais da combinada","historico/2026-12-23/evidencias/parametros.csv"]])}
  ${group("Pesquisa e método",[["Relatório da fábrica","historico/2026-12-23/fabrica.md"],["Triagem WIN · 90 cenários","historico/2026-12-23/evidencias/triagem.csv"],["Triagem WDO · 103 cenários","historico/2026-12-23/evidencias/triagem_wdo.csv"],["Pesquisa WDO","historico/2026-12-23/wdo.md"],["Histórico de hipóteses","historico/README.md"],["Catálogo de sinais","planos/README.md"],["Guia do projeto","README.md"]])}</div>`;
}
function charts(){
  if($("impulsePlot")){
    const {series}=data.h39.custos[impulse.cost];
    graph("impulsePlot",data.datas,series.map((values,i)=>{
      const v=acc(values);
      return {name:esc(impulseNames[i]),col:impulseColors[i],v:impulse.view==="dd"?drops(v):v};
    }));
  }
  if($("mixplot")){
    const {m,combined}=mixData(),values=a=>mix.view==="dd"?drops(acc(a)):acc(a);
    graph("mixplot",data.datas,[{name:"WIN + WDO",v:values(combined)},{name:"WIN",v:values(m.win)}]);
  }
  if($("overviewplot"))graph("overviewplot",data.datas,s.focus.map(k=>{const v=acc(flow(get(k)));return {name:names[k],v:s.graph==="dd"?drops(v):v}}));
  if($("histplot"))graph("histplot",data.limites.datas,[{name:"Combinada",v:data.limites.series[s.hist].curva}]);
  if($("bagplot"))graph("bagplot",data.datas,[{name:"Composição",v:acc(bagSeries())}]);
}
function render(){
  $("tip").hidden=true;
  const editable=["inicio","estrategias"].includes(s.page)||s.page==="carteira"&&s.portfolio==="sim";
  $("frame").textContent=editable&&run().plano.minutos>5?"Sinal "+run().plano.minutos+" min · Execução 5 min":"Execução 5 min";
  $("assets").innerHTML=editable?tabs([["WIN","WIN"],["WDO","WDO"]],run().ativo,"asset"):`<b>${s.page==="carteira"?"WIN":"WIN + WDO"}</b>`;
  $("menu").innerHTML=Object.entries(pages).map(([k,[name,ic]],i)=>`${i===0?"<small>Pesquisa</small>":k==="historico"?"<small>Biblioteca</small>":""}<a href="#${k}" ${s.page===k?'aria-current="page"':""}>${icon(ic,19)}${name}${k==="estrategias"?`<b>${rows().length}</b>`:""}</a>`).join("");
  $("periodo").textContent=editable||s.page==="diversificacao"?"03 jan 2022 – 21 dez 2026":"02 jan 2019 – 21 dez 2026";
  if(s.page==="h39"){
    $("assets").innerHTML="<b>WDO</b>";
    $("frame").textContent="Sinal 120 min · Execução 5 min";
    $("periodo").textContent="03 jan 2022 – 21 dez 2026";
  }
  $("screen").innerHTML=s.page==="h39"?impulseView():s.page==="ativos"?inventory():s.page==="diversificacao"?diversification():s.page==="historico"?head(`${data.estudos.length} estudos · Mais recentes primeiro`,search("histsearch","Buscar no histórico",s.search))+'<section class="panel" id="studies"></section>':s.page==="arquivos"?files():s.page==="carteira"?portfolio():strategyView();
  if(s.page==="ativos"){
    $("frame").textContent="Inventário";$("assets").innerHTML="<b>Base local</b>";
    $("periodo").textContent="23 dez 2026";showInventory();
  }
  if($("grid"))renderTable();if($("studies"))studies();charts();
}
function method(){
  showModal("Como ler o painel",`<h3>WIN e WDO</h3><p>De H20 a H26 o sinal usa blocos completos de 10 a 120 minutos desde as 09h. A execução e a marcação do risco usam barras de 5 minutos.</p><p>O primeiro treino vai de 2019 a 2021. A cada janeiro a fábrica usa os anos anteriores e escolhe uma regra por estratégia e teto. O teste termina em 21/12/2026. O histórico já havia sido explorado.</p>
  <h3>Seleção e custos</h3><p>Vence o maior lucro líquido dividido pelo drawdown de 5 minutos. O treino exige 200 operações em H14 a H17, 150 em H18 e 100 de H19 a H26, lucro e drawdown positivos. O custo base por operação é R$ 2 no WIN e R$ 11 no WDO. Aumentar o custo preserva negócios e parâmetros.</p>
  <h3>Limites e execução</h3><p>Operações independentes na abertura seguinte. Compras e vendas ocupam vagas separadas. Stop no toque, com ajuste de gap, alvo com folga de um tick (5 pontos no WIN e 0,5 no WDO) e zeragem no último fechamento disponível. O teto é individual por estratégia.</p>
  <h3>Triagem exploratória</h3><p>Passou quem lucrou em cada ano no custo base e no agregado a R$ 6 no WIN ou R$ 21 no WDO. “Parcial” indica seleção em parte dos anos e “Em caixa” indica ausência de parâmetros elegíveis em todos os anos. Um ano com parâmetros escolhidos pode terminar sem operações. O gráfico usa fechamentos diários. A tabela mostra o drawdown máximo nos fechamentos de cinco minutos.</p>
  <h3>Carteira</h3><p>H13 e H11 estudam a combinada do WIN. O simulador soma séries diárias de uma grade por vez. WIN + WDO compara H11 com uma ou duas regras do dólar, mantendo os custos de cada perna. No intermercado, o WIN serve de referência e só o WDO é negociado. Nenhuma tela envia ordens ou contém dados de uma conta real.</p>${link("planos/README.md","Guia da fábrica")}`);
}
function exportCSV(){
  const lines=[["Ativo","Grade","Limite","Custo total","Estratégia","Líquido","DD 5 min","Lucro/DD","Operações","Pico","Anos com parâmetros selecionados","Anos com operações","Anos positivos","Triagem"]];
  for(const r of list()){const t=stats(r);lines.push([run().ativo,run().id,s.limit,s.cost,names[r.nome],t.liquido,t.dd,dec(ratio(t)),t.operacoes,t.pico,t.ativos,t.operados,t.positivos,r.status])}
  const a=document.createElement("a");a.download=`${run().id}_${s.limit}${run().ativo}_custo${s.cost}.csv`;a.href=URL.createObjectURL(new Blob(["\ufeff"+lines.map(row=>row.join(";")).join("\r\n")],{type:"text/csv;charset=utf-8"}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
}
function go(k){if(location.hash!=="#"+k)location.hash=k;else route()}
function route(){
  if(location.hash==="#wdo")switchAsset("WDO");
  const k=location.hash.slice(1);s.page=Object.hasOwn(pages,k)?k:"inicio";s.query="";s.search="";
  if(s.page!=="estrategias")s.status="todas";
  $("modal").close();render();window.scrollTo(0,0);
}
document.addEventListener("click",e=>{
  const host=e.target.closest("[data-do]");if(!host)return;
  const [act,k]=host.dataset.do.split(":");
  if(act==="catalog"){catalog.page+=k==="next"?1:-1;return showInventory()}
  if(act==="asset"){
    switchAsset(k);
    if(s.page==="inicio")history.replaceState(null,"",k==="WDO"?"#wdo":"#inicio");
  }
  if(act==="close")return $("modal").close();
  if(act==="detail")return detail(k);
  if(act==="read"){
    const o=data.estudos.find(item=>item.id===k);
    return showModal(k+" · "+o.pergunta,`<section class="study">${o.ficha}${link(o.link,"Abrir arquivo original")}</section>`);
  }
  if(act==="compare")return comparePicker();
  if(act==="apply"){s.focus=picks();$("modal").close()}
  if(act==="graph")s.graph=k;
  if(act==="impulseView")impulse.view=k;
  if(act==="mixcost")mix.cost=k;
  if(act==="mixrules")return showModal("Regras da composição",[mix.a,mix.b].filter(Boolean).map(key=>{
    const {c,r}=mixSeries.get(key);
    return `<h3>${names[c.nome]} · ${r.plano.minutos} minutos · ${r.id}</h3><p>${esc(data.regras[c.nome])}</p>
      <div class="scroll"><table><thead><tr><th>Ano</th><th>Líquido</th><th>Escolha no treino</th></tr></thead><tbody>
      ${c.custos[mix.cost].anual.map(y=>`<tr><td>${y.ano}</td><td>${money(y.liquido)}</td><td>${params(y.parametros)}</td></tr>`).join("")}</tbody></table></div>`;
  }).join("")+note("N é a janela de cálculo. Stop e alvo estão em pontos de WDO. A composição foi escolhida após examinar os resultados."));
  if(act==="mixview")mix.view=k;
  if(act==="pair"){mix.a=k==="fluxo"?"H22/segue_fluxo":"H23/choque_duplo";mix.b="H24/impulso"}
  if(act==="single"){mix.a=k;mix.b="";window.scrollTo(0,0)}
  if(act==="selected"){s.status=rows().some(r=>r.status==="passou")?"passou":"todas";return go("estrategias")}
  if(act==="portfolio")s.portfolio=k;
  if(act==="bag"){s.bag=s.bag.includes(k)?s.bag.filter(n=>n!==k):s.bag.concat(k);s.portfolio="sim";return go("carteira")}
  if(act==="survivors")s.bag=rows().filter(r=>r.status==="passou").map(r=>r.nome);
  if(act==="clearbag")s.bag=[];
  if(act==="study"){
    if(k==="H39"&&data.h39)return go("h39");
    if(data.rodadas.some(r=>r.id===k)){changeRun(data.rodadas.findIndex(r=>r.id===k));return go("estrategias")}
    if(k==="H27")return go("diversificacao");
    s.portfolio="combinada";go("carteira");if(k==="H11")setTimeout(()=>$("wf")?.scrollIntoView({block:"center"}),100);return;
  }
  if(act==="sort"){s.desc=s.sort===k?!s.desc:!["nome","status"].includes(k);s.sort=k;return renderTable()}
  if(act==="reset"){s.query="";s.status="todas"}
  if(act==="export")return exportCSV();
  render();
});
document.addEventListener("input",({target:t})=>{
  if(t.id==="symbol"){catalog.query=t.value;catalog.page=0;showInventory()}
  if(t.id==="query"){s.query=t.value;renderTable()}
  if(t.id==="histsearch"){s.search=t.value;studies()}
});
document.addEventListener("change",({target:t})=>{
  if(t.id==="source"||t.id==="frameFilter"){
    catalog[t.id==="source"?"source":"frame"]=t.value;catalog.page=0;return showInventory();
  }
  if(t.name==="pick")return picks();
  if(t.name==="bag"){s.bag=[...document.querySelectorAll('input[name="bag"]:checked')].map(c=>c.value)}
  else if(t.id==="mixa"){mix.a=t.value;if(mix.a===mix.b)mix.b=""}
  else if(t.id==="mixb")mix.b=t.value;
  else if(t.id==="impulseCost")impulse.cost=t.value;
  else if(t.id==="impulseMetric")impulse.metric=t.value;
  else if(t.id==="grade")changeRun(+t.value);
  else if(["cost","hist","wf"].includes(t.id))s[t.id]=+t.value;
  else if(t.id==="limit"){s.limit=t.value;updateFocus()}else if(t.id==="status")s.status=t.value;
  else return;
  render();
});
$("method").innerHTML=icon("help",17)+"Método";$("method").onclick=method;
$("dated").textContent="Até "+day(data.datas.at(-1));document.querySelector(".dataicon").innerHTML=icon("data",20);
$("modal").addEventListener("close",()=>{const tip=$("tip");tip.hidden=true;document.body.append(tip)});
$("modal").addEventListener("scroll",()=>{$("tip").hidden=true});
window.addEventListener("hashchange",route);
window.addEventListener("resize",charts);
window.addEventListener("scroll",()=>{$("tip").hidden=true},{passive:true});
route();
