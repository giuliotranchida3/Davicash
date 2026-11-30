const http=require('http'),fs=require('fs'),net=require('net'),path=require('path'),cp=require('child_process');
const root='/home/user/davicash/web';const MIME={'.js':'text/javascript','.css':'text/css','.html':'text/html'};
const srv=http.createServer((req,res)=>{
  if(req.url.startsWith('/api/')){const p=http.request({host:'localhost',port:8000,path:req.url.slice(4),method:req.method,headers:req.headers},r=>{res.writeHead(r.statusCode,r.headers);r.pipe(res)});req.on('error',()=>{});p.on('error',()=>res.end());req.pipe(p);}
  else{const f=req.url==='/'?'index.html':req.url.slice(1).split('?')[0];try{res.writeHead(200,{'content-type':MIME[path.extname(f)]||'text/plain'});res.end(fs.readFileSync(path.join(root,f)))}catch(e){res.writeHead(404);res.end()}}
});
srv.on('upgrade',(req,sock,head)=>{const up=net.connect(8000,'localhost',()=>{up.write(`${req.method} ${req.url.slice(4)} HTTP/1.1\r\n`+Object.entries(req.headers).map(([k,v])=>`${k}: ${v}`).join('\r\n')+'\r\n\r\n');up.write(head);sock.pipe(up);up.pipe(sock)});sock.on('error',()=>{});up.on('error',()=>{})});
const psql=sql=>cp.execFileSync('psql',['postgresql://davicash:davicash@localhost/davicash','-q','-c',sql]);
const v=x=>({usd:x,points:x*100,pips:x*10});
const seed=(spread)=>{const d={provider:'oanda',symbol:'XAU_USD',poll_interval_s:2,status:{connection:'connected',market_open:true,freshness:'fresh',data_age_s:1,consecutive_failures:0,last_error:null},tick:{bid:'2050.10',ask:'2050.40',mid:'2050.25',kind:'bid_ask',received_at:new Date().toISOString()},spread};
  psql(`insert into system_heartbeat(component,status,detail) values ('feed','fresh','${JSON.stringify(d).replace(/'/g,"''")}') on conflict (component) do update set status='fresh',detail=excluded.detail,updated_at=now()`)};
const now=new Date().toISOString();
const NORMAL={state:'normal',label:'NORMALE',reason:null,source:'oanda',convention:'1 punto = 0.01 USD · 1 pip = 0.10 USD',window_min:30,current:v(0.3),average:v(0.31),median:v(0.3),session_max:v(0.62),change:v(0.02),ratio_vs_median:1.0,widening:false,samples:40,last_update:now};
const DOWN={state:'unavailable',label:'FEED NON DISPONIBILE',reason:'timeout verso il provider',source:'oanda',convention:'1 punto = 0.01 USD · 1 pip = 0.10 USD',current:null,last_update:new Date(Date.now()-300e3).toISOString(),last_known:v(0.3),last_known_age_s:300};
const results=[];const ok=(n,c,d='')=>results.push([c?'OK  ':'FAIL',n,d]);
srv.listen(8083,async()=>{
  const {chromium}=require('playwright');const b=await chromium.launch();
  const ctx=await b.newContext({viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true});
  const pg=await ctx.newPage();const errs=[];
  pg.on('pageerror',e=>errs.push('pageerror: '+e));pg.on('console',m=>{if(m.type()==='error')errs.push('console: '+m.text())});
  const wait=ms=>pg.waitForTimeout(ms);const tile=()=>pg.innerText('.spread-tile');
  try{
    seed(NORMAL);await pg.goto('http://localhost:8083/');await wait(2500);
    let t=await tile();ok('riquadro spread presente con stato NORMALE',t.includes('NORMALE'),t.replace(/\n/g,' | ').slice(0,90));
    ok('mostra valore attuale 0.30, punti e pip',t.includes('0.30')&&t.includes('30 punti')&&t.includes('3.0 pip'));
    ok('mostra medio, mediana, massimo, variazione',t.includes('Medio')&&t.includes('Mediana')&&t.includes('Massimo')&&t.includes('Variazione'));
    ok('dichiara la fonte e la convenzione',t.includes('Fonte: oanda')&&t.includes('1 pip = 0.10 USD'));
    await pg.screenshot({path:require('os').tmpdir()+'/spread_ok.png',fullPage:true});
    seed({...NORMAL,state:'critical',label:'CRITICO',current:v(1.1),ratio_vs_median:3.7,widening:true,change:v(0.8)});await wait(6500);
    t=await tile();ok('stato CRITICO e allargamento improvviso mostrati',t.includes('CRITICO')&&t.includes('ALLARGAMENTO IMPROVVISO'),t.replace(/\n/g,' | ').slice(0,80));
    seed(DOWN);await wait(6500);t=await tile();
    ok('feed non disponibile: dichiarato',t.includes('FEED NON DISPONIBILE')&&t.includes('timeout verso il provider'));
    ok('feed non disponibile: nessun valore vecchio come attuale',!/\b0\.30\b(?!.*NON attuale)/.test(t.split('Ultimo valore noto')[0]));
    ok('feed non disponibile: ultimo aggiornamento e ultimo valore noto etichettato',t.includes('Ultimo aggiornamento ricevuto')&&t.includes('NON attuale'));
    await pg.screenshot({path:require('os').tmpdir()+'/spread_down.png',fullPage:true});
    const ov=await pg.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+1);ok('nessun overflow orizzontale su telefono',!ov);
    const top=await pg.innerText('#page .grid.c2 .card');
    ok('riquadro prezzo: nessuna scritta "null"',!top.includes('null'),top.replace(/\n/g,' | ').slice(0,120));
    ok('riquadro prezzo: spread n/d quando il feed non è disponibile (non il vecchio 0,30)',/Spread\s*n\/d/.test(top),top.replace(/\n/g,' | ').slice(0,140));
    seed(null);
  }catch(e){ok('ECCEZIONE',false,String(e).slice(0,300));}
  const real=errs.filter(e=>!/status of 40[149]/.test(e));ok('nessun errore in console/pagina',real.length===0,real.slice(0,4).join(' | '));
  for(const r of results)console.log(r.join(' | '));
  psql("delete from system_heartbeat where component='feed'");
  await b.close();srv.close();process.exit(0);
});
process.on('uncaughtException',e=>{console.log('uncaught',String(e).slice(0,200));process.exit(0)});
