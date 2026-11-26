import json, time, urllib.parse
import httpx
B="http://localhost:8000"; c=httpx.Client(base_url=B,timeout=60)
out={}
def get(path):
    r=c.get(path); 
    if r.status_code!=200: print("SKIP",r.status_code,path); return
    out[path]=r.json()
# notizie reali + backtest sui dati sintetici (motore vero)
print("news refresh:", c.post("/news/refresh").json())
from datetime import datetime, timedelta, UTC
now=datetime.now(UTC); st=(now-timedelta(minutes=3000)).isoformat(); en=now.isoformat()
c.put("/settings/strategy",json={"signal_tfs":["M15"]})
r=c.post("/backtests",json={"period":"custom","tf":"M5","start":st,"end":en,"label":"DEMO · dati sintetici"}); print("backtest:",r.json())
for _ in range(240):
    j=c.get(f"/backtests/{r.json()['id']}").json()
    if j["status"]!="running": break
    time.sleep(0.5)
print("backtest esito:",j["status"],j.get("error"),j.get("decisions"))
for p in ["/summary","/signals?limit=100","/signals?limit=100&status=active","/signals?limit=100&status=closed_tp3","/signals?limit=100&status=closed_sl","/signals?limit=100&status=cancelled","/signals?limit=100&status=expired",
          "/journal?limit=200","/settings","/system/status","/backtests","/learning/proposals","/analysis/snapshot","/news/upcoming?hours=96","/flow/cot?weeks=52","/flow/profile?hours=24",
          f"/backtests/{r.json()['id']}","/notifications?limit=50"]: get(p)
for x in out['/signals?limit=100']['signals']: get(f"/signals/{x['id']}")
for d in (30,90,365):
    get(f"/stats?days={d}")
    for tf in ("M5","M15","H1","H4"): get(f"/stats?days={d}&timeframe={tf}")
for tf in ("M1","M5","M15","H1","H4","D1"):
    for lim in (150,300): get(f"/analysis/smc/chart?timeframe={tf}&limit={lim}")
    get(f"/analysis/events?category=flow&timeframe={tf}&limit=30"); get(f"/flow/overview?timeframe={tf}&bars=150")
json.dump({"build_now":now.isoformat(),"responses":out},open("/tmp/demo-data.json","w"),ensure_ascii=False)
import os; print("risposte:",len(out),"dimensione KB:",os.path.getsize("/tmp/demo-data.json")//1024)
