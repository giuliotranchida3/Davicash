// E2E Fibonacci: disegno a due punti (mouse e tocco), livelli, spostamento, modifica ancoraggi, più strumenti, eliminazione, persistenza.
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
function seed(){ // candele SINTETICHE di test, quasi piatte intorno a 2000 con un picco e un minimo noti
  for(const [tf,step] of [['M5',5],['M15',15]]){
    psql(`insert into candles(symbol,timeframe,ts_open,open,high,low,close,volume,n_source,complete,source)
      select '${SYM}','${tf}',t, 2000+(extract(epoch from t)::bigint/60/${step} % 7)/10.0, 2000.3+(extract(epoch from t)::bigint/60/${step} % 7)/10.0, 1999.7+(extract(epoch from t)::bigint/60/${step} % 7)/10.0, 2000.1+(extract(epoch from t)::bigint/60/${step} % 7)/10.0, 1, ${step}, true, 'e2e-fib'
      from generate_series(timestamptz '2026-01-12 00:00+00', timestamptz '2026-01-14 12:00+00', interval '${step} minutes') t on conflict do nothing`);
    psql(`update candles set high=2050 where symbol='${SYM}' and timeframe='${tf}' and ts_open='2026-01-13 10:00+00'`);
    psql(`update candles set low=1950 where symbol='${SYM}' and timeframe='${tf}' and ts_open='2026-01-13 12:00+00'`);
  }
}
const cleanup=()=>psql(`delete from candles where source='e2e-fib'`);
const results=[];const ok=(n,c,d='')=>results.push([c?'OK  ':'FAIL',n,d]);
const near=(a,b,e=1e-6)=>Math.abs(a-b)<=e;
srv.listen(8087,async()=>{
  cleanup();seed();
  const {chromium}=require('playwright');const b=await chromium.launch();
  const ctx=await b.newContext({viewport:{width:390,height:844},deviceScaleFactor:2,isMobile:true,hasTouch:true});
  const pg=await ctx.newPage();const errs=[];
  pg.on('pageerror',e=>errs.push('pageerror: '+e));pg.on('console',m=>{if(m.type()==='error')errs.push('console: '+m.text())});pg.on('dialog',d=>d.accept());
  const wait=ms=>pg.waitForTimeout(ms);
  const F=()=>pg.evaluate(()=>({list:SMCChart.fib.list(),sel:SMCChart.fib.selected(),mode:SMCChart.fib.mode(),count:SMCChart.fib.count(),ta:document.getElementById('chart').style.touchAction}));
  const V=()=>pg.evaluate(()=>SMCChart.fib.view());
  const hash=()=>pg.evaluate(()=>{const c=document.getElementById('chart'),d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;let h=0;for(let i=0;i<d.length;i+=4*7)h=(h*31+d[i]+d[i+1]*3+d[i+2]*7+d[i+3])|0;return h});
  const goLive=(tf='M15')=>pg.evaluate(t=>DC.go('live',{tf:t,until:'2026-01-14T12:00:00Z'}),tf);
  const at=async(fx,fy)=>{const el=await pg.$('#chart');await el.scrollIntoViewIfNeeded();const bb=await el.boundingBox(),v=await V();return {x:bb.x+v.ml+fx*v.pw,y:bb.y+v.mt+fy*v.ph,bb,v}};
  const priceAt=(P)=>P.v.mx-((P.y-P.bb.y)-P.v.mt)/P.v.ph*(P.v.mx-P.v.mn);
  const px=async(p)=>{const el=await pg.$('#chart'),bb=await el.boundingBox(),v=await V();return {x:bb.x+v.ml+0,y:bb.y+v.mt+(v.mx-p)/(v.mx-v.mn)*v.ph,bb,v}};
  const colorNear=(rgb,t,tol=70)=>Math.hypot(rgb[0]-t[0],rgb[1]-t[1],rgb[2]-t[2])<=tol;
  const sample=(x,y)=>pg.evaluate(([x,y])=>{const c=document.getElementById('chart'),dpr=c.width/c.clientWidth,r=c.getBoundingClientRect(),ctx=c.getContext('2d');const out=[];for(let dy=-2;dy<=2;dy++)for(let dx=-9;dx<=9;dx+=1){const d=ctx.getImageData(Math.round((x-r.left+dx)*dpr),Math.round((y-r.top+dy)*dpr),1,1).data;out.push([d[0],d[1],d[2],d[3]])}return out},[x,y]);
  const bar=()=>pg.innerText('#fib-bar').catch(()=>'');
  try{
    await pg.goto('http://localhost:8087/#dashboard');await wait(1500);
    await pg.evaluate(()=>{try{localStorage.removeItem('dc_fibs')}catch(e){}});
    await goLive();await wait(2800);
    const base=await hash();
    ok('pulsante Fib presente, barra nascosta, nessuno strumento',(await pg.innerText('#btn-fib'))==='Fib'&&await pg.$eval('#fib-bar',e=>e.hidden)&&(await F()).count===0);
    // --- 1) attivazione e disegno (mouse): primo punto, secondo punto ---
    await pg.click('#btn-fib');await wait(200);
    let s=await F();ok('click su Fib: modalità disegno attiva con istruzioni',s.mode==='draw1'&&(await pg.innerText('#btn-fib')).includes('1° punto')&&(await bar()).includes('PRIMO punto'));
    const A=await at(0.30,0.25);await pg.mouse.click(A.x,A.y);await wait(200);
    s=await F();ok('primo punto selezionato: attesa del secondo',s.mode==='draw2'&&s.count===1&&(await bar()).includes('SECONDO'));
    const B=await at(0.72,0.78);await pg.mouse.move(B.x-60,B.y-40,{steps:3});await wait(80);
    const mid=await F();ok('anteprima: il secondo punto segue il puntatore prima del click',mid.list[0].b.t!==mid.list[0].a.t);
    await pg.mouse.move(B.x,B.y,{steps:3});await pg.mouse.click(B.x,B.y);await wait(250);
    s=await F();const f1=s.list[0];
    ok('secondo punto: strumento creato, selezionato, fine modalità disegno',s.mode==='idle'&&s.count===1&&s.sel===f1.id&&(await pg.innerText('#btn-fib'))==='Fib ✓');
    ok('ancoraggi coerenti con i punti cliccati (prezzo dal pixel)',near(f1.a.p,priceAt(A),0.02)&&near(f1.b.p,priceAt(B),0.02)&&f1.a.t<f1.b.t,JSON.stringify([f1.a.p.toFixed(2),priceAt(A).toFixed(2),f1.b.p.toFixed(2),priceAt(B).toFixed(2)]));
    // --- 2) livelli: 9, con percentuale, prezzo e colore; formula indipendente + colore reale dei pixel ---
    const Ls=f1.levels;ok('9 livelli: 0, 0.236, 0.382, 0.5, 0.618, 0.786, 1, 1.272, 1.618',JSON.stringify(Ls.map(l=>l.r))===JSON.stringify([0,0.236,0.382,0.5,0.618,0.786,1,1.272,1.618]));
    ok('prezzi dei livelli = P2 − (P2−P1)×r (calcolo indipendente)',Ls.every(l=>near(l.price,f1.b.p-(f1.b.p-f1.a.p)*l.r,1e-9)));
    ok('livello 0 = secondo punto, livello 1 = primo punto',near(Ls[0].price,f1.b.p)&&near(Ls[6].price,f1.a.p));
    const midX=(await pg.evaluate(()=>0),(A.x+B.x)/2);let colorsOk=[];
    for(const [r,rgb] of [[0.236,[239,68,68]],[0.382,[245,158,11]],[0.5,[34,197,94]],[0.618,[20,184,166]],[0.786,[59,130,246]],[1.272,[168,85,247]],[1.618,[236,72,153]]]){
      const L=Ls.find(l=>l.r===r),P=await px(L.price);const inside=P.y>P.bb.y+P.v.mt&&P.y<P.bb.y+P.v.mt+P.v.ph;
      if(!inside){colorsOk.push(r+':fuori');continue}
      const px_=await sample(midX,P.y);colorsOk.push(r+':'+(px_.some(c=>colorNear(c,rgb))?'ok':'NO'));
    }
    ok('ogni livello è disegnato con il proprio colore (pixel reali del canvas)',colorsOk.filter(x=>x.endsWith('NO')).length===0&&colorsOk.filter(x=>x.endsWith('ok')).length>=5,colorsOk.join(' '));
    await pg.screenshot({path:path.join(os.tmpdir(),'fib_1.png'),fullPage:true});
    // --- 3) spostamento del corpo ---
    const L50=await px(Ls.find(l=>l.r===0.5).price),mx0=midX,my0=L50.y;
    await pg.mouse.move(mx0,my0);await pg.mouse.down();await pg.mouse.move(mx0+30,my0+22,{steps:6});await pg.mouse.up();await wait(200);
    s=await F();const f2=s.list[0];
    ok('spostamento: entrambi gli ancoraggi si muovono, la forma resta identica',f2.a.t!==f1.a.t&&f2.b.t!==f1.b.t&&near(f2.a.p-f2.b.p,f1.a.p-f1.b.p,1e-6)&&near(f2.b.t-f2.a.t,f1.b.t-f1.a.t,1),`Δp=${(f2.a.p-f1.a.p).toFixed(2)} Δt=${(f2.a.t-f1.a.t)/60000}min`);
    ok('spostamento verso destra e verso il basso',f2.a.t>f1.a.t&&f2.a.p<f1.a.p);
    // --- 4) modifica di un solo ancoraggio (allunga/restringe): trascino il punto 1 nella sua posizione ESATTA ---
    const cvBox=async()=>{const el=await pg.$('#chart');await el.scrollIntoViewIfNeeded();return el.boundingBox()};
    let cb=await cvBox(),pxs=await pg.evaluate(id=>SMCChart.fib.px(id),f2.id);
    await pg.mouse.move(cb.x+pxs.a.x,cb.y+pxs.a.y);await pg.mouse.down();await pg.mouse.move(cb.x+pxs.a.x-45,cb.y+pxs.a.y-35,{steps:6});await pg.mouse.up();await wait(200);
    s=await F();const f3=s.list[0];
    ok('modifica del solo punto 1: il punto 2 resta fermo',near(f3.b.p,f2.b.p,1e-9)&&near(f3.b.t,f2.b.t,1),`b: ${f2.b.p.toFixed(3)}→${f3.b.p.toFixed(3)}`);
    ok('il punto 1 va dove l\'ho trascinato (prezzo dal pixel) e lo strumento si allunga',f3.a.t<f2.a.t&&f3.a.p>f2.a.p&&near(f3.a.p,f2.a.p+35/(await V()).ph*((await V()).mx-(await V()).mn),0.05),`a: ${f2.a.p.toFixed(2)}→${f3.a.p.toFixed(2)}`);
    ok('i livelli seguono: il range ora è maggiore',Math.abs(f3.a.p-f3.b.p)>Math.abs(f2.a.p-f2.b.p)&&f3.levels.every(l=>near(l.price,f3.b.p-(f3.b.p-f3.a.p)*l.r,1e-9)));
    // il secondo punto si può modificare da solo: restringe
    pxs=await pg.evaluate(id=>SMCChart.fib.px(id),f3.id);
    await pg.mouse.move(cb.x+pxs.b.x,cb.y+pxs.b.y);await pg.mouse.down();await pg.mouse.move(cb.x+pxs.b.x-20,cb.y+pxs.b.y-60,{steps:6});await pg.mouse.up();await wait(200);
    s=await F();const f3b=s.list[0];
    ok('modifica del solo punto 2: il punto 1 resta fermo e lo strumento si restringe',near(f3b.a.p,f3.a.p,1e-9)&&near(f3b.a.t,f3.a.t,1)&&Math.abs(f3b.a.p-f3b.b.p)<Math.abs(f3.a.p-f3.b.p));
    // --- 5) persistenza ---
    await pg.reload();await wait(1500);await goLive();await wait(2800);
    s=await F();ok('persistenza: dopo il ricaricamento lo strumento è identico',s.count===1&&near(s.list[0].a.p,f3b.a.p,1e-9)&&near(s.list[0].b.t,f3b.b.t,1));
    // --- 6) selezione con il tocco, disattivare con il pulsante, poi secondo strumento con il TOCCO ---
    cb=await cvBox();pxs=await pg.evaluate(id=>SMCChart.fib.px(id),f3b.id);
    const lv=f3b.levels.find(l=>l.r===0.5),lvY=(await px(lv.price)).y,midXs=cb.x+(pxs.a.x+pxs.b.x)/2;
    ok('dopo il ricaricamento nessuno strumento è selezionato',(await F()).sel===null);
    await pg.touchscreen.tap(midXs,lvY);await wait(200);s=await F();
    ok('un tocco sullo strumento lo seleziona (barra con Elimina/Deseleziona)',s.sel===f3b.id&&(await bar()).includes('Elimina')&&(await bar()).includes('Deseleziona'));
    ok('selezionato: il grafico non scorre sotto il dito (touch-action: none)',s.ta==='none');
    await pg.click('#btn-fib');await wait(150);s=await F();
    ok('Fib con strumento selezionato: lo deseleziona (senza eliminarlo)',s.sel===null&&s.count===1&&s.mode==='idle');
    await pg.click('#btn-fib');await wait(150);ok('Fib senza selezione: nuova modalità disegno (più strumenti)',(await F()).mode==='draw1');
    const T1=await at(0.15,0.55),T2=await at(0.50,0.90);
    await pg.touchscreen.tap(T1.x,T1.y);await wait(200);await pg.touchscreen.tap(T2.x,T2.y);await wait(300);
    s=await F();ok('disegno con il tocco (tap, tap): secondo strumento creato',s.count===2&&s.mode==='idle'&&s.sel===s.list[1].id,'count='+s.count);
    // --- 7) eliminazione: selezionato, tutti, tasti, annulla ---
    await pg.click('#fib-bar button:has-text("Elimina"):not(:has-text("tutti"))');await wait(200);s=await F();
    ok('Elimina: rimuove solo lo strumento selezionato',s.count===1&&s.list[0].id===f3b.id);
    await pg.click('#btn-fib');await wait(100);await pg.keyboard.press('Escape');await wait(150);s=await F();
    ok('Esc annulla il disegno senza lasciare residui',s.mode==='idle'&&s.count===1);
    const onFib=await px(f3.levels[3].price);const cx=(onFib.x+(await at(0.5,0.5)).x)/2;
    await pg.mouse.click(cx,(await px((await F()).list[0].levels[0].price)).y+5);await wait(150);
    if((await F()).sel===null){const q=await at(0.5,0.5);await pg.mouse.click(q.x,q.y)}
    await pg.keyboard.press('Delete');await wait(200);s=await F();
    ok('tasto Canc elimina lo strumento selezionato',s.count===0,'count='+s.count);
    // ridisegna per provare "Elimina tutti" e che il grafico torni integro
    for(const [p1,p2] of [[[0.2,0.3],[0.5,0.7]],[[0.55,0.2],[0.85,0.6]]]){await pg.click('#btn-fib');const a1=await at(...p1);await pg.mouse.click(a1.x,a1.y);const a2=await at(...p2);await pg.mouse.click(a2.x,a2.y);await wait(150);await pg.click('#btn-fib');await wait(100);}
    s=await F();ok('due strumenti sul grafico, entrambi indipendenti',s.count>=2&&s.list[0].id!==s.list[1].id);
    // indipendenza dagli indicatori automatici: attivare/disattivare strati e sessioni non tocca gli strumenti
    const before=JSON.stringify((await F()).list.map(f=>[f.a,f.b]));
    await pg.uncheck('#layers input[data-l="fvg"]');await pg.check('#layers input[data-l="fvg"]');await pg.click('#btn-sess');await wait(1500);await pg.click('#btn-sess');await wait(500);
    ok('indicatori automatici e sessioni non modificano né rimuovono i Fibonacci',JSON.stringify((await F()).list.map(f=>[f.a,f.b]))===before);
    await pg.click('#fib-bar button:has-text("Elimina tutti")');await wait(250);s=await F();
    ok('Elimina tutti: nessuno strumento e barra nascosta',s.count===0&&await pg.$eval('#fib-bar',e=>e.hidden));
    ok('dopo l\'eliminazione il grafico è identico a quello originale (nessun residuo)',(await hash())===base);
    await pg.reload();await wait(1500);await goLive();await wait(2500);ok('persistenza dell\'eliminazione: dopo il ricaricamento resta vuoto',(await F()).count===0);
    // dati salvati corrotti: ignorati, nessun errore
    await pg.evaluate(()=>{localStorage.setItem('dc_fibs','{"x":<<<')});await pg.reload();await wait(1500);await goLive();await wait(2500);ok('dati salvati corrotti: ignorati, grafico regolare',(await F()).count===0&&(await hash())===base);
    const ov=await pg.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+1);ok('nessun overflow orizzontale su telefono',!ov);
  }catch(e){ok('ECCEZIONE',false,String(e).slice(0,300));}
  const real=errs.filter(e=>!/status of 40[0149]/.test(e));ok('nessun errore in console/pagina',real.length===0,real.slice(0,4).join(' | '));
  for(const r of results)console.log(r.join(' | '));
  cleanup();await b.close();srv.close();process.exit(0);
});
process.on('uncaughtException',e=>{console.log('uncaught',String(e).slice(0,200));process.exit(0)});
