"""Servizio operativo su Postgres reale con candele SINTETICHE dichiarate: live deve coincidere con il backtest."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select, update

import davicash.trading.service as svc_mod
from davicash.core import appconfig
from davicash.core.db import get_sessionmaker
from davicash.data import repository as repo
from davicash.data.ingestion import Ingestor
from davicash.models import (
    NewsEventRow,
    Notification,
    Setting,
    Signal,
    SignalEvent,
    SystemHeartbeat,
)
from davicash.news.engine import NewsEvent
from davicash.news.service import save_events
from davicash.trading.backtest import run_backtest
from davicash.trading.params import InstrumentSpec, RadarParams, RiskParams, SimParams
from davicash.trading.service import TradingService
from fakes import FakeProvider
from test_backtest import BARS, M1, RELAXED, START

SYM = "TESTTRD"
KEYS = ("strategy", "risk", "mode", "sim", "instrument", "news", "notify", "decay", "evaluation:M5")
END = M1[-1].ts_open + timedelta(minutes=1)
REF = run_backtest(
    BARS,
    "M5",
    START,
    END,
    RELAXED,
    RiskParams(),
    InstrumentSpec(),
    SimParams(),
    radar=RadarParams(),  # il live applica il Radar (predefinito): il riferimento deve farlo allo stesso modo
)
FIRST = REF.trades[0]


async def clean():
    async with get_sessionmaker()() as s:
        for m in (SignalEvent, Signal, Notification, NewsEventRow):
            await s.execute(delete(m))
        await s.execute(delete(Setting).where(Setting.key.in_(KEYS)))
        await s.execute(delete(SystemHeartbeat).where(SystemHeartbeat.component == "feed"))
        from davicash.models import Candle

        await s.execute(delete(Candle).where(Candle.symbol == SYM))
        await s.commit()


async def configure(mode="paper", feed_ok=True, spread=None, validity_bars=None):
    async with get_sessionmaker()() as s:
        await appconfig.save(
            s,
            "strategy",
            {
                "signal_tfs": ["M5"],
                "min_signal_score": 40,
                "threshold_watch": 30,
                "threshold_interesting": 40,
                "threshold_high": 70,
                "veto_htf_opposed": False,
                "htf_map": {"M5": ["M15", "H1"]},
                **({"validity_bars": validity_bars} if validity_bars else {}),
            },
        )
        await appconfig.set_mode(s, mode)
        if feed_ok:
            await repo.set_heartbeat(
                s,
                "feed",
                "fresh",
                {
                    "poll_interval_s": 120,
                    "status": {"connection": "connected", "freshness": "fresh"},
                    **({"spread": spread} if spread is not None else {}),
                },
            )
        await s.commit()


async def ingest_until(t: datetime, start_idx=0):
    raw = [c for c in M1[start_idx:] if c.ts_open + timedelta(minutes=1) <= t]
    ing = Ingestor(FakeProvider(raw), get_sessionmaker(), SYM)
    await ing.ingest(raw, t + timedelta(seconds=15))
    return len(raw)


@pytest.fixture(autouse=True)
def wide_windows(monkeypatch):
    for tf in svc_mod.WINDOW:
        monkeypatch.setitem(
            svc_mod.WINDOW, tf, 6000
        )  # finestra = tutta la storia, come nel backtest


async def test_live_signal_matches_backtest_and_lifecycle_matches_result():
    await clean()
    await configure()
    t0 = FIRST.created_ts
    await ingest_until(t0)
    s1 = TradingService(get_sessionmaker(), SYM)
    out = await s1.evaluate(t0)
    assert out[0]["kind"] == "signal" and out[0]["signal_id"], out[0]
    async with get_sessionmaker()() as s:
        sig = (await s.execute(select(Signal))).scalar_one()
        notes = (await s.execute(select(Notification))).scalars().all()
    p = FIRST.plan
    assert (
        sig.fingerprint == FIRST.fingerprint
        and sig.direction == FIRST.direction
        and float(sig.score) == pytest.approx(FIRST.score, abs=0.01)
    )
    assert float(sig.entry) == pytest.approx(p["entry"], abs=1e-4) and float(
        sig.sl
    ) == pytest.approx(p["sl"], abs=1e-4)
    assert [float(sig.tp1), float(sig.tp2), float(sig.tp3)] == pytest.approx(
        [t["price"] for t in p["targets"]], abs=1e-4
    )
    assert (
        float(sig.lots) == pytest.approx(p["lots"])
        and float(sig.risk_amount) <= 50.0
        and sig.status == "pending"
    )
    assert (
        sig.explanation == FIRST.explanation
        and sig.mode == "paper"
        and sig.created_ts == t0
        and sig.strategy_version
    )
    assert [(n.category, n.dedupe_key, n.signal_id) for n in notes] == [
        ("new_signal_" + ("buy" if sig.direction == "BUY" else "sell"), f"sig:{sig.id}:new", sig.id)
    ]
    assert "DIREZIONE: " + sig.direction in notes[0].text and "CONFERME:" in notes[0].text
    # riavvio: un nuovo servizio sugli stessi dati NON crea duplicati né nuove notifiche
    s2 = TradingService(get_sessionmaker(), SYM)
    again = await s2.evaluate(t0)
    assert again[0]["signal_id"] is None
    async with get_sessionmaker()() as s:
        assert (
            len((await s.execute(select(Signal))).scalars().all()) == 1
            and len((await s.execute(select(Notification))).scalars().all()) == 1
        )
    # ciclo di vita: stesso esito della simulazione del backtest sulle stesse M1
    await ingest_until(END, 0)
    changed = await s2.update_lifecycle(END)
    async with get_sessionmaker()() as s:
        sig = (await s.execute(select(Signal))).scalar_one()
        evs = (
            (await s.execute(select(SignalEvent).where(SignalEvent.signal_id == sig.id)))
            .scalars()
            .all()
        )
        keys = {n.dedupe_key for n in (await s.execute(select(Notification))).scalars()}
    r = FIRST.result
    assert sig.status == r.status and sig.filled == r.filled
    if r.filled:
        assert float(sig.pnl) == pytest.approx(r.pnl, abs=0.011)
    assert {e.type for e in evs} == {e.type for e in r.events} and changed == len(r.events) - 1
    cat = svc_mod.EVENT_CATEGORY
    expected = {f"sig:{sig.id}:new"} | {f"sig:{sig.id}:{e.type}" for e in r.events if e.type in cat}
    assert expected <= keys and all(k.startswith(f"sig:{sig.id}:") for k in keys)
    n_before = len(keys)
    assert await s2.update_lifecycle(END) == 0  # idempotente
    async with get_sessionmaker()() as s:
        assert len((await s.execute(select(Notification))).scalars().all()) == n_before
        assert len(
            (await s.execute(select(SignalEvent).where(SignalEvent.signal_id == sig.id)))
            .scalars()
            .all()
        ) == len(evs)
    await clean()


async def test_analysis_mode_stores_evaluation_but_no_signals():
    await clean()
    await configure(mode="analysis")
    await ingest_until(FIRST.created_ts)
    out = await TradingService(get_sessionmaker(), SYM).evaluate(FIRST.created_ts)
    assert (
        out[0]["kind"] == "signal" and out[0]["signal_id"] is None and out[0]["mode"] == "analysis"
    )
    async with get_sessionmaker()() as s:
        assert (await s.execute(select(Signal))).scalars().all() == [] and (
            await s.execute(select(Notification))
        ).scalars().all() == []
        ev = (
            (await s.execute(select(Setting).where(Setting.key == "evaluation:M5")))
            .scalar_one()
            .value
        )
    assert (
        ev["kind"] == "signal"
        and ev["score"] >= 40
        and ev["explanation"]
        and ev["mode"] == "analysis"
    )
    await clean()


async def test_unreliable_data_and_news_blackout_block_signals():
    await clean()
    await configure(feed_ok=False)  # nessun heartbeat del feed: dati NON affidabili
    await ingest_until(FIRST.created_ts)
    svc = TradingService(get_sessionmaker(), SYM)
    out = await svc.evaluate(FIRST.created_ts)
    assert (
        out[0]["kind"] == "blocked"
        and any("non affidabili" in b for b in out[0]["blocks"])
        and out[0]["signal_id"] is None
    )
    await configure(feed_ok=True)
    async with get_sessionmaker()() as s:
        await save_events(
            s,
            [
                NewsEvent(
                    "CPI m/m",
                    "USD",
                    "high",
                    FIRST.created_ts + timedelta(minutes=5),
                    "test",
                    None,
                    None,
                    None,
                    "confirmed",
                    "cpi",
                    True,
                    None,
                    None,
                    "n1",
                )
            ],
        )
        await s.commit()
    out2 = await svc.evaluate(FIRST.created_ts)
    assert out2[0]["kind"] == "blocked" and any("notizie" in b for b in out2[0]["blocks"])
    async with get_sessionmaker()() as s:
        assert (await s.execute(select(Signal))).scalars().all() == []
        await s.execute(delete(NewsEventRow))
        await s.commit()
    ok = await svc.evaluate(FIRST.created_ts)
    assert (
        ok[0]["kind"] == "signal" and ok[0]["signal_id"]
    )  # tolti i blocchi, lo stesso segnale passa
    await clean()


async def test_account_state_reflects_open_and_closed_trades_and_blocks_after_daily_loss():
    await clean()
    await configure()
    t0 = FIRST.created_ts
    await ingest_until(t0)
    svc = TradingService(get_sessionmaker(), SYM)
    await svc.evaluate(t0)
    async with get_sessionmaker()() as s:
        acct = await svc.account_state(s, t0)
        assert len(acct.open_positions) == 1 and acct.realized_pnl_today == 0
        sig = (await s.execute(select(Signal))).scalar_one()
        await s.execute(
            update(Signal)
            .where(Signal.id == sig.id)
            .values(status="closed_sl", filled=True, closed_ts=t0, pnl=Decimal("-250.00"))
        )
        await s.execute(
            update(Signal).where(Signal.id == sig.id).values(fingerprint="x" * 20)
        )  # libera la chiave per rivalutare
        await s.commit()
        acct = await svc.account_state(s, t0 + timedelta(minutes=1))
        assert acct.realized_pnl_today == pytest.approx(-250.0) and acct.open_positions == []
    out = await svc.evaluate(t0)  # perdita giornaliera oltre il 2%: bloccato
    assert out[0]["kind"] == "blocked" and any(
        "limite di perdita giornaliero" in b for b in out[0]["blocks"]
    )
    await clean()


async def test_still_valid_only_for_pending_unexpired_signals():
    await clean()
    await configure()
    await ingest_until(FIRST.created_ts)
    svc = TradingService(get_sessionmaker(), SYM)
    out = await svc.evaluate(FIRST.created_ts)
    sid = out[0]["signal_id"]
    assert (
        await svc.still_valid(sid, "new_signal_buy") is False
    )  # valid_until nel passato (dati sintetici di gennaio)
    async with get_sessionmaker()() as s:
        await s.execute(
            update(Signal)
            .where(Signal.id == sid)
            .values(valid_until=datetime.now(UTC) + timedelta(hours=1))
        )
        await s.commit()
    assert await svc.still_valid(sid, "new_signal_buy") is True
    async with get_sessionmaker()() as s:
        await s.execute(update(Signal).where(Signal.id == sid).values(status="open"))
        await s.commit()
    assert (
        await svc.still_valid(sid, "new_signal_buy") is False
        and await svc.still_valid(None, "x") is False
    )
    await clean()


def _spread_snapshot(state, current, median):
    def v(x):
        return {"usd": x, "points": x * 100, "pips": x * 10}

    return {"state": state, "current": v(current), "median": v(median), "source": "test"}


async def test_critical_spread_from_feed_blocks_signal_and_is_explained():
    await clean()
    await configure(spread=_spread_snapshot("critical", 1.0, 0.3))
    t0 = FIRST.created_ts
    await ingest_until(t0)
    out = await TradingService(get_sessionmaker(), SYM).evaluate(t0)
    assert out[0]["kind"] != "signal", out[0]
    async with get_sessionmaker()() as s:
        assert (await s.execute(select(Signal))).scalars().first() is None
    assert "spread anomalo" in str(out[0]).lower()


async def test_normal_spread_does_not_block_signal():
    await clean()
    await configure(spread=_spread_snapshot("normal", 0.3, 0.3))
    t0 = FIRST.created_ts
    await ingest_until(t0)
    out = await TradingService(get_sessionmaker(), SYM).evaluate(t0)
    assert out[0]["kind"] == "signal", out[0]


async def test_spread_unavailable_provider_without_bid_ask_keeps_assumed_spread_warning():
    await clean()
    snap = {"state": "unavailable", "current": None, "reason": "il provider non fornisce bid/ask"}
    await configure(spread=snap)
    t0 = FIRST.created_ts
    await ingest_until(t0)
    out = await TradingService(get_sessionmaker(), SYM).evaluate(t0)
    assert out[0]["kind"] == "signal", out[0]
    async with get_sessionmaker()() as s:
        sig = (await s.execute(select(Signal))).scalar_one()
    assert sig.plan["spread_source"] == "assumed"  # mai presentato come spread reale


async def test_observed_spread_is_recorded_as_observed_in_the_plan():
    await clean()
    await configure(spread=_spread_snapshot("normal", 0.3, 0.3))
    t0 = FIRST.created_ts
    await ingest_until(t0)
    await TradingService(get_sessionmaker(), SYM).evaluate(t0)
    async with get_sessionmaker()() as s:
        sig = (await s.execute(select(Signal))).scalar_one()
    assert sig.plan["spread_source"] == "observed" and sig.plan["spread"] == pytest.approx(0.3)


async def _flat_after(t0, sig, minutes):
    """M1 sintetiche piatte tra ingresso e TP1: il limite non viene mai raggiunto e TP1 neanche."""
    from datetime import timedelta as td
    from decimal import Decimal as D

    px = D(str(round(float(sig.entry) + 0.4 * (float(sig.tp1) - float(sig.entry)), 2)))
    from fakes import candle

    raw = [candle(t0 + td(minutes=k), price=str(px), spread="0.01") for k in range(minutes)]
    ing = Ingestor(FakeProvider(raw), get_sessionmaker(), SYM)
    await ing.ingest(raw, t0 + td(minutes=minutes, seconds=15))


async def _load_sig():
    async with get_sessionmaker()() as s:
        sig = (await s.execute(select(Signal))).scalar_one()
        evs = (
            (await s.execute(select(SignalEvent).where(SignalEvent.signal_id == sig.id)))
            .scalars()
            .all()
        )
        notes = (await s.execute(select(Notification))).scalars().all()
    return sig, evs, notes


async def test_time_decay_live_counts_candles_survives_restart_and_logs_expiry():
    """Scadenza a 4 candele M5; il conteggio non si azzera con un riavvio; ogni variazione è nello storico."""
    await clean()
    await configure(validity_bars=4)
    t0 = FIRST.created_ts
    await ingest_until(t0)
    s1 = TradingService(get_sessionmaker(), SYM)
    out = await s1.evaluate(t0)
    assert out[0]["signal_id"]
    sig, _, _ = await _load_sig()
    assert sig.params_snapshot["decay"] == {"tp1_before_entry": True, "liquidity_check": True}
    assert sig.params_snapshot["strategy"]["validity_bars"] == 4
    await _flat_after(t0, sig, 8)  # 8 minuti = 1 candela M5 completa
    await s1.update_lifecycle(t0 + timedelta(minutes=8, seconds=20))
    sig, _, _ = await _load_sig()
    d = sig.result["decay"]
    assert sig.status == "pending" and d["elapsed_bars"] == 1 and d["remaining_bars"] == 3
    # riavvio (nuovo servizio, nessuno stato in memoria): il conteggio prosegue invece di ripartire
    s2 = TradingService(get_sessionmaker(), SYM)
    await _flat_after(t0 + timedelta(minutes=8), sig, 7)  # fino a 15 minuti = 3 candele complete
    await s2.update_lifecycle(t0 + timedelta(minutes=15, seconds=20))
    sig, _, _ = await _load_sig()
    assert sig.status == "pending" and sig.result["decay"]["elapsed_bars"] == 2
    await _flat_after(t0 + timedelta(minutes=15), sig, 8)  # fino a 23 minuti: 4 candele complete
    await s2.update_lifecycle(t0 + timedelta(minutes=23, seconds=20))
    sig, evs, notes = await _load_sig()
    assert sig.status == "expired" and not sig.filled and sig.closed_ts is not None
    assert sig.result["decay"]["reason_code"] == "limit_expired"
    assert [e.type for e in sorted(evs, key=lambda e: e.ts)] == ["created", "expired"]
    assert "4 candele M5" in next(e for e in evs if e.type == "expired").note
    assert any(n.category == "cancelled" and n.dedupe_key.endswith(":expired") for n in notes)
    assert (
        await s2.update_lifecycle(t0 + timedelta(minutes=24)) == 0
    )  # stato finale: niente più eventi
    await clean()


async def _clone_signal(sig, **over):
    cols = {
        c.name: getattr(sig, c.name)
        for c in Signal.__table__.columns
        if c.name not in ("id", "created_at", "updated_at")
    }
    async with get_sessionmaker()() as s:
        row = Signal(**{**cols, **over})
        s.add(row)
        await s.commit()
        return row.id


async def test_circuit_breaker_blocks_new_openings_cancels_only_unfilled_logs_once_and_spares_open_trades():
    from davicash.models import SystemEvent

    await clean()
    async with get_sessionmaker()() as s:
        await s.execute(delete(SystemEvent))
        await s.commit()
    await configure()
    t0 = FIRST.created_ts
    await ingest_until(t0)
    svc = TradingService(get_sessionmaker(), SYM)
    await svc.evaluate(t0)
    async with get_sessionmaker()() as s:
        sig = (await s.execute(select(Signal))).scalar_one()
    pending_id = await _clone_signal(sig, fingerprint="p" * 20, status="pending", filled=False)
    open_id = await _clone_signal(
        sig, fingerprint="o" * 20, status="open", filled=True, opened_ts=t0
    )
    async with get_sessionmaker()() as s:  # perdita moderata: niente breaker, niente annullamenti
        await s.execute(
            update(Signal)
            .where(Signal.id == sig.id)
            .values(status="closed_sl", filled=True, closed_ts=t0, pnl=Decimal("-50.00"))
        )
        await s.commit()
    st = await svc.check_breaker(t0 + timedelta(minutes=1))
    assert (
        st["state"] == "ok"
        and st["pct_used"] == 25.0
        and st["limit"] == 200.0
        and st["loss"] == 50.0
    )
    async with get_sessionmaker()() as s:
        assert (await s.get(Signal, pending_id)).status == "pending"
    async with get_sessionmaker()() as s:  # oltre metà del limite: attenzione, ancora nessun blocco
        await s.execute(update(Signal).where(Signal.id == sig.id).values(pnl=Decimal("-120.00")))
        await s.commit()
    assert (await svc.check_breaker(t0 + timedelta(minutes=2)))["state"] == "warning"
    async with get_sessionmaker()() as s:  # limite (2% di 10.000 = 200) raggiunto
        await s.execute(update(Signal).where(Signal.id == sig.id).values(pnl=Decimal("-250.00")))
        await s.commit()
    st = await svc.check_breaker(t0 + timedelta(minutes=3))
    assert (
        st["state"] == "tripped"
        and st["label"] == "CIRCUIT BREAKER ATTIVATO"
        and st["pct_used"] > 100
    )
    async with get_sessionmaker()() as s:
        p = await s.get(Signal, pending_id)
        o = await s.get(Signal, open_id)
        evs = (await s.execute(select(SystemEvent))).scalars().all()
        ses = (
            (await s.execute(select(SignalEvent).where(SignalEvent.signal_id == pending_id)))
            .scalars()
            .all()
        )
        notes = [
            n
            for n in (await s.execute(select(Notification))).scalars()
            if n.category == "circuit_breaker"
        ]
    assert p.status == "cancelled" and p.result["decay"]["reason_code"] == "circuit_breaker"
    assert [e.type for e in ses] == ["cancelled"] and "CIRCUIT BREAKER" in ses[0].note
    assert o.status == "open" and o.filled  # la posizione già aperta NON viene chiusa
    assert (
        len(evs) == 1 and evs[0].kind == "circuit_breaker" and evs[0].detail["state"] == "tripped"
    )
    assert (
        len(notes) == 1
        and "CIRCUIT BREAKER ATTIVATO" in notes[0].text
        and "non vengono chiuse indiscriminatamente" in notes[0].text
    )
    await svc.check_breaker(
        t0 + timedelta(minutes=4)
    )  # idempotente: nessun secondo evento né notifica
    async with get_sessionmaker()() as s:
        assert len((await s.execute(select(SystemEvent))).scalars().all()) == 1
        assert (
            len(
                [
                    n
                    for n in (await s.execute(select(Notification))).scalars()
                    if n.category == "circuit_breaker"
                ]
            )
            == 1
        )
    out = await svc.evaluate(t0)  # nuovi segnali bloccati dal limite giornaliero
    assert out[0]["kind"] == "blocked" and any(
        "limite di perdita giornaliero" in b for b in out[0]["blocks"]
    )
    async with get_sessionmaker()() as s:
        await s.execute(delete(SystemEvent))
        await s.commit()
    await clean()


async def _api_get(path):
    from httpx import ASGITransport, AsyncClient

    from davicash.api.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        return await c.get(path)


async def test_snapshot_is_deterministic_linked_to_the_signal_recoverable_and_tamper_evident():
    from sqlalchemy import update as sa_update

    from davicash.models import RadarSnapshot
    from davicash.radar.snapshot import snapshot_id

    await clean()
    async with get_sessionmaker()() as s:
        await s.execute(delete(RadarSnapshot))
        await s.commit()
    await configure()
    t0 = FIRST.created_ts
    await ingest_until(t0)
    svc = TradingService(get_sessionmaker(), SYM)
    out = await svc.evaluate(t0)
    assert out[0]["kind"] == "signal" and out[0]["signal_id"]
    sid = out[0]["radar"]["snapshot_id"]
    async with get_sessionmaker()() as s:
        rows = (await s.execute(select(RadarSnapshot))).scalars().all()
    assert len(rows) == 1 and rows[0].id == sid == snapshot_id(
        rows[0].payload
    )  # id = sha1 del contenuto
    assert rows[0].signal_id == out[0]["signal_id"] and rows[0].kind == "signal"
    p = rows[0].payload
    assert (
        p["asof"] == t0.isoformat()
        and p["strategy_version"]
        and p["tf"] == "M5"
        and p["params"]["enabled"] is True
    )
    assert {c["id"] for c in p["radar"]["checks"]} == {
        "session",
        "volatility",
        "bias",
        "liquidity",
        "macro",
        "slippage",
    }
    assert (
        p["radar"]["points"] <= 0
        and p["decision"]["direction"] == "BUY"
        and "wall" not in str(p).lower()
    )
    await svc.evaluate(t0)  # stessa barra: stesso contenuto = nessun duplicato
    await TradingService(get_sessionmaker(), SYM).evaluate(t0)
    async with get_sessionmaker()() as s:
        assert len((await s.execute(select(RadarSnapshot))).scalars().all()) == 1
    # recuperabile via API e integro
    lst = (await _api_get("/radar/snapshots")).json()["snapshots"]
    assert (
        lst[0]["id"] == sid
        and lst[0]["intact"] is True
        and lst[0]["signal_id"] == out[0]["signal_id"]
    )
    one = (await _api_get(f"/radar/snapshots/{sid}")).json()
    assert one["intact"] is True and one["payload"]["asof"] == t0.isoformat()
    assert (await _api_get("/radar")).json()["modules"]["E"]["log"]["state"] == "ok"
    # alterazione del contenuto: l'integrità fallisce e lo stato del log lo dichiara
    async with get_sessionmaker()() as s:
        await s.execute(
            sa_update(RadarSnapshot)
            .where(RadarSnapshot.id == sid)
            .values(payload={**p, "tf": "H4"})
        )
        await s.commit()
    assert (await _api_get(f"/radar/snapshots/{sid}")).json()["intact"] is False
    log = (await _api_get("/radar")).json()["modules"]["E"]["log"]
    assert log["state"] == "ALTERATO" and log["integrity_failures"] == [sid]
    async with get_sessionmaker()() as s:
        await s.execute(delete(RadarSnapshot))
        await s.commit()
    await clean()


async def test_excursion_endpoint_filters_use_stored_trade_data_only():
    from davicash.analysis.sessions import WEEKDAYS_IT, session_label

    await clean()
    await configure()
    t0 = FIRST.created_ts
    await ingest_until(t0)
    await TradingService(get_sessionmaker(), SYM).evaluate(t0)
    async with get_sessionmaker()() as s:
        sig = (await s.execute(select(Signal))).scalar_one()
    res = {"mfe": 3.0, "mae": 1.0, "risk_dist": 2.0, "events": []}
    await _clone_signal(
        sig,
        fingerprint="e1" * 10,
        status="closed_tp3",
        filled=True,
        opened_ts=t0,
        result=res,
        direction="BUY",
    )
    await _clone_signal(
        sig,
        fingerprint="e2" * 10,
        status="closed_sl",
        filled=True,
        opened_ts=t0,
        result={**res, "mfe": 0.4, "mae": 2.0},
        direction="SELL",
    )
    await _clone_signal(
        sig,
        fingerprint="e3" * 10,
        status="closed_sl",
        filled=True,
        opened_ts=t0,
        result={"events": []},
        direction="BUY",
    )  # senza escursioni (segnale precedente)
    j = (await _api_get("/radar/excursions")).json()
    assert j["trades"] == 2  # il terzo non ha dati: escluso, mai inventato
    assert (
        j["mfe"]["max"] == 1.5
        and j["mae"]["max"] == 1.0
        and "non sono operazioni reali" in j["basis"]
    )
    ses, day = session_label(t0), WEEKDAYS_IT[t0.weekday()]
    assert (await _api_get(f"/radar/excursions?session={ses}")).json()["trades"] == 2
    assert (
        await _api_get(
            "/radar/excursions?session=tokyo"
            if ses != "tokyo"
            else "/radar/excursions?session=london"
        )
    ).json()["trades"] == 0
    assert (await _api_get(f"/radar/excursions?weekday={day}&direction=SELL")).json()["trades"] == 1
    assert (await _api_get("/radar/excursions?direction=BUY&tf=M5")).json()["mfe"]["max"] == 1.5
    h = (await _api_get("/radar")).json()["modules"]["H"]
    assert h["trades"] == 2 and h["options"]["direction"] == ["BUY", "SELL"]
    await clean()
