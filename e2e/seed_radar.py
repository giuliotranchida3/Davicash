"""Dati SINTETICI di test per i test del Radar nel browser: candele, valutazione del motore, macro, notizie, operazioni,
snapshot e un Walk-Forward concluso. I valori di Radar sono calcolati con le funzioni vere (radar/*), non scritti a mano.
Uso: python e2e/seed_radar.py seed|clean   (DATABASE_URL = database di sviluppo)"""

import asyncio
import math
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert

from davicash.analysis.flow.types import FBar
from davicash.core.config import get_settings
from davicash.core.db import get_sessionmaker
from davicash.models import BacktestRun, Candle, MacroBar, NewsEventRow, RadarSnapshot, Setting, Signal, SignalEvent, SystemEvent, SystemHeartbeat
from davicash.radar.levels import htf_levels, midnight_open_price
from davicash.radar.snapshot import snapshot_id
from davicash.radar.volatility import market_regime, vol_regime
from davicash.trading.stats import TradeRec, summary
from davicash.trading.walkforward import evaluate_gate

TAG = "e2e-radar"
NOW = datetime.now(UTC).replace(second=0, microsecond=0)
NOW -= timedelta(minutes=NOW.minute % 15)
N = 20 * 96  # 20 giorni di M15


def price(k):
    return 2000 + 12 * math.sin(k / 50) + 4 * math.sin(k / 7)


def bars():
    t0 = NOW - timedelta(minutes=15 * N)
    out = []
    for k in range(N):
        p = price(k)
        out.append(FBar(t0 + timedelta(minutes=15 * k), p, p + 0.8, p - 0.8, p + 0.1 * math.sin(k), 0))
    return out


def macro_series(sign, base, amp):
    t0 = NOW - timedelta(minutes=15 * N)
    return [(t0 + timedelta(minutes=15 * k), base + sign * amp * (price(k) - 2000) / 12 + 0.01 * math.sin(k / 3)) for k in range(N)]


async def clean():
    async with get_sessionmaker()() as s:
        for m in (SignalEvent, Signal, RadarSnapshot, MacroBar, SystemEvent, NewsEventRow, BacktestRun):
            await s.execute(delete(m))
        await s.execute(delete(Candle).where(Candle.symbol == get_settings().symbol))
        await s.execute(delete(Setting).where(Setting.key.in_(["radar:view", "radar", "decay", "risk"])))
        await s.execute(delete(SystemHeartbeat).where(SystemHeartbeat.component.in_(["macro", "news", "feed"])))
        await s.commit()


