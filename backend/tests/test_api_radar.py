"""API Radar su Postgres reale. Candele e operazioni SINTETICHE di test; nessun dato reale di mercato."""

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from davicash.api.main import app
from davicash.core.config import get_settings
from davicash.core.db import get_sessionmaker
from davicash.models import (
    BacktestRun,
    Candle,
    MacroBar,
    NewsEventRow,
    RadarSnapshot,
    Setting,
    Signal,
    SignalEvent,
    SystemEvent,
    SystemHeartbeat,
)


async def get(path):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        return await c.get(path)


async def post(path, body):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        return await c.post(path, json=body)


async def clean():
    async with get_sessionmaker()() as s:
        for m in (
            SignalEvent,
            Signal,
            RadarSnapshot,
            MacroBar,
            SystemEvent,
            NewsEventRow,
            BacktestRun,
        ):
            await s.execute(delete(m))
        await s.execute(delete(Candle).where(Candle.symbol == get_settings().symbol))
        await s.execute(
            delete(Setting).where(
                Setting.key.in_(["radar:view", "radar", "decay", "risk", "strategy", "news", "sim"])
            )
        )
        await s.execute(
            delete(SystemHeartbeat).where(SystemHeartbeat.component.in_(["feed", "macro", "news"]))
        )
        await s.commit()


async def test_radar_page_on_empty_system_declares_everything_unavailable_and_invents_nothing():
    await clean()
    r = await get("/radar")
    assert r.status_code == 200
    j = r.json()
    m = j["modules"]
    assert set(m) == {"A", "B", "C", "D", "E", "F", "G", "H"}
    assert j["enabled"] is True and j["view"]["stale"] is True and j["view"]["evaluated_at"] is None
    # A: sessioni e Time-Decay
    assert (
        set(m["A"]["enabled"]) == {"tokyo", "london", "newyork"}
        and m["A"]["time_decay"]["active"]
        and m["A"]["time_decay"]["validity_bars"] >= 1
    )
    # B: fonte notizie non aggiornata dichiarata
    assert (
        m["B"]["source"]["healthy"] is False
        and "FONTE NOTIZIE NON AGGIORNATA" in m["B"]["source"]["problem"]
    )
    assert (
        m["B"]["window"]["before_min"] == 15
        and m["B"]["window"]["after_min"] == 15
        and m["B"]["blackout"]["active"] is False
    )
    # C / D: senza valutazione del motore non si inventano livelli, bias o ATR
    assert m["C"]["levels"]["available"] is False and m["C"]["bias"]["available"] is False
    assert m["D"]["volatility"]["available"] is False and m["D"]["sessions"]["candles_used"] == 0
    # E: macro in attesa di collegamento, slippage senza dati, log vuoto ma integro
    assert (
        m["E"]["macro"]["available"] is False
        and m["E"]["macro"]["dxy"]["status"] == "pending_connection"
    )
    assert (
        m["E"]["slippage"]["available"] is False
        and m["E"]["log"]["state"] == "ok"
        and m["E"]["log"]["count"] == 0
    )
    # F: costi dichiarati, breaker regolare, split 40/40/20
    assert (
        m["F"]["breaker"]["state"] == "ok"
        and m["F"]["risk"]["tp_split"] == [0.4, 0.4, 0.2]
        and m["F"]["costs"]["broker_connected"] is False
    )
    # G: nessuna statistica e Walk-Forward mai eseguito = NON validata
    assert m["G"]["stats"]["simulated_trades"] == 0 and m["G"]["walkforward"]["state"] == "never"
    assert "NON è validata" in m["G"]["walkforward"]["message"]
    # H: nessuna escursione
    assert m["H"]["trades"] == 0 and m["H"]["mfe"]["n"] == 0


