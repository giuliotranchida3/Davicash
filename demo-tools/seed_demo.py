import asyncio, json, random
from datetime import datetime, timedelta, UTC
from decimal import Decimal
from sqlalchemy import delete, text
from davicash.core.db import get_sessionmaker, dispose_engine
from davicash.core.config import get_settings
from davicash.data.ingestion import Ingestor
from davicash.data.types import RawCandle
from davicash.data import repository as repo
from davicash.data.cot import CftcProvider
from davicash.data.cot_service import refresh_if_needed
from davicash.analysis.service import AnalysisService
from davicash.trading.service import TradingService
from davicash.models import *
from fakes import FakeProvider
from test_api_trading import sig_vals
async def main():
    sym=get_settings().symbol; sm=get_sessionmaker()
    async with sm() as s:
        await s.execute(text("truncate signal_events, signals, notifications, news_events, backtest_runs, strategy_versions, access_log, smc_zones, analysis_events, analysis_snapshots, system_heartbeat, settings, candles, cot_reports, radar_snapshots, macro_bars, system_events cascade")); await s.commit()
    now=datetime.now(UTC).replace(second=0,microsecond=0); N=9000; start=now-timedelta(minutes=N)
    rng=random.Random(11); p=Decimal("3420"); raw=[]
    for i in range(N-5):
        o=p; drift=0.10 if (i//550)%2==0 else -0.10
        c=o+Decimal(str(round(rng.gauss(0,.9)+drift,2)))
        raw.append(RawCandle(start+timedelta(minutes=i),o,max(o,c)+Decimal(str(round(abs(rng.gauss(0,.5)),2))),min(o,c)-Decimal(str(round(abs(rng.gauss(0,.5)),2))),c,int(max(1,rng.gauss(420,130))*(5 if rng.random()<.03 else 1)))); p=c
    await Ingestor(FakeProvider(raw),sm,sym).ingest(raw,now)
    await AnalysisService(sm,sym).run(now,history=True)
    c=CftcProvider(); await refresh_if_needed(sm,c,now); await c.aclose()
    mid=float(p)
    async with sm() as s:
        await repo.set_heartbeat(s,"feed","fresh",{"provider":"demo","symbol":sym,"poll_interval_s":120,"status":{"connection":"connected","market_open":True,"freshness":"fresh","data_age_s":4,"consecutive_failures":0,"last_error":None},
            "tick":{"ts":now.isoformat(),"bid":None,"ask":None,"mid":str(p),"kind":"last_candle_close","received_at":now.isoformat()}})
        await repo.set_heartbeat(s,"engine","ok",{})
        def px(x): return Decimal(str(round(x,2)))
        s.add(Signal(**{**sig_vals(1,"pending","BUY",tf="M15",created=now-timedelta(minutes=18)),"entry":px(mid-1.2),"sl":px(mid-5.4),"tp1":px(mid+2.6),"tp2":px(mid+6.0),"tp3":px(mid+10.2),"lots":Decimal("0.12"),"risk_amount":Decimal("49.80"),"score":Decimal("86.0"),"level":"high_convergence",
            "explanation":["CHoCH rialzista confermato (+15/15)","Sweep dei minimi con rientro (+12/12)","FVG rialzista in corso (+10/10)","Pressione compratrice con volume tick (+8/8)","Contesto rialzista sui timeframe superiori (+16/16) – H1: trend rialzista, prezzo sopra EMA21; H4: trend rialzista","Prezzo sopra EMA 21 (pendenza concorde) (+8/12)","Spazio 2.9R verso il primo ostacolo (+12/12)"],
            "families":["structure","sweep","fvg","volume","htf","ema","space"],"plan":{"direction":"BUY","tf":"M15","atr":1.6,"targets":[{"r":1.0,"price":mid+2.6},{"r":1.9,"price":mid+6.0},{"r":3.2,"price":mid+10.2}],"invalidation_source":"estremo dello sweep di liquidità"}}))
        s.add(Signal(**{**sig_vals(2,"closed_tp3","SELL",138.4,True,("ema","sweep","structure"),"M15",now-timedelta(hours=7),now-timedelta(hours=5),2.8),"entry":px(mid+14),"sl":px(mid+18),"tp1":px(mid+10),"tp2":px(mid+6),"tp3":px(mid+2),"score":Decimal("81.0"),"explanation":["BOS ribassista (+12/15)","Sweep dei massimi con rientro (+12/12)","Prezzo sotto EMA 21 (+8/12)"]}))
        s.add(Signal(**{**sig_vals(3,"closed_sl","BUY",-49.9,True,("ema","pattern"),"M5",now-timedelta(hours=4),now-timedelta(hours=3,minutes=20),-1.0),"entry":px(mid+3),"sl":px(mid-1),"tp1":px(mid+7),"tp2":px(mid+11),"tp3":px(mid+15),"score":Decimal("72.0"),"explanation":["Bullish engulfing (+10/10)","Prezzo sopra EMA 21 (+8/12)"]}))
        s.add(Signal(**{**sig_vals(4,"cancelled","BUY",None,False,("structure",),"M15",now-timedelta(hours=10)),"score":Decimal("74.0"),"explanation":["BOS rialzista (+12/15)"]}))
        s.add(Signal(**{**sig_vals(5,"expired","SELL",None,False,("fvg","ema"),"M15",now-timedelta(hours=12)),"score":Decimal("71.0"),"explanation":["FVG ribassista vicino (+7/10)","Prezzo sotto EMA 21 (+8/12)"]}))
        await s.commit()
        for sid,evs in {1:[("created",0)],2:[("created",0),("entry",15),("tp1",45),("tp2",70),("tp3",110)],3:[("created",0),("entry",10),("sl",40)],4:[("created",0),("cancelled",60)],5:[("created",0),("expired",120)]}.items():
            row=(await s.execute(text("select id,created_ts from signals order by id"))).all()[sid-1]
            for typ,mins in evs:
                await s.execute(text("insert into signal_events(signal_id,ts,type,price,lots,note) values(:i,:t,:ty,:p,0,'')"),{"i":row[0],"t":row[1]+timedelta(minutes=mins),"ty":typ,"p":mid})
        await s.commit()
    print("seed ok", mid)

async def radar_extras():
    """Radar, Time-Decay, spread, escursioni, snapshot, Walk-Forward e DXY per la demo. SIMULATI come tutto il resto della demo;
    i valori del Radar sono calcolati con le funzioni vere sulle candele sintetiche."""
    import math
    from sqlalchemy import update
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from davicash.analysis.flow.types import FBar
    from davicash.radar.levels import htf_levels, midnight_open_price
    from davicash.radar.snapshot import snapshot_id
    from davicash.radar.volatility import market_regime, vol_regime
    from davicash.trading.stats import TradeRec, summary
    from davicash.trading.walkforward import evaluate_gate
    sym=get_settings().symbol; sm=get_sessionmaker(); now=datetime.now(UTC).replace(second=0,microsecond=0)
    async with sm() as s:
        cs=await repo.get_candles(s,sym,"M15",1500)
        bs=[FBar(c.ts_open,float(c.open),float(c.high),float(c.low),float(c.close),0) for c in cs]
        atr=[1.2+0.5*math.sin(k/25)+0.25*math.sin(k/6) for k in range(len(bs))]
        last=bs[-1]
        view={"asof":now.isoformat(),"evaluated_at":now.isoformat(),"price":last.c,"sessions":{"active":[],"killzone_active":[],"allowed":True,"filter_on":False},
              "vol":vol_regime(atr,len(bs)-1,1000,20,80,95),"regime":market_regime([b.c for b in bs[-81:]]),
              "levels":htf_levels(bs,last.c,atr[-1],midnight_open_price(bs,now)),
              "bias":{"available":True,"direction":"bull","alignment":2/3,"counts":{"bull":2,"bear":0,"neutral":1},"n_available":3,"tfs":[
                  {"tf":"M15","bias":"bull","label":"Rialzista","trend":"bull","ema_side":"bull"},{"tf":"H1","bias":"bull","label":"Rialzista","trend":"bull","ema_side":"bull"},{"tf":"H4","bias":"neutral","label":"Neutro","trend":None,"ema_side":"bull"}]}}
        await s.execute(pg_insert(Setting).values(key="radar:view",value=view).on_conflict_do_update(index_elements=["key"],set_={"value":view}))
        # DXY speculare all'oro (relazione inversa); US10Y non collegato: stato «in attesa» dichiarato
        base=bs[-300].c
        rows=[{"symbol":"DXY","timeframe":"M15","ts_open":b.ts,"open":104-0.04*(b.c-base),"high":104-0.04*(b.c-base),"low":104-0.04*(b.c-base),"close":104-0.04*(b.c-base)+0.01*math.sin(i/3),"source":"demo"} for i,b in enumerate(bs)]
        for i in range(0,len(rows),1000): await s.execute(pg_insert(MacroBar).values(rows[i:i+1000]).on_conflict_do_nothing())
        # spread SIMULATO (la demo non ha un feed bid/ask): fonte dichiarata
        hb=(await s.execute(text("select detail from system_heartbeat where component='feed'"))).scalar_one()
        hb["spread"]={"state":"normal","label":"NORMALE","reason":None,"source":"demo (SIMULATO)","convention":"1 punto = 0.01 USD · 1 pip = 0.10 USD","window_min":30,"rejected_quotes":0,
            "session_basis":"giornata di trading (rollover 17:00 New York)","samples":86,"last_update":now.isoformat(),"ratio_vs_median":1.0,"widening":False,
            "current":{"usd":0.31,"points":31.0,"pips":3.1},"average":{"usd":0.30,"points":30.0,"pips":3.0},"median":{"usd":0.30,"points":30.0,"pips":3.0},"session_max":{"usd":0.58,"points":58.0,"pips":5.8},"session_avg":{"usd":0.31,"points":31.0,"pips":3.1},"change":{"usd":0.01,"points":1.0,"pips":0.1}}
        await s.execute(text("update system_heartbeat set detail=cast(:d as jsonb) where component='feed'"),{"d":json.dumps(hb)})
        await s.execute(pg_insert(SystemHeartbeat).values(component="news",status="ok",detail={"events":3,"source":"forexfactory (faireconomy)","at":now.isoformat()}).on_conflict_do_update(index_elements=["component"],set_={"status":"ok","detail":{"events":3}}))
        # Time-Decay: segnale in attesa con candele trascorse; segnali scaduto/invalidato/liquidità consumata con il motivo
        ids={r[0]:r[1] for r in (await s.execute(text("select row_number() over(order by id), id from signals"))).all()}
        dec1={"decay":{"tf_minutes":15,"max_bars":8,"elapsed_bars":2,"remaining_bars":6,"minutes_into_candle":4,"time_left_min":86,"last_bar_ts":now.isoformat()}}
        await s.execute(text("update signals set result=cast(:r as jsonb) where id=:i"),{"r":json.dumps(dec1),"i":ids[1]})
        await s.execute(text("update signals set result=cast(:r as jsonb) where id=:i"),{"r":json.dumps({"decay":{"reason_code":"limit_expired","reason":"scaduto: 8 candele M15 senza ingresso"}}),"i":ids[5]})
        # escursioni (MAE/MFE) e slippage simulato sulle operazioni chiuse
        for k,(mfe,mae) in {2:(5.6,0.9),3:(0.8,2.1)}.items():
            row=(await s.execute(text("select opened_ts,entry,sl,direction,closed_ts from signals where id=:i"),{"i":ids[k]})).one()
            ent=float(row[1]); ex=ent+(0.12 if row[3]=="BUY" else -0.12)
            ev=[{"ts":row[0].isoformat(),"type":"entry","price":ex,"lots":0.1,"note":""}]
            if k==3: ev.append({"ts":row[4].isoformat(),"type":"sl","price":float(row[2])-0.1,"lots":0.1,"note":""})
            await s.execute(text("update signals set result=cast(:r as jsonb) where id=:i"),{"r":json.dumps({"events":ev,"mfe":mfe,"mae":mae,"risk_dist":abs(ent-float(row[2]))}),"i":ids[k]})
        for n,(st,reason,code,hrs) in enumerate([("invalidated","TP1 raggiunto senza ingresso","tp1_before_entry",14),("liquidity_consumed","liquidità consumata: raggiunto (Equal Highs) senza ingresso","liquidity_consumed",16)]):
            t=now-timedelta(hours=hrs)
            s.add(Signal(**{**sig_vals(6+n,st,"BUY" if n==0 else "SELL",None,False,("structure","fvg"),"M15",t),"score":Decimal("73.0"),"explanation":["Struttura confermata (+13/15)","FVG vicino (+7/10)"],"result":{"decay":{"reason_code":code,"reason":reason}}}))
        await s.commit()
        for st,typ,mins in (("invalidated","invalidated",95),("liquidity_consumed","liquidity_consumed",110)):
            row=(await s.execute(text("select id,created_ts,result from signals where status=:s"),{"s":st})).one()
            for ty,m in (("created",0),(typ,mins)):
                await s.execute(text("insert into signal_events(signal_id,ts,type,price,lots,note) values(:i,:t,:ty,null,0,:n)"),{"i":row[0],"t":row[1]+timedelta(minutes=m),"ty":ty,"n":(row[2] or {}).get("decay",{}).get("reason","") if ty!="created" else "limit"})
        await s.commit()
        # snapshot deterministico
        payload={"strategy_version":"strategy-2","tf":"M15","asof":now.isoformat(),"decision":{"kind":"signal","direction":"BUY","score":72},"radar":{"points":-5,"checks":[{"id":"session","label":"Sessione","status":"penalty","detail":"dopo la Killzone (DEMO)","points":-5.0}]},"view":{"asof":now.isoformat()},"params":{"enabled":True}}
        await s.execute(pg_insert(RadarSnapshot).values(id=snapshot_id(payload),ts=now,kind="signal",payload=payload).on_conflict_do_nothing())
        # Walk-Forward concluso su operazioni sintetiche (criteri calcolati con evaluate_gate)
        folds=[]
        for i in range(3):
            a=now-timedelta(days=90-30*i); mk=lambda k,p,a=a: TradeRec("M15","BUY",p,p/50,a+timedelta(days=k),a+timedelta(days=k,hours=2))
            oos=[mk(21+k,40.0 if k%3 else -50.0) for k in range(5)]; ins=[mk(k,45.0 if k%4 else -50.0) for k in range(8)]
            folds.append({"start":a,"split":a+timedelta(days=20),"end":a+timedelta(days=30),"is":summary(ins,10000),"oos":summary(oos,10000),"is_trades":ins,"oos_trades":oos})
        gate=evaluate_gate(folds,10000); gate["folds"]=[]
        s.add(BacktestRun(status="done",tf="M15",start=now-timedelta(days=90),end=now,label="WF 3 finestre M15 · DEMO",params={"kind":"walkforward"},report=gate,coverage={},decisions={},assumptions=["dati sintetici (DEMO)"],trades=[]))
        await s.commit()
    print("radar extras ok")
async def _all():
    await main()
    await radar_extras()
    await dispose_engine()
asyncio.run(_all())