async def seed():
    await clean()
    sym = get_settings().symbol
    bs = bars()
    async with get_sessionmaker()() as s:
        rows = [{"symbol": sym, "timeframe": "M15", "ts_open": b.ts, "open": b.o, "high": b.h, "low": b.l, "close": b.c, "volume": 1, "n_source": 15, "complete": True, "source": TAG} for b in bs]
        for i in range(0, len(rows), 1000):
            await s.execute(insert(Candle).values(rows[i : i + 1000]).on_conflict_do_nothing())
        # macro: DXY speculare all'oro; US10Y non fornito (resta «in attesa»)
        mb = [{"symbol": "DXY", "timeframe": "M15", "ts_open": t, "open": v, "high": v, "low": v, "close": v, "source": TAG} for t, v in macro_series(-1.0, 104.0, 0.8)]
        for i in range(0, len(mb), 1000):
            await s.execute(insert(MacroBar).values(mb[i : i + 1000]).on_conflict_do_nothing())
        # valutazione del motore: livelli/volatilità calcolati con le funzioni vere
        atr = [1.0 + 0.5 * math.sin(k / 30) + 0.3 * math.sin(k / 5) for k in range(N)]
        last = bs[-1]
        view = {
            "asof": NOW.isoformat(), "evaluated_at": NOW.isoformat(), "price": last.c,
            "sessions": {"active": [], "killzone_active": [], "allowed": True, "filter_on": False},
            "vol": vol_regime(atr, N - 1, 1000, 20, 80, 95),
            "regime": market_regime([b.c for b in bs[-81:]]),
            "levels": htf_levels(bs[-1500:], last.c, atr[-1], midnight_open_price(bs[-1500:], NOW)),
            "bias": {"available": True, "direction": "bull", "alignment": 2 / 3, "counts": {"bull": 2, "bear": 0, "neutral": 1}, "n_available": 3,
                     "tfs": [{"tf": "M15", "bias": "bull", "label": "Rialzista", "trend": "bull", "ema_side": "bull"}, {"tf": "H1", "bias": "bull", "label": "Rialzista", "trend": "bull", "ema_side": "bull"}, {"tf": "H4", "bias": "neutral", "label": "Neutro", "trend": None, "ema_side": "bull"}]},
        }
        await s.execute(insert(Setting).values(key="radar:view", value=view).on_conflict_do_update(index_elements=["key"], set_={"value": view}))
        # notizie: un evento ad alto impatto tra 10 minuti (dentro la finestra di blackout) e uno futuro
        for i, (title, mins) in enumerate([("CPI m/m (test)", 10), ("Discorso Fed (test)", 600)]):
            await s.execute(insert(NewsEventRow).values(id=f"{TAG}-{i}", title=title, currency="USD", impact="high", ts=NOW + timedelta(minutes=mins) + timedelta(minutes=15 - NOW.minute % 15 if False else 0), source="test", status="confirmed", category="inflation" if i == 0 else "central_bank", key_event=True))
        await s.execute(insert(SystemHeartbeat).values(component="news", status="ok", detail={"events": 2, "source": "test"}).on_conflict_do_update(index_elements=["component"], set_={"status": "ok", "detail": {"events": 2}}))
        # operazioni PAPER chiuse con escursioni e slippage
        specs = [("BUY", "closed_tp3", 3.0, 0.5, 25.0), ("BUY", "closed_sl", 0.6, 2.0, -50.0), ("SELL", "closed_tp3", 4.2, 0.8, 30.0), ("SELL", "closed_sl", 0.4, 2.2, -50.0), ("BUY", "closed_be", 1.2, 1.0, -2.0)]
        for i, (d, st, mfe, mae, pnl) in enumerate(specs):
            opened = NOW - timedelta(days=i + 1, hours=3)
            entry = 2000.0 + i
            ex = entry + (0.15 if d == "BUY" else -0.15)
            events = [{"ts": opened.isoformat(), "type": "entry", "price": ex, "lots": 0.1, "note": ""}]
            if "sl" in st:
                sl = entry - 2 if d == "BUY" else entry + 2
                events.append({"ts": (opened + timedelta(hours=2)).isoformat(), "type": "sl", "price": sl - (0.1 if d == "BUY" else -0.1), "lots": 0.1, "note": ""})
            sig = Signal(symbol=sym, timeframe="M15", direction=d, status=st, score=78, level="interesting", bar_ts=opened, created_ts=opened, valid_until=opened + timedelta(hours=2),
                         entry=entry, entry_type="limit", sl=entry - 2 if d == "BUY" else entry + 2, tp1=entry + 3, tp2=entry + 6, tp3=entry + 9, lots=0.1, risk_amount=50, risk_pct=0.5, mode="paper", strategy_version="strategy-2",
                         fingerprint=f"{TAG}-{i}".ljust(20, "x"), explanation=[], families=[], confs={}, plan={"entry": entry, "sl": entry - 2 if d == "BUY" else entry + 2, "direction": d}, decision={}, params_snapshot={},
                         result={"events": events, "mfe": mfe, "mae": mae, "risk_dist": 2.0}, filled=True, opened_ts=opened, closed_ts=opened + timedelta(hours=2), pnl=pnl, r_multiple=pnl / 50)
            s.add(sig)
        # snapshot deterministico e integro
        payload = {"strategy_version": "strategy-2", "tf": "M15", "asof": NOW.isoformat(), "decision": {"kind": "signal", "direction": "BUY", "score": 72}, "radar": {"points": -5, "checks": [{"id": "session", "status": "penalty"}]}, "view": {"asof": NOW.isoformat()}, "params": {"enabled": True}}
        await s.execute(insert(RadarSnapshot).values(id=snapshot_id(payload), ts=NOW, kind="signal", payload=payload))
        # Walk-Forward concluso (criteri calcolati con evaluate_gate su operazioni sintetiche)
        folds = []
        for i in range(3):
            a = NOW - timedelta(days=90 - 30 * i)
            t = lambda k, p: TradeRec("M15", "BUY", p, p / 50, a + timedelta(days=k), a + timedelta(days=k, hours=2))  # noqa: E731
            oos = [t(21 + k, 40.0 if k % 3 else -50.0) for k in range(5)]
            ins = [t(k, 45.0 if k % 4 else -50.0) for k in range(8)]
            folds.append({"start": a, "split": a + timedelta(days=20), "end": a + timedelta(days=30), "is": summary(ins, 10000), "oos": summary(oos, 10000), "is_trades": ins, "oos_trades": oos})
        gate = evaluate_gate(folds, 10000)
        gate["folds"] = []
        s.add(BacktestRun(status="done", tf="M15", start=NOW - timedelta(days=90), end=NOW, label="WF 3 finestre M15", params={"kind": "walkforward"}, report=gate, coverage={}, decisions={}, assumptions=[], trades=[]))
        await s.commit()
    print("seed ok", NOW.isoformat())


if __name__ == "__main__":
    asyncio.run(seed() if sys.argv[1] == "seed" else clean())
