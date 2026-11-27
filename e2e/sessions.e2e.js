// E2E sessioni (LIVE CHRONO): pulsante, disegno sul grafico, pannello, persistenza, flussi istituzionali.
const http=require('http'),fs=require('fs'),net=require('net'),path=require('path'),cp=require('child_process'),os=require('os');
const root=path.join(__dirname,'..','web');const MIME={'.js':'text/javascript','.css':'text/css','.html':'text/html'};
const srv=http.createServer((req,res)=>{
  if(req.url.startsWith('/api/')){const p=http.request({host:'localhost',port:8000,path:req.url.slice(4),method:req.method,headers:req.headers},r=>{res.writeHead(r.statusCode,r.headers);r.pipe(res)});req.on('error',()=>{});p.on('error',()=>res.end());req.pipe(p);}
  else{const f=req.url==='/'?'index.html':req.url.slice(1).split('?')[0];try{res.writeHead(200,{'content-type':MIME[path.extname(f)]||'text/plain'});res.end(fs.readFileSync(path.join(root,f)))}catch(e){res.writeHead(404);res.end()}}
});
srv.on('upgrade',(req,sock,head)=>{const up=net.connect(8000,'localhost',()=>{up.write(`${req.method} ${req.url.slice(4)} HTTP/1.1\r\n`+Object.entries(req.headers).map(([k,v])=>`${k}: ${v}`).join('\r\n')+'\r\n\r\n');up.write(head);sock.pipe(up);up.pipe(sock)});sock.on('error',()=>{});up.on('error',()=>{})});
const DB='postgresql://davicash:davicash@localhost/davicash';
const psql=sql=>cp.execFileSync('psql',[DB,'-q','-At','-c',sql]).toString().trim();
const SYM='XAU_USD';
// candele SINTETICHE di test: lun 12/01/2026 00:00 UTC -> mer 14/01 12:00 UTC (ora solare: Londra = UTC, New York = UTC-5)
function seed(){
  for(const [tf,step] of [['M5',5],['M15',15]]){
    psql(`insert into candles(symbol,timeframe,ts_open,open,high,low,close,volume,n_source,complete,source)
      select '${SYM}','${tf}',t, 2000+ (extract(epoch from t)::bigint/60/${step} % 7)/10.0, 2000.3+(extract(epoch from t)::bigint/60/${step} % 7)/10.0, 1999.7+(extract(epoch from t)::bigint/60/${step} % 7)/10.0, 2000.1+(extract(epoch from t)::bigint/60/${step} % 7)/10.0, 1, ${step}, true, 'e2e-sessions'
      from generate_series(timestamptz '2026-01-12 00:00+00', timestamptz '2026-01-14 12:00+00', interval '${step} minutes') t on conflict do nothing`);
  }
  // picco e minimo noti dentro Londra mar 13/01: 10:00 UTC -> 2050 ; 12:00 UTC -> 1950 (Tokyo finisce 09:00 UTC)
  for(const [tf,step] of [['M5',5],['M15',15]]){
    psql(`update candles set high=2050 where symbol='${SYM}' and timeframe='${tf}' and ts_open='2026-01-13 10:00+00'`);
    psql(`update candles set low=1950 where symbol='${SYM}' and timeframe='${tf}' and ts_open='2026-01-13 12:00+00'`);
  }
}
const cleanup=()=>psql(`delete from candles where source='e2e-sessions'`);
const results=[];const ok=(n,c,d='')=>results.push([c?'OK  ':'FAIL',n,d]);
srv.listen(8085,async()=>{
  cleanup();seed();
  const {chromium}=require('playwright');const b=await chromium.launch();
  const ctx=await b.newContext({viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true});
  const pg=await ctx.newPage();const errs=[];
  pg.on('pageerror',e=>errs.push('pageerror: '+e));pg.on('console',m=>{if(m.type()==='error')errs.push('console: '+m.text())});
  const wait=ms=>pg.waitForTimeout(ms),txt=()=>pg.innerText('#page'),toast=()=>pg.innerText('#toast');
  const hash=()=>pg.evaluate(()=>{const c=document.getElementById('chart'),d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;let h=0,n=0;for(let i=0;i<d.length;i+=4*7){h=(h*31+d[i]+d[i+1]*3+d[i+2]*7+d[i+3])|0;if(d[i+3]>0)n++}return {h,n}});
  const goLive=(until,tf='M15')=>pg.evaluate(([u,t])=>DC.go('live',{tf:t,until:u}),[until,tf]);
  try{
    await pg.goto('http://localhost:8085/#dashboard');await wait(1500);
    await goLive('2026-01-14T12:00:00Z');await wait(2500);
    ok('pulsante Sessioni presente, spento di default',(await pg.innerText('#btn-sess')).includes('OFF')&&(await pg.getAttribute('#btn-sess','aria-pressed'))==='false');
    ok('pannello sessioni nascosto quando spento',await pg.$eval('#sess-panel',e=>e.hidden));
    const off=await hash();ok('grafico disegnato (candele reali di test)',off.n>500,JSON.stringify(off));
    await pg.screenshot({path:path.join(os.tmpdir(),'sess_off.png'),fullPage:true});
    await pg.evaluate(()=>{window.__marker='no-reload'});
    await pg.click('#btn-sess');await wait(250);
    const on1=await hash();
    ok('attivazione immediata: il grafico cambia senza ricaricare la pagina',on1.h!==off.h&&(await pg.evaluate(()=>window.__marker))==='no-reload',`${off.h} -> ${on1.h}`);
    await wait(2200);
    const on=await hash();ok('con i dati arrivati il disegno è completo (fasce, Killzone, linee)',on.h!==off.h&&on.n>off.n,`${off.n} -> ${on.n}`);
    ok('pulsante acceso',(await pg.innerText('#btn-sess')).includes('ON')&&(await pg.getAttribute('#btn-sess','aria-pressed'))==='true');
    const leg=await pg.innerText('#legend');ok('legenda: sessioni, Killzone, overlap, aperture',['Tokyo','Londra','New York','Killzone','Overlap','Midnight Open','Apertura giornaliera','Apertura settimanale'].every(x=>leg.includes(x)));
    let panel=await pg.innerText('#sess-panel');
    ok('pannello: sessione attiva LONDRA (14/01 12:00 UTC) e nessuna Killzone / overlap',panel.includes('Attiva: LONDRA')&&panel.includes('Nessuna Killzone attiva')&&/Overlap Londra\/New York: no/.test(panel),panel.replace(/\n/g,' | ').slice(0,200));
    ok('pannello: orari locali con fuso (GMT, EST, JST) e giorno della settimana',panel.includes('GMT')&&panel.includes('Mer'));
    await pg.screenshot({path:path.join(os.tmpdir(),'sess_on.png'),fullPage:true});
    const api=await (await fetch('http://localhost:8000/analysis/sessions?t_from=2026-01-13T00:00:00Z&t_to=2026-01-13T23:00:00Z&at=2026-01-14T00:00:00Z')).json();
    const ld=api.sessions.find(s=>s.key==='london'&&s.local_date==='2026-01-13');
    ok('API: Londra mar 13/01 high 2050, low 1950, range 100 (osservati)',ld&&ld.high===2050&&ld.low===1950&&ld.range===100,JSON.stringify(ld&&[ld.high,ld.low,ld.range]));
    const tk=api.sessions.find(s=>s.key==='tokyo'&&s.local_date==='2026-01-13');ok('API: il picco di Londra non finisce in Tokyo',tk&&tk.high<2050&&tk.low>1950);
    // cambio timeframe: l'indicatore resta attivo
    await pg.click('#tfbtn button[data-tf="M5"]');await wait(2500);const m5=await hash();
    ok('timeframe M5: indicatore ancora attivo e ridisegnato',(await pg.getAttribute('#btn-sess','aria-pressed'))==='true'&&m5.n>2000);
    await pg.click('#tfbtn button[data-tf="H1"]');await wait(2200);ok('timeframe H1 senza errori',(await pg.innerText('#legend')).includes('Killzone'));
    await pg.click('#tfbtn button[data-tf="D1"]');await wait(1500);ok('D1: l\'indicatore dichiara di non supportare il timeframe (nessun disegno inventato)',(await pg.evaluate(()=>SMCChart.supportsSessions()))===false);
    await pg.click('#tfbtn button[data-tf="M15"]');await wait(2200);
    // spegnimento: torna ESATTAMENTE al grafico di prima
    await pg.click('#btn-sess');await wait(300);
    const off2=await hash();ok('spegnimento immediato: grafico identico a quello senza indicatore',off2.h===off.h,`${off.h} vs ${off2.h}`);
    ok('spegnimento: pannello nascosto e legenda senza sessioni',await pg.$eval('#sess-panel',e=>e.hidden)&&!(await pg.innerText('#legend')).includes('Killzone'));
    // massimo/minimo/range di martedì (sessione Londra chiusa) mostrati nel pannello, osservati dalle candele
    await pg.click('#btn-sess');await wait(500);
    await goLive('2026-01-13T20:00:00Z');await wait(3000);
    const tue=await pg.innerText('#sess-panel');const lrow=tue.split('\n').find(l=>l.startsWith('LONDRA'))||'';
    ok('pannello (13/01 20:00 UTC): Londra Mar con max 2050,00 / min 1950,00 / range 100,00',/Mar/.test(lrow)&&lrow.includes('2050,00')&&lrow.includes('1950,00')&&lrow.includes('100,00'),lrow);
    ok('pannello: aperture con prezzo reale e stato',tue.includes('Midnight Open')&&/Midnight Open[^\n]*\d{4},\d\d/.test(tue),(tue.split('\n').find(l=>l.startsWith('Midnight'))||''));
    // persistenza e overlap attivo
    await goLive('2026-01-14T14:00:00Z');await wait(3000);
    panel=await pg.innerText('#sess-panel');
    ok('14/01 14:00 UTC: Londra + New York, Killzone New York, overlap ATTIVO',panel.includes('LONDRA')&&panel.includes('NEW YORK')&&/Killzone: NEW YORK Killzone/.test(panel)&&/Overlap Londra\/New York: ATTIVO/.test(panel),panel.replace(/\n/g,' | ').slice(0,220));
    await pg.reload();await wait(1500);await goLive('2026-01-14T14:00:00Z');await wait(2800);
    ok('persistenza: dopo il ricaricamento il pulsante resta acceso',(await pg.innerText('#btn-sess')).includes('ON')&&!(await pg.$eval('#sess-panel',e=>e.hidden)));
    // flussi istituzionali: solo dati verificabili
    const inst=await pg.innerText('#inst-card');
    ok('flussi istituzionali: dichiara cosa NON è disponibile (singole banche, intraday)',inst.includes('singole banche')&&inst.includes('Non disponibile'));
    ok('flussi istituzionali: nessuna operazione BUY/SELL inventata',!/\bBUY\b|\bSELL\b/.test(inst),inst.replace(/\n/g,' | ').slice(0,160));
    ok('flussi istituzionali: dato reale COT oppure motivo di indisponibilità',inst.includes('CFTC')||inst.includes('COT non disponibile'));
    const ov=await pg.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+1);ok('nessun overflow orizzontale su telefono',!ov);
    await pg.screenshot({path:path.join(os.tmpdir(),'sess_on2.png'),fullPage:true});
  }catch(e){ok('ECCEZIONE',false,String(e).slice(0,300));}
  const real=errs.filter(e=>!/status of 40[0149]/.test(e));ok('nessun errore in console/pagina',real.length===0,real.slice(0,4).join(' | '));
  for(const r of results)console.log(r.join(' | '));
  cleanup();await b.close();srv.close();process.exit(0);
});
process.on('uncaughtException',e=>{console.log('uncaught',String(e).slice(0,200));process.exit(0)});
