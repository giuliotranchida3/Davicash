// E2E RADAR: otto moduli, valori confrontati con l'API, interazioni, livelli HTF sul grafico, impostazioni. Richiede API su :8000
// avviata con MACRO_PROVIDER=twelvedata e i dati di `python e2e/seed_radar.py seed`.
const http=require('http'),fs=require('fs'),net=require('net'),path=require('path'),os=require('os');
const root=path.join(__dirname,'..','web');const MIME={'.js':'text/javascript','.css':'text/css','.html':'text/html'};
const srv=http.createServer((req,res)=>{
  if(req.url.startsWith('/api/')){const p=http.request({host:'localhost',port:8000,path:req.url.slice(4),method:req.method,headers:req.headers},r=>{res.writeHead(r.statusCode,r.headers);r.pipe(res)});req.on('error',()=>{});p.on('error',()=>res.end());req.pipe(p);}
  else{const f=req.url==='/'?'index.html':req.url.slice(1).split('?')[0];try{res.writeHead(200,{'content-type':MIME[path.extname(f)]||'text/plain'});res.end(fs.readFileSync(path.join(root,f)))}catch(e){res.writeHead(404);res.end()}}
});
srv.on('upgrade',(req,sock,head)=>{const up=net.connect(8000,'localhost',()=>{up.write(`${req.method} ${req.url.slice(4)} HTTP/1.1\r\n`+Object.entries(req.headers).map(([k,v])=>`${k}: ${v}`).join('\r\n')+'\r\n\r\n');up.write(head);sock.pipe(up);up.pipe(sock)});sock.on('error',()=>{});up.on('error',()=>{})});
const cp=require('child_process');const seed=m=>cp.execFileSync('python3',[path.join(__dirname,'seed_radar.py'),m],{stdio:'pipe'});
const API='http://localhost:8000';const J=async p=>(await fetch(API+p)).json();
const put=(p,b)=>fetch(API+p,{method:'PUT',headers:{'content-type':'application/json'},body:JSON.stringify(b)});
const num=(v,d=2)=>Number(v).toLocaleString('it-IT',{minimumFractionDigits:d,maximumFractionDigits:d});
const results=[];const ok=(n,c,d='')=>results.push([c?'OK  ':'FAIL',n,d]);
srv.listen(8088,async()=>{
  seed('seed'); // dati sintetici freschi a ogni esecuzione (riproducibile)
  const {chromium}=require('playwright');const b=await chromium.launch();
  const ctx=await b.newContext({viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true});
  const pg=await ctx.newPage();const errs=[];
  pg.on('pageerror',e=>errs.push('pageerror: '+e));pg.on('console',m=>{if(m.type()==='error')errs.push('console: '+m.text())});pg.on('dialog',d=>d.accept());
  const wait=ms=>pg.waitForTimeout(ms),T=s=>pg.innerText(s),toast=()=>pg.innerText('#toast');
  const hash=()=>pg.evaluate(()=>{const c=document.getElementById('chart'),d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;let h=0;for(let i=0;i<d.length;i+=4*7)h=(h*31+d[i]+d[i+1]*3+d[i+2]*7+d[i+3])|0;return h});
  try{
    const R=await J('/radar'),M=R.modules;
    await pg.goto('http://localhost:8088/#radar');await wait(3800);
    const tabs=await pg.$$eval('#tabs a',a=>a.map(x=>x.dataset.p));
    ok('navigazione: sezione RADAR presente (10 sezioni)',tabs.includes('radar')&&tabs.length===10,tabs.join(','));
    const letters=await pg.$$eval('#radar-grid .rmod',m=>m.map(x=>x.dataset.mod));
    ok('otto moduli A-H in ordine',letters.join('')==='ABCDEFGH',letters.join(''));
    const titles=await pg.$$eval('#radar-grid .rmod b',x=>x.map(y=>y.textContent));
    ok('titoli dei moduli come da specifica',['Filtro sessioni & Killzone','Blackout news ad alto impatto','Livelli liquidità HTF & Bias MTF','Filtro regime volatilità','Correlazione macro & Slippage detect','Gestione trade, costi & parametri risk','Statistiche significative & Walk-Forward Gate','Tracker escursione trade (MAE / MFE)'].every(t=>titles.includes(t)),titles.join(' | ').slice(0,120));
    const ov=await pg.evaluate(()=>({sw:document.documentElement.scrollWidth,iw:window.innerWidth,w:[...document.querySelectorAll('.rmod')].map(m=>m.getBoundingClientRect().right)}));
    ok('telefono: nessun overflow e nessun riquadro tagliato',ov.sw<=ov.iw+1&&ov.w.every(r=>r<=ov.iw+1),JSON.stringify([ov.sw,ov.iw]));
    await pg.screenshot({path:path.join(os.tmpdir(),'radar_top.png'),fullPage:true});
    // ---- A ----
    let a=await T('#mod-a');ok('A: sessioni, Killzone e Time-Decay attivo',a.includes('Time-Decay attivo')&&a.includes('Attiva:')&&a.includes('Filtro'));
    const chk=await pg.$$eval('#mod-a input[data-sess]',x=>Object.fromEntries(x.map(i=>[i.dataset.sess,i.checked])));
    ok('A: attivazione per sessione = impostazioni',chk.tokyo===M.A.enabled.tokyo&&chk.london===M.A.enabled.london&&chk.newyork===M.A.enabled.newyork);
    await pg.click('#mod-a input[data-sess="london"]');await wait(1800);
    ok('A: disattivare Londra salva l\'impostazione e aggiorna la pagina',(await J('/settings')).radar.sess_london===false&&!(await pg.$eval('#mod-a input[data-sess="london"]',i=>i.checked)));
    await pg.click('#mod-a input[data-sess="london"]');await wait(1500);
    await pg.click('#a-filter');await wait(1500);ok('A: filtro sessioni attivabile',(await J('/settings')).radar.session_filter===true);
    await pg.click('#a-filter');await wait(1500);ok('A: filtro ripristinato',(await J('/settings')).radar.session_filter===false&&(await J('/settings')).radar.sess_london===true);
    // ---- B ----
    const bt=await T('#mod-b');ok('B: blackout attivo con evento, finestra ±15 min e stato',bt.includes('BLACKOUT ATTIVO')&&bt.includes('CPI m/m (test)')&&bt.includes('Finestra −15/+15 min')&&bt.includes('Impatto ≥'),bt.replace(/\n/g,' | ').slice(0,140));
    // ---- C ----
    const ct=await T('#mod-c');const pdh=M.C.levels.levels.find(x=>x.key==='PDH');
    ok('C: livelli PDH/PDL/PWH/PWL con prezzo reale dal Radar',['PDH','PDL','PWH','PWL'].every(k=>ct.includes(k))&&ct.includes(num(pdh.price)),ct.replace(/\n/g,' ').slice(0,120));
    ok('C: liquidità già consumata dichiarata',pdh.consumed&&ct.includes('consumata'));
    ok('C: bias per M15/H1/H4 e allineamento',ct.includes('M15: Rialzista')&&ct.includes('H1: Rialzista')&&ct.includes('H4: Neutro')&&ct.includes('Allineamento Bias')&&ct.includes(Math.round(M.C.bias.alignment*100)+'%'));
    // ---- D ----
    const dt=await T('#mod-d');const vol=M.D.volatility;
    ok('D: ATR (14) M15, percentile e classe',dt.includes('ATR (14) M15')&&dt.includes(num(vol.atr))&&dt.includes(vol.label)&&dt.includes('percentile '+num(vol.percentile,0)),dt.replace(/\n/g,' ').slice(0,120));
    const left=await pg.$eval('#mod-d .pbar b',e=>parseFloat(e.style.left));ok('D: barra dinamica posizionata sul percentile',Math.abs(left-vol.percentile)<0.2,String(left));
    await pg.click('#mod-d button[aria-expanded]');await wait(300);
    const d2=await T('#mod-d');ok('D: dettagli: comportamento per sessione con n campioni',d2.includes('Range medio')&&d2.includes('Londra')&&d2.includes('descrittivo'));
    await pg.click('#mod-d button[aria-expanded]');await wait(200);ok('D: riquadro richiudibile',await pg.$eval('#mod-d .rdet',e=>e.hidden));
    // ---- E ----
    const et=await T('#mod-e');const dx=M.E.macro.dxy;
    ok('E: DXY con valore, direzione, correlazioni e stato',et.includes('DXY')&&et.includes('Coerente')&&et.includes([16,96,480].map(w=>num(dx.corr[String(w)])).join(' · ')),et.replace(/\n/g,' ').slice(0,140));
    ok('E: DXY ha il grafico miniaturizzato',await pg.$eval('#mod-e .rsub svg.spark',e=>!!e).catch(()=>false));
    ok('E: US10Y senza fonte = IN ATTESA DI COLLEGAMENTO (nessun dato finto)',et.includes('US10Y')&&et.includes('IN ATTESA DI COLLEGAMENTO'));
    ok('E: slippage etichettato SIMULATO con numeri reali dalle operazioni',et.includes('SIMULATO (PAPER)')&&et.includes('Operazioni')&&et.includes(String(M.E.slippage.count)));
    ok('E: log snapshot integro con conteggio',et.includes('Integro')&&et.includes('Snapshot registrati'));
    await pg.click('#mod-e button[aria-expanded]');await pg.click('#snap-list button');await wait(900);
    const sl=await T('#snap-list');ok('E: snapshot recuperabili (elenco con integrità)',sl.includes('integro')&&sl.includes('signal'));
    await pg.click('#snap-list tbody tr');await wait(700);ok('E: apertura di uno snapshot mostra il contenuto salvato',(await T('#snap-list')).includes('"checks"'));
    // ---- F ----
    const ft=await T('#mod-f');ok('F: circuit breaker, split 40/40/20 e break-even',ft.includes('Regolare')&&ft.includes('40% / 40% / 20%')&&ft.includes('Break-even a TP1')&&ft.includes('Limite giornaliero'),ft.replace(/\n/g,' ').slice(0,150));
    await pg.click('#mod-f button[aria-expanded]');await wait(300);const f2=await T('#mod-f');
    ok('F: costi con la fonte di ogni voce, nessuna spacciata per broker',f2.includes('Commissione per lato')&&f2.includes('Spread')&&f2.includes('Altri costi del broker')&&f2.includes('n/d')&&(f2.includes('impostata')||f2.includes('nessuna commissione configurata')));
    // ---- G ----
    const gt=await T('#mod-g'),wf=M.G.walkforward;
    ok('G: statistiche (operazioni, win rate, PF, expectancy, drawdown) e curva di equity',gt.includes('Operazioni')&&gt.includes('Win rate')&&gt.includes('Profit Factor')&&gt.includes('Expectancy')&&gt.includes('Drawdown'));
    ok('G: Walk-Forward Gate NON VALIDATA con progresso reale '+wf.passed+'/'+wf.total,gt.includes('NON VALIDATA')&&gt.includes(wf.passed+' / '+wf.total+' criteri')&&!gt.includes('VALIDATA (tutti'));
    await pg.click('#mod-g button[aria-expanded]');await wait(300);const marks=await pg.$$eval('#mod-g .rdet td',x=>x.map(y=>y.textContent));
    ok('G: criteri con ✓/✗ coerenti con l\'API e punti di controllo',marks.filter(x=>x==='✓').length===wf.passed&&marks.filter(x=>x==='✗'||x==='–').length===wf.total-wf.passed&&(await T('#mod-g')).includes('Punto di controllo'));
    // ---- H ----
    const ht=await T('#mod-h');ok('H: operazioni, MFE/MAE massimi',ht.includes(M.H.trades+' operazioni')&&ht.includes('MFE max')&&ht.includes('MAE max'));
    await pg.selectOption('#mod-h select[data-f="direction"]','BUY');await wait(1800);
    const hb=await J('/radar/excursions?direction=BUY');ok('H: filtro per direzione BUY = API',(await T('#mod-h')).includes(hb.trades+' operazioni')&&hb.trades<M.H.trades,`${hb.trades}/${M.H.trades}`);
    await pg.click('#mod-h button[aria-expanded]');await wait(300);ok('H: grafici a barre MFE e MAE (istogrammi)',(await pg.$$('#mod-h .hbar')).length===12);
    await pg.selectOption('#mod-h select[data-f="direction"]','');await wait(1500);
    // ---- aggiornamento automatico: lo stato espanso sopravvive ----
    await pg.click('#mod-f button[aria-expanded]').catch(()=>{});await wait(100);
    const before=await T('#radar-upd');await wait(16500);const after=await T('#radar-upd');
    ok('aggiornamento automatico dei dati senza chiudere i riquadri aperti',before!==after&&!(await pg.$eval('#mod-g .rdet',e=>e.hidden)),before+' → '+after);
    // ---- livelli HTF sul grafico ----
    await pg.goto('http://localhost:8088/#live');await wait(4000);
    ok('grafico: strato «Livelli HTF» presente e attivo',await pg.$eval('#layers input[data-l="htf"]',i=>i.checked)&&(await T('#legend')).includes('PDH/PDL'));
    const v=await pg.evaluate(()=>SMCChart.fib.view());const lv=(await J('/radar')).modules.C.levels.levels;
    const col={PDL:[251,191,36],PWH:[251,113,133],PWL:[251,113,133],PDH:[251,191,36]};
    const sample=async(price,rgb)=>pg.evaluate(([p,rgb,v])=>{const c=document.getElementById('chart'),dpr=c.width/c.clientWidth,ctx=c.getContext('2d');const y=v.mt+(v.mx-p)/(v.mx-v.mn)*v.ph;if(y<v.mt||y>v.mt+v.ph)return 'fuori';let hit=0;for(let dy=-2;dy<=2;dy++)for(let x=v.ml+10;x<v.ml+v.pw-10;x+=3){const d=ctx.getImageData(Math.round(x*dpr),Math.round((y+dy)*dpr),1,1).data;if(Math.hypot(d[0]-rgb[0],d[1]-rgb[1],d[2]-rgb[2])<45&&d[3]>0)hit++}return hit>12?'ok':'no'},[price,rgb,v]);
    const found={};for(const x of lv){found[x.key]=await sample(x.price,col[x.key])}
    ok('grafico: i livelli HTF visibili sono disegnati con il loro colore',Object.values(found).includes('ok')&&!Object.values(found).includes('no'),JSON.stringify(found));
    const hOn=await hash();await pg.uncheck('#layers input[data-l="htf"]');await wait(400);const hOff=await hash();
    ok('grafico: spegnere lo strato nasconde i livelli (e la legenda)',hOn!==hOff&&!(await T('#legend')).includes('PDH/PDL'));
    await pg.check('#layers input[data-l="htf"]');await wait(1200);ok('grafico: riaccendere ripristina il disegno identico',(await hash())===hOn);
    // ---- impostazioni ----
    await pg.goto('http://localhost:8088/#settings');await wait(2600);
    const st=await T('#page');ok('impostazioni: schede Radar e Gestione trade presenti',st.includes('Radar: filtri e penalità')&&st.includes('Gestione trade: divisione lotti e break-even'));
    await pg.fill('#rd-vl','90');await pg.click('button:has-text("Salva Radar")');await wait(900);ok('impostazioni Radar: soglie non ordinate rifiutate',(await toast()).toLowerCase().includes('percentile'),await toast());
    await pg.fill('#rd-vl','20');await pg.fill('#rd-kzp','7');await pg.click('button:has-text("Salva Radar")');await wait(900);
    ok('impostazioni Radar: salvataggio persistente',(await J('/settings')).radar.post_kz_penalty===7&&(await toast()).includes('Radar salvato'));
    await pg.fill('#tp-1','50');await pg.fill('#tp-2','30');await pg.fill('#tp-3','30');await pg.click('button:has-text("Salva gestione trade")');await wait(700);
    ok('impostazioni trade: somma diversa da 100% rifiutata',(await toast()).includes('somma')&&JSON.stringify((await J('/settings')).risk.tp_split)==='[0.4,0.4,0.2]');
    await pg.fill('#tp-3','20');await pg.uncheck('#be-net');await pg.click('button:has-text("Salva gestione trade")');await wait(900);
    const rs=(await J('/settings')).risk;ok('impostazioni trade: 50/30/20 salvato, pareggio netto disattivabile',JSON.stringify(rs.tp_split)==='[0.5,0.3,0.2]'&&rs.breakeven_net===false);
    await put('/settings/risk',{tp_split:[0.4,0.4,0.2],breakeven_net:true});await put('/settings/radar',{post_kz_penalty:5});
    const ov2=await pg.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+1);ok('impostazioni: nessun overflow su telefono',!ov2);
    // ---- Walk-Forward: avvio dal Radar ----
    await pg.goto('http://localhost:8088/#radar');await wait(3000);await pg.click('#mod-g button[aria-expanded]');
    await pg.click('#wf-start');await wait(500);ok('G: «Avvia Walk-Forward» parte davvero',(await toast()).includes('avviato'),await toast());
    await wait(4000);const gt2=await T('#mod-g');const wfn=await J('/radar/walkforward');ok('G: lo stato del nuovo Walk-Forward è mostrato con il suo motivo (mai un esito inventato)',['running','failed','done'].includes(wfn.state)&&gt2.includes('NON VALIDATA')&&(wfn.state==='running'?gt2.includes('in corso'):wfn.state==='failed'?gt2.includes(wfn.message.slice(0,25)):gt2.includes('criteri')),wfn.state+': '+String(wfn.message||'').slice(0,80));
  }catch(e){ok('ECCEZIONE',false,String(e).slice(0,300));}
  const real=errs.filter(e=>!/status of 40[0149]/.test(e));ok('nessun errore in console/pagina',real.length===0,real.slice(0,4).join(' | '));
  for(const r of results)console.log(r.join(' | '));
  seed('clean');await b.close();srv.close();process.exit(0);
});
process.on('uncaughtException',e=>{console.log('uncaught',String(e).slice(0,200));process.exit(0)});
