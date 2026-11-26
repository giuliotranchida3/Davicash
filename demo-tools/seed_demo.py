import asyncio, random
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
        await s.execute(text("truncate signal_events, signals, notifications, news_events, backtest_runs, strategy_versions, access_log, smc_zones, analysis_events, analysis_snapshots, system_heartbeat, settings, candles, cot_reports cascade")); await s.commit()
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
    await dispose_engine(); print("seed ok", mid)
asyncio.run(main())
