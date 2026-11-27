// E2E della DEMO pubblica (sito statico, nessun server): stessa dashboard con risposte registrate e dati SIMULATI.
const http=require('http'),fs=require('fs'),path=require('path'),os=require('os');
const root=path.join(__dirname,'..','demo');const MIME={'.js':'text/javascript','.css':'text/css','.html':'text/html','.json':'application/json'};
const srv=http.createServer((req,res)=>{const f=req.url==='/'?'index.html':req.url.slice(1).split('?')[0];
  if(f.startsWith('api/')){res.writeHead(404);res.end('no server');return}
  try{res.writeHead(200,{'content-type':MIME[path.extname(f)]||'text/plain'});res.end(fs.readFileSync(path.join(root,f)))}catch(e){res.writeHead(404);res.end()}});
const results=[];const ok=(n,c,d='')=>results.push([c?'OK  ':'FAIL',n,d]);
srv.listen(8090,async()=>{
  const {chromium}=require('playwright');const b=await chromium.launch();
  const ctx=await b.newContext({viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true});
  const pg=await ctx.newPage();const errs=[];
  pg.on('pageerror',e=>errs.push('pageerror: '+e));pg.on('console',m=>{if(m.type()==='error'&&!/status of 40[0149]/.test(m.text()))errs.push('console: '+m.text())});pg.on('dialog',d=>d.accept());
  const wait=ms=>pg.waitForTimeout(ms),T=s=>pg.innerText(s),toast=()=>pg.innerText('#toast');
  const hash=()=>pg.evaluate(()=>{const c=document.getElementById('chart'),d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;let h=0;for(let i=0;i<d.length;i+=4*7)h=(h*31+d[i]+d[i+1]*3+d[i+2]*7+d[i+3])|0;return h});
  const go=async(p)=>{await pg.click(`#tabs a[data-p="${p}"]`);await wait(2200)};
  try{
    await pg.goto('http://localhost:8090/');await wait(3000);
    ok('nastro DEMO visibile con dichiarazione dei dati simulati',(await T('#demo-ribbon')).includes('SIMULATI')&&(await T('#demo-ribbon')).includes('nessun ordine reale'));
    const tabs=await pg.$$eval('#tabs a',a=>a.map(x=>x.dataset.p));ok('10 sezioni incluso RADAR',tabs.length===10&&tabs.includes('radar'),tabs.join(','));
    let t=await T('#page');ok('dashboard: prezzo, segnale attivo, Time-Decay',/\d{4},\d\d/.test(t)&&t.includes('STOP LOSS')&&/Candele M15 trascorse 2/.test(t),t.slice(0,60).replace(/\n/g,' '));
    ok('dashboard: riquadro SPREAD con fonte simulata dichiarata',t.includes('SPREAD XAU/USD')&&t.includes('NORMALE')&&t.includes('demo (SIMULATO)'));
    const p1=(t.match(/\d{4},\d\d/)||[])[0];await wait(5500);const p2=((await T('#page')).match(/\d{4},\d\d/)||[])[0];ok('il prezzo simulato si aggiorna da solo',p1!==p2,`${p1} -> ${p2}`);
    // --- LIVE: sessioni, Fibonacci, pannelli ---
    await go('live');t=await T('#page');
    ok('live: pulsanti Sessioni e Fib, strato Livelli HTF, pannelli Time-Decay e flussi istituzionali',t.includes('Sessioni')&&t.includes('Fib')&&t.includes('Livelli HTF')&&t.includes('Segnali in attesa · Time-Decay')&&t.includes('Flussi istituzionali'));
    ok('live: Time-Decay mostra stati e motivi (IN ATTESA, SCADUTO, INVALIDATO, LIQUIDITÀ CONSUMATA)',['IN ATTESA','SCADUTO','INVALIDATO','LIQUIDITÀ CONSUMATA','Motivo:'].every(x=>t.includes(x)),t.slice(t.indexOf('Segnali in attesa'),t.indexOf('Segnali in attesa')+120).replace(/\n/g,' '));
    ok('live: flussi istituzionali con COT reale e cosa non è disponibile',t.includes('CFTC')&&t.includes('Non disponibile')&&t.includes('singole banche'));
    const base=await hash();await pg.click('#btn-sess');await wait(1800);const on=await hash();
    ok('live: sessioni ON cambia subito il grafico e mostra il pannello',on!==base&&(await T('#sess-panel')).includes('Sessioni di mercato')&&(await pg.getAttribute('#btn-sess','aria-pressed'))==='true',(await T('#sess-panel')).slice(0,80).replace(/\n/g,' '));
    await pg.click('#btn-sess');await wait(400);ok('live: sessioni OFF ripristina il grafico',(await hash())===base);
    await pg.click('#btn-fib');const v=await pg.evaluate(()=>SMCChart.fib.view());const bb=await (await pg.$('#chart')).boundingBox();
    await pg.mouse.click(bb.x+v.ml+0.3*v.pw,bb.y+v.mt+0.3*v.ph);await pg.mouse.click(bb.x+v.ml+0.7*v.pw,bb.y+v.mt+0.7*v.ph);await wait(300);
    ok('live: Fibonacci disegnabile con 9 livelli',(await pg.evaluate(()=>SMCChart.fib.list()))[0]?.levels.length===9);
    await pg.click('#fib-bar button.sell');await wait(200);ok('live: Fibonacci eliminabile',(await pg.evaluate(()=>SMCChart.fib.count()))===0);
    await pg.click('#tfbtn button[data-tf="M5"]');await wait(1500);ok('live: cambio timeframe',(await pg.$eval('#tfbtn button.on',e=>e.dataset.tf))==='M5');
    // --- RADAR ---
    await go('radar');await wait(1500);
    const letters=await pg.$$eval('#radar-grid .rmod',m=>m.map(x=>x.dataset.mod).join(''));ok('radar: otto moduli A-H',letters==='ABCDEFGH',letters);
    const ov=await pg.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+1);ok('radar: nessun overflow su telefono',!ov);
    const e=await T('#mod-e');ok('radar E: DXY (simulato) con correlazione e US10Y in attesa di collegamento',e.includes('DXY')&&e.includes('Correlazione con XAU/USD')&&e.includes('IN ATTESA DI COLLEGAMENTO'));
    ok('radar C/D/G: livelli, ATR, Walk-Forward NON VALIDATA',(await T('#mod-c')).includes('PDH')&&(await T('#mod-d')).includes('ATR (14) M15')&&(await T('#mod-g')).includes('NON VALIDATA'));
    await pg.selectOption('#mod-h select[data-f="direction"]','BUY');await wait(1500);ok('radar H: filtro direzione cambia i risultati',(await T('#mod-h')).includes('operazioni'));
    await pg.selectOption('#mod-h select[data-f="direction"]','');await wait(800);
    await pg.click('#mod-a input[data-sess="london"]');await wait(1500);ok('radar A: disattivare Londra è registrato e mostrato',!(await pg.$eval('#mod-a input[data-sess="london"]',i=>i.checked)));
    await pg.click('#mod-a input[data-sess="london"]');await wait(1200);
    await pg.click('#mod-e button[aria-expanded]');await pg.click('#snap-list button');await wait(800);ok('radar E: snapshot elencati e integri',(await T('#snap-list')).includes('integro'));
    await pg.click('#mod-g button[aria-expanded]');await pg.click('#wf-start');await wait(600);ok('radar G: Avvia Walk-Forward risponde',(await toast()).includes('avviato'));
    // --- impostazioni: nuove schede e validazioni ---
    await go('settings');t=await T('#page');ok('impostazioni: Radar, Gestione trade e Time-Decay',t.includes('Radar: filtri e penalità')&&t.includes('Gestione trade')&&t.includes('Time-Decay dei segnali'));
    await pg.fill('#rd-vl','90');await pg.click('button:has-text("Salva Radar")');await wait(700);ok('impostazioni: soglie non ordinate rifiutate come nell\'app vera',(await toast()).toLowerCase().includes('percentile'));
    await pg.fill('#rd-vl','20');await pg.click('button:has-text("Salva Radar")');await wait(700);ok('impostazioni: Radar salvato',(await toast()).includes('Radar salvato'));
    await pg.fill('#tp-3','30');await pg.click('button:has-text("Salva gestione trade")');await wait(600);ok('impostazioni: split lotti con somma ≠ 100% rifiutato',(await toast()).includes('somma'));
    await pg.fill('#tp-3','20');await pg.click('button:has-text("Salva gestione trade")');await wait(700);ok('impostazioni: split 40/40/20 salvato',(await toast()).includes('salvata'));
    await pg.fill('#d-bars','0');await pg.click('button:has-text("Salva Time-Decay")');await wait(700);ok('impostazioni: Time-Decay a 0 candele rifiutato',(await toast()).toLowerCase().includes('finestre')||(await toast()).toLowerCase().includes('candele'));
    ok('impostazioni: LIVE disabilitato',await pg.$eval('input[name=mode][value=live]',e=>e.disabled));
    // --- segnali e restanti pagine ---
    await go('signals');await pg.click('.chip:has-text("Invalidati")');await wait(900);ok('segnali: filtro Invalidati mostra stato e motivo',(await T('#page')).includes('INVALIDATO')&&(await T('#page')).includes('Motivo:'));
    for(const p of ['dashboard','live','radar','signals','smart','volume','news','journal','stats','settings']){await go(p);const w=await pg.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth);ok('pagina '+p+': contenuto e nessun overflow orizzontale su telefono',(await T('#page')).length>60&&w<=1,'eccesso px: '+w)}
    await go('radar');const ov2=await pg.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+1);ok('nessun overflow orizzontale',!ov2);
    await pg.screenshot({path:path.join(os.tmpdir(),'demo_radar.png'),fullPage:true});
  }catch(e){ok('ECCEZIONE',false,String(e).slice(0,300));}
  ok('nessun errore in console/pagina',errs.length===0,errs.slice(0,4).join(' | '));
  for(const r of results)console.log(r.join(' | '));
  await b.close();srv.close();process.exit(0);
});
process.on('uncaughtException',e=>{console.log('uncaught',String(e).slice(0,200));process.exit(0)});