async def test_radar_settings_are_validated_and_persisted():
    await clean()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        ok = await c.put(
            "/settings/radar",
            json={"post_kz_penalty": 7, "session_filter": True, "sess_tokyo": False},
        )
        assert ok.status_code == 200
        bad = await c.put(
            "/settings/radar", json={"vol_low_pct": 90}
        )  # non ordinata rispetto a high/extreme
        assert bad.status_code == 400 and "percentile" in bad.text
        assert (await c.put("/settings/radar", json={"post_kz_penalty": 99})).status_code == 400
        assert (await c.put("/settings/radar", json={"bias_tfs": ["M15"]})).status_code == 400
    j = (await get("/settings")).json()
    assert (
        j["radar"]["post_kz_penalty"] == 7
        and j["radar"]["session_filter"] is True
        and j["radar"]["sess_tokyo"] is False
    )
    a = (await get("/radar")).json()["modules"]["A"]
    assert a["filter_on"] is True and a["enabled"]["tokyo"] is False and a["post_kz_penalty"] == 7
    await clean()


async def test_walkforward_validation_and_status():
    await clean()
    assert (await post("/radar/walkforward", {"tf": "M2"})).status_code == 400
    assert (await post("/radar/walkforward", {"tf": "M15", "days": 5})).status_code == 422
    w = (await get("/radar/walkforward")).json()
    assert w["state"] == "never" and w["gate"]["min_oos_trades"] == 30
    r = await post(
        "/radar/walkforward", {"tf": "M15", "days": 60, "folds": 3}
    )  # senza candele: il job fallisce con il motivo
    assert r.status_code == 200 and r.json()["status"] == "running"
    import asyncio

    for _ in range(40):
        w = (await get("/radar/walkforward")).json()
        if w["state"] != "running":
            break
        await asyncio.sleep(0.25)
    assert w["state"] == "failed" and "insufficiente" in w["message"]
    await clean()


async def test_snapshot_endpoints_404_and_empty_list():
    await clean()
    assert (await get("/radar/snapshots/" + "0" * 40)).status_code == 404
    assert (await get("/radar/snapshots")).json() == {"snapshots": []}


async def test_radar_page_survives_incomplete_trade_data_and_skips_it():
    """Regressione: un'operazione con piano/risultato incompleto (es. precedente agli aggiornamenti) non deve far cadere il Radar."""
    from datetime import UTC, datetime

    await clean()
    t = datetime(2026, 1, 13, 10, tzinfo=UTC)
    async with get_sessionmaker()() as s:
        base = {
            "symbol": get_settings().symbol,
            "timeframe": "M15",
            "direction": "BUY",
            "score": 70,
            "level": "interesting",
            "bar_ts": t,
            "created_ts": t,
            "valid_until": t,
            "entry": 2000,
            "entry_type": "limit",
            "sl": 1998,
            "tp1": 2002,
            "tp2": 2004,
            "tp3": 2006,
            "lots": 0.1,
            "risk_amount": 50,
            "risk_pct": 0.5,
            "mode": "paper",
            "strategy_version": "strategy-2",
            "explanation": [],
            "families": [],
            "confs": {},
            "decision": {},
            "params_snapshot": {},
            "filled": True,
            "opened_ts": t,
            "status": "closed_sl",
            "closed_ts": t,
            "pnl": -50,
        }
        ev = [{"ts": t.isoformat(), "type": "entry", "price": 2000.1, "lots": 0.1, "note": ""}]
        s.add(
            Signal(**base, fingerprint="inc1".ljust(20, "x"), plan={}, result={"events": ev})
        )  # piano senza prezzo di ingresso
        s.add(
            Signal(
                **base,
                fingerprint="inc2".ljust(20, "x"),
                plan={"entry": 2000.0, "sl": 1998.0},
                result={"events": [{"type": "entry"}]},
            )
        )  # evento senza prezzo
        s.add(
            Signal(
                **base,
                fingerprint="ok3".ljust(20, "x"),
                plan={"entry": 2000.0, "sl": 1998.0},
                result={"events": ev},
            )
        )  # completo
        await s.commit()
    r = await get("/radar")
    assert r.status_code == 200
    sl = r.json()["modules"]["E"]["slippage"]
    assert sl["count"] == 1 and sl["source"] == "simulated"  # solo l'operazione completa
    await clean()
