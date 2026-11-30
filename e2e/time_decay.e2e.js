// E2E Time-Decay: segnali in attesa/scaduti/invalidati/liquidità consumata, pannello LIVE, storico, impostazioni.
const http=require('http'),fs=require('fs'),net=require('net'),path=require('path'),cp=require('child_process'),os=require('os');
const root=path.join(__dirname,'..','web');const MIME={'.js':'text/javascript','.css':'text/css','.html':'text/html'};
const srv=http.createServer((req,res)=>{
  if(req.url.startsWith('/api/')){const p=http.request({host:'localhost',port:8000,path:req.url.slice(4),method:req.method,headers:req.headers},r=>{res.writeHead(r.statusCode,r.headers);r.pipe(res)});req.on('error',()=>{});p.on('error',()=>res.end());req.pipe(p);}
  else{const f=req.url==='/'?'index.html':req.url.slice(1).split('?')[0];try{res.writeHead(200,{'content-type':MIME[path.extname(f)]||'text/plain'});res.end(fs.readFileSync(path.join(root,f)))}catch(e){res.writeHead(404);res.end()}}
});
srv.on('upgrade',(req,sock,head)=>{const up=net.connect(8000,'localhost',()=>{up.write(`${req.method} ${req.url.slice(4)} HTTP/1.1\r\n`+Object.entries(req.headers).map(([k,v])=>`${k}: ${v}`).join('\r\n')+'\r\n\r\n');up.write(head);sock.pipe(up);up.pipe(sock)});sock.on('error',()=>{});up.on('error',()=>{})});
const DB='postgresql://davicash:davicash@localhost/davicash';
const psql=sql=>cp.execFileSync('psql',[DB,'-q','-At','-c',sql]).toString().trim();
const q=s=>"'"+String(s).replace(/'/g,"''")+"'";
const now=Date.now(),iso=ms=>new Date(ms).toISOString();
function seedSignal(i,{dir,status,tf='M15',entry,tp1,sl,result,filled=false,ageMin}){
  const created=iso(now-ageMin*60e3),fp='e2e-decay-'+i;
  const plan={direction:dir,tf,entry,entry_type:'limit',sl,targets:[{price:tp1,source:'test',r:1.5}],liquidity_ref:null};
  psql(`insert into signals(symbol,timeframe,direction,status,score,level,bar_ts,created_ts,valid_until,entry,entry_type,sl,tp1,tp2,tp3,lots,risk_amount,risk_pct,mode,strategy_version,fingerprint,explanation,families,confs,plan,decision,result,params_snapshot,filled)
   values('XAU_USD',${q(tf)},${q(dir)},${q(status)},78,'interesting',${q(created)},${q(created)},${q(iso(now+3600e3))},${entry},'limit',${sl},${tp1},${tp1+3},${tp1+6},0.1,50,0.5,'paper','strategy-2',${q(fp)},${q(JSON.stringify(['conferma di prova']))}::jsonb,'[]'::jsonb,'{}'::jsonb,${q(JSON.stringify(plan))}::jsonb,'{}'::jsonb,${q(JSON.stringify(result))}::jsonb,'{}'::jsonb,${filled})`);
  return psql(`select id from signals where fingerprint=${q(fp)}`);
}
function ev(id,type,ms,note=''){psql(`insert into signal_events(signal_id,ts,type,price,lots,note) values(${id},${q(iso(ms))},${q(type)},null,0,${q(note)})`)}
const cleanup=()=>{psql("delete from signal_events where signal_id in (select id from signals where fingerprint like 'e2e-decay-%')");psql("delete from signals where fingerprint like 'e2e-decay-%'");};
const results=[];const ok=(n,c,d='')=>results.push([c?'OK  ':'FAIL',n,d]);
srv.listen(8084,async()=>{
  cleanup();
  const pend=seedSignal(1,{dir:'BUY',status:'pending',entry:2006.24,tp1:2011.07,sl:2004.25,ageMin:30,result:{decay:{tf_minutes:15,max_bars:8,elapsed_bars:2,remaining_bars:6,minutes_into_candle:1,time_left_min:89}}});
  const exp=seedSignal(2,{dir:'SELL',status:'expired',entry:2060,tp1:2055,sl:2063,ageMin:400,result:{decay:{reason_code:'limit_expired',reason:'scaduto: 8 candele M15 senza ingresso'}}});
  ev(exp,'created',now-400*60e3,'limit SELL');ev(exp,'expired',now-280*60e3,'scaduto: 8 candele M15 senza ingresso');
  seedSignal(3,{dir:'BUY',status:'invalidated',entry:2000,tp1:2005,sl:1997,ageMin:200,result:{decay:{reason_code:'tp1_before_entry',reason:'TP1 2005.00 raggiunto senza ingresso'}}});
  seedSignal(4,{dir:'SELL',status:'liquidity_consumed',entry:2070,tp1:2064,sl:2073,ageMin:150,result:{decay:{reason_code:'liquidity_consumed',reason:'liquidità consumata: raggiunto 2064.50 (Equal Lows) senza ingresso'}}});
  const {chromium}=require('playwright');const b=await chromium.launch();
  const ctx=await b.newContext({viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true});
  const pg=await ctx.newPage();const errs=[];
  pg.on('pageerror',e=>errs.push('pageerror: '+e));pg.on('console',m=>{if(m.type()==='error')errs.push('console: '+m.text())});pg.on('dialog',d=>d.accept());
  const wait=ms=>pg.waitForTimeout(ms),txt=()=>pg.innerText('#page'),toast=()=>pg.innerText('#toast');
  try{
    await pg.goto('http://localhost:8084/#live');await wait(3000);
    const panel=await pg.innerText('#decay-list');
    ok('LIVE: segnale IN ATTESA con candele trascorse/rimanenti',panel.includes('IN ATTESA')&&/trascorse 2/.test(panel)&&/rimanenti 6/.test(panel),panel.replace(/\n/g,' | ').slice(0,160));
    ok('LIVE: orario di generazione, prezzo di ingresso, tempo residuo',panel.includes('Generato')&&panel.includes('2006,24')&&/scade tra ≈1 h 29 min/.test(panel));
    ok('LIVE: motivo di annullamento per SCADUTO / INVALIDATO / LIQUIDITÀ CONSUMATA',panel.includes('SCADUTO')&&panel.includes('INVALIDATO')&&panel.includes('LIQUIDITÀ CONSUMATA')&&panel.includes('8 candele M15 senza ingresso')&&panel.includes('TP1 2005.00 raggiunto senza ingresso')&&panel.includes('Equal Lows'));
    await pg.screenshot({path:path.join(os.tmpdir(),'decay_live.png'),fullPage:true});
    await pg.goto('http://localhost:8084/#signals');await wait(1800);
    await pg.click('.chip:has-text("Invalidati")');await wait(900);
    let t=await txt();ok('segnali: filtro Invalidati mostra stato e motivo',t.includes('INVALIDATO')&&t.includes('Motivo: TP1'),t.replace(/\n/g,' ').slice(0,100));
    await pg.click('.chip:has-text("Liquidità consumata")');await wait(900);t=await txt();ok('segnali: filtro Liquidità consumata',t.includes('LIQUIDITÀ CONSUMATA')&&t.includes('Equal Lows'));
    await pg.click('.chip:has-text("Scaduti")');await wait(900);
    await pg.click('.card.sig button:has-text("Dettagli")');await wait(900);t=await txt();
    ok('storico: ogni variazione di stato è etichettata (Generato · IN ATTESA, SCADUTO)',t.includes('Generato · IN ATTESA')&&/SCADUTO/.test(t.split('Cronologia')[1]||''),(t.split('Cronologia')[1]||'').replace(/\n/g,' ').slice(0,120));
    await pg.click('.chip:has-text("Attivi")');await wait(900);t=await txt();
    ok('segnali attivi: il segnale in attesa mostra il Time-Decay e non gli ended',t.includes('IN ATTESA')&&t.includes('Candele M15 trascorse 2')&&!t.includes('LIQUIDITÀ CONSUMATA'));
    await pg.goto('http://localhost:8084/#settings');await wait(2200);
    t=await txt();ok('impostazioni: scheda Time-Decay presente',t.includes('Time-Decay dei segnali in attesa')&&t.includes('Non tocca mai le operazioni già aperte'));
    await pg.fill('#d-bars','0');await pg.click('button:has-text("Salva Time-Decay")');await wait(900);ok('impostazioni: 0 candele rifiutato',(await toast()).toLowerCase().includes('finestre')||(await toast()).toLowerCase().includes('candele'),await toast());
    await pg.fill('#d-bars','300');await pg.click('button:has-text("Salva Time-Decay")');await wait(900);ok('impostazioni: 300 candele rifiutato',(await toast()).includes('200'),await toast());
    await pg.fill('#d-bars','4');await pg.uncheck('#d-tp1');await pg.click('button:has-text("Salva Time-Decay")');await wait(1000);ok('impostazioni: salva',(await toast()).includes('Salvato'),await toast());
    const S=await (await fetch('http://localhost:8000/settings')).json();
    ok('impostazioni: valori persistiti dal backend',S.strategy.validity_bars===4&&S.decay.tp1_before_entry===false&&S.decay.liquidity_check===true,JSON.stringify([S.strategy.validity_bars,S.decay]));
    await pg.reload();await wait(2000);ok('impostazioni: dopo il ricaricamento i valori restano',(await pg.inputValue('#d-bars'))==='4'&&!(await pg.isChecked('#d-tp1')));
    await pg.screenshot({path:path.join(os.tmpdir(),'decay_settings.png'),fullPage:true});
    await fetch('http://localhost:8000/settings/strategy',{method:'PUT',headers:{'content-type':'application/json'},body:JSON.stringify({validity_bars:8})});
    await fetch('http://localhost:8000/settings/decay',{method:'PUT',headers:{'content-type':'application/json'},body:JSON.stringify({tp1_before_entry:true,liquidity_check:true})});
    const ov=await pg.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+1);ok('nessun overflow orizzontale su telefono',!ov);
  }catch(e){ok('ECCEZIONE',false,String(e).slice(0,300));}
  const real=errs.filter(e=>!/status of 40[0149]/.test(e));ok('nessun errore in console/pagina',real.length===0,real.slice(0,4).join(' | '));
  for(const r of results)console.log(r.join(' | '));
  cleanup();await b.close();srv.close();process.exit(0);
});
process.on('uncaughtException',e=>{console.log('uncaught',String(e).slice(0,200));process.exit(0)});
