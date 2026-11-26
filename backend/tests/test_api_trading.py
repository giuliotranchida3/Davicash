import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from davicash.api import security
from davicash.api.main import app
from davicash.core import appconfig
from davicash.core.config import get_settings
from davicash.core.db import get_sessionmaker
from davicash.data import repository as repo
from davicash.models import (
    AccessLog,
    AnalysisSnapshot,
    BacktestRun,
    Candle,
    NewsEventRow,
    Notification,
    Setting,
    Signal,
    SignalEvent,
    SystemHeartbeat,
)
from davicash.trading.direction import general_direction

SYM = get_settings().symbol
PW = "una-password-molto-lunga-123"


def client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


@pytest.fixture(autouse=True)
def reset_fails():
    security._fails.clear()
    yield
    security._fails.clear()


async def clean_all():
    async with get_sessionmaker()() as s:
        for m in (SignalEvent, Signal, Notification, NewsEventRow, BacktestRun, AccessLog):
            await s.execute(delete(m))
        await s.execute(delete(Candle).where(Candle.symbol == SYM))
        await s.execute(delete(AnalysisSnapshot).where(AnalysisSnapshot.symbol == SYM))
        await s.execute(delete(Setting))
        await s.execute(delete(SystemHeartbeat))
        await s.commit()


def sig_vals(
    i=1,
    status="pending",
    direction="BUY",
    pnl=None,
    filled=False,
    fam=("ema", "sweep"),
    tf="M15",
    created=None,
    closed=None,
    r=None,
):
    created = created or datetime.now(UTC) - timedelta(hours=1)
    return {
        "symbol": SYM,
        "timeframe": tf,
        "direction": direction,
        "status": status,
        "score": Decimal("82.5"),
        "level": "interesting",
        "bar_ts": created - timedelta(minutes=15),
        "created_ts": created,
        "valid_until": created + timedelta(hours=2),
        "entry": Decimal(2000),
        "entry_type": "limit",
        "sl": Decimal(1995),
        "tp1": Decimal(2005),
        "tp2": Decimal(2010),
        "tp3": Decimal(2015),
        "lots": Decimal("0.1"),
        "risk_amount": Decimal(50),
        "risk_pct": Decimal("0.5"),
        "mode": "paper",
        "strategy_version": "strategy-1",
        "fingerprint": f"fp{i}" * 3,
        "explanation": ["EMA 21 rialzista", "Sweep dei minimi"],
        "families": list(fam),
        "confs": {},
        "plan": {"direction": direction, "atr": 1.0},
        "decision": {},
        "result": {},
        "params_snapshot": {},
        "filled": filled,
        "opened_ts": created if filled else None,
        "closed_ts": closed,
        "pnl": None if pnl is None else Decimal(str(pnl)),
        "r_multiple": None if r is None else Decimal(str(r)),
    }


# ---------------- autenticazione ----------------
async def test_auth_login_tokens_rate_limit_and_access_log(monkeypatch):
    await clean_all()
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", PasswordHasher().hash(PW))
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    get_settings.cache_clear()
    try:
        async with client() as c:
            assert (await c.get("/health")).status_code == 200  # health check sempre libero
            assert (await c.get("/summary")).status_code == 401
            assert (await c.get("/market/price")).status_code == 401 and (
                await c.get("/system/status")
            ).status_code == 401
            assert (await c.post("/auth/login", json={"password": "sbagliata"})).status_code == 401
            ok = await c.post("/auth/login", json={"password": PW})
            assert ok.status_code == 200
            tok = ok.json()["token"]
            h = {"Authorization": f"Bearer {tok}"}
            assert (await c.get("/summary", headers=h)).status_code == 200
            assert (await c.get(f"/summary?token={tok}")).status_code == 200
            assert (await c.get("/auth/me", headers=h)).json()["authenticated"] is True
            assert (
                await c.get("/summary", headers={"Authorization": "Bearer " + tok[:-3] + "abc"})
            ).status_code == 401  # manomesso
            expired, _ = security.make_token(ttl_hours=-1)
            assert (
                await c.get("/summary", headers={"Authorization": f"Bearer {expired}"})
            ).status_code == 401
            for _ in range(5):  # il login riuscito aveva azzerato il conteggio
                await c.post("/auth/login", json={"password": "no"})
            assert (
                await c.post("/auth/login", json={"password": PW})
            ).status_code == 429  # rate limit dopo 5 errori
        async with get_sessionmaker()() as s:
            events = [
                a.event
                for a in (await s.execute(select(AccessLog).order_by(AccessLog.id))).scalars()
            ]
        assert {"login_ok", "login_fail", "api_denied", "login_blocked"} <= set(events)
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
    await clean_all()


async def test_auth_not_configured_fails_closed(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.delenv("ADMIN_PASSWORD_HASH", raising=False)
    monkeypatch.delenv("JWT_SECRET", raising=False)
    get_settings.cache_clear()
    try:
        async with client() as c:
            assert (await c.get("/summary")).status_code == 503
            assert (await c.post("/auth/login", json={"password": "x"})).status_code == 503
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_auth_off_in_dev_by_default():
    s = get_settings()
    assert s.environment == "development" and s.auth_required is False


# ---------------- riepilogo e direzione ----------------
def snap(trend, side, status="ok"):
    return {"status": status, "side": side, "smc": {"trend": trend}}


def test_general_direction_rule():
    bull = {tf: snap("bull", "above") for tf in ("M15", "H1", "H4", "D1")}
    assert general_direction(bull)["direction"] == "bull" and general_direction(bull)["score"] == 8
    bear = {tf: snap("bear", "below") for tf in ("M15", "H1")}
    assert (
        general_direction(bear)["direction"] == "bear"
        and general_direction(bear)["timeframes_used"] == 2
    )
    assert (
        general_direction({"M15": snap("bull", "above"), "H1": snap("bear", "above")})["direction"]
        == "mixed"
    )
    assert (
        general_direction({})["direction"] == "unknown"
        and general_direction({"H1": snap(None, None, "insufficient_data")})["direction"]
        == "unknown"
    )


async def test_summary_reports_what_exists_and_flags_missing_data():
    await clean_all()
    async with client() as c:
        j = (await c.get("/summary")).json()
        assert (
            j["price"]["mid"] is None
            and j["feed"]["available"] is False
            and j["direction"]["direction"] == "unknown"
        )
        assert (
            j["mode"] == "paper"
            and j["active_signals"] == []
            and j["news_blackout"]["active"] is False
        )
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    async with get_sessionmaker()() as s:
        await repo.set_heartbeat(
            s,
            "feed",
            "fresh",
            {
                "provider": "oanda",
                "symbol": SYM,
                "poll_interval_s": 2,
                "status": {"connection": "connected", "market_open": True, "freshness": "fresh"},
                "tick": {
                    "mid": "2010.50",
                    "bid": "2010.40",
                    "ask": "2010.60",
                    "ts": now.isoformat(),
                    "received_at": now.isoformat(),
                    "kind": "bid_ask",
                },
            },
        )
        s.add(
            Candle(
                symbol=SYM,
                timeframe="M1",
                ts_open=security.datetime.now(UTC) - timedelta(minutes=5),
                open=Decimal("2000.00"),
                high=Decimal(2001),
                low=Decimal(1999),
                close=Decimal("2000.5"),
                volume=10,
                source="t",
            )
        )
        s.add(
            AnalysisSnapshot(
                symbol=SYM,
                timeframe="H1",
                status="ok",
                data={"status": "ok", "side": "above", "smc": {"trend": "bull"}},
            )
        )
        s.add(Signal(**sig_vals(1)))
        await s.commit()
    async with client() as c:
        j = (await c.get("/summary")).json()
    p = j["price"]
    assert (
        p["mid"] == 2010.5
        and p["bid"] == 2010.4
        and p["ask"] == 2010.6
        and p["spread"] == pytest.approx(0.2)
        and p["bid_ask_available"] is True
    )
    if j["change"]:
        assert j["change"]["abs"] == pytest.approx(10.5) and j["change"]["pct"] == pytest.approx(
            100 * 10.5 / 2000.0
        )
    assert j["direction"]["direction"] == "mixed" and j["direction"]["timeframes_used"] == 1
    assert len(j["active_signals"]) == 1 and j["active_signals"][0]["direction"] == "BUY"
    await clean_all()


# ---------------- segnali, giornale, statistiche ----------------
async def test_signals_journal_cancel_and_stats_from_real_rows():
    await clean_all()
    now = datetime.now(UTC)
    rows = [
        sig_vals(1, "pending"),
        sig_vals(
            2,
            "closed_tp3",
            "BUY",
            90.0,
            True,
            ("ema", "sweep"),
            "M15",
            now - timedelta(hours=5),
            now - timedelta(hours=4),
            1.8,
        ),
        sig_vals(
            3,
            "closed_sl",
            "SELL",
            -50.0,
            True,
            ("ema",),
            "M5",
            now - timedelta(hours=3),
            now - timedelta(hours=2),
            -1.0,
        ),
        sig_vals(
            4,
            "closed_sl",
            "BUY",
            -50.0,
            True,
            ("sweep",),
            "M15",
            now - timedelta(hours=8),
            now - timedelta(hours=7),
            -1.0,
        ),
        sig_vals(5, "expired", "BUY", None, False, ("ema",), "M15", now - timedelta(hours=9)),
    ]
    async with get_sessionmaker()() as s:
        for r in rows:
            s.add(Signal(**r))
        await s.commit()
    async with client() as c:
        allr = (await c.get("/signals")).json()["signals"]
        assert len(allr) == 5 and allr[0]["id"] > allr[-1]["id"]
        assert {x["status"] for x in (await c.get("/signals?status=active")).json()["signals"]} == {
            "pending"
        }
        sid = next(x["id"] for x in allr if x["status"] == "pending")
        d = (await c.get(f"/signals/{sid}")).json()
        assert (
            d["entry"] == 2000
            and d["explanation"]
            and "events" in d
            and (await c.get("/signals/999999")).status_code == 404
        )
        assert (await c.post(f"/signals/{sid}/cancel")).json()["status"] == "cancelled"
        assert (await c.post(f"/signals/{sid}/cancel")).status_code == 409  # non più in attesa
        assert (await c.post("/signals/999999/cancel")).status_code == 404
        j = (await c.get("/journal")).json()["journal"]
        first = next(x for x in j if x["id"] == sid)
        assert (
            first["status"] == "cancelled"
            and first["tps"] == [2005, 2010, 2015]
            and first["confirmations"]
            and first["chart_ref"]["timeframe"] == "M15"
        )
        assert "until=" in first["chart_ref"]["url"] and first["motivation"]
        st = (await c.get("/stats?days=30")).json()
        assert st["signals_total"] == 5 and st["simulated_trades"] == 3 and st["not_filled"] == 2
        o = st["report"]["overall"]
        assert (
            o["wins"] == 1
            and o["losses"] == 2
            and o["win_rate"] == pytest.approx(100 / 3)
            and o["profit_factor"] == pytest.approx(90 / 100)
        )
        assert (
            o["net_pnl"] == pytest.approx(-10.0) and o["max_consecutive_losses"] == 1
        )  # sequenza -50, +90, -50
        assert set(st["report"]["by_timeframe"]) == {"M15", "M5"} and set(
            st["report"]["by_direction"]
        ) == {"BUY", "SELL"}
        assert (
            st["report"]["by_confirmation"]["sweep"]["with"]["trades"] == 2
            and st["report"]["by_confirmation"]["ema"]["with"]["trades"] == 2
        )
        assert len(st["equity"]) == 3 and st["equity"][-1]["equity"] == pytest.approx(10000 - 10.0)
        assert (await c.get("/stats?days=30&timeframe=M5")).json()["simulated_trades"] == 1
        assert "SIMULATE" in st["note"]
    await clean_all()


# ---------------- impostazioni ----------------
async def test_settings_endpoints_validate_and_never_enable_live():
    await clean_all()
    async with client() as c:
        s = (await c.get("/settings")).json()
        assert (
            s["risk"]["risk_per_trade_pct"] == 0.5
            and s["risk"]["daily_loss_limit_pct"] == 2.0
            and s["risk"]["max_concurrent"] == 3
        )
        assert (
            s["mode"] == "paper"
            and s["meta"]["live_enabled"] is False
            and "oanda_units" in s["meta"]["instrument_presets"]
        )
        assert (
            len(s["meta"]["notify_categories"]) == 13
            and s["strategy"]["weights"]["structure"] == 15
        )
        assert (
            await c.put("/settings/risk", json={"capital": 20000, "risk_per_trade_pct": 0.3})
        ).json()["capital"] == 20000
        bad = await c.put("/settings/risk", json={"risk_per_trade_pct": 50})
        assert bad.status_code == 400 and "rischio" in bad.json()["detail"]
        assert (await c.put("/settings/strategy", json={"min_signal_score": 80})).json()[
            "min_signal_score"
        ] == 80
        assert (await c.put("/settings/strategy", json={"weights": {"ema": 50}})).status_code == 400
        assert (await c.put("/settings/nonesiste", json={"a": 1})).status_code == 400
        assert (await c.put("/settings/notify", json={"news": False})).json()["news"] is False
        assert (await c.put("/settings/notify", json={"zzz": True})).status_code == 400
        live = await c.put("/settings/mode", json={"mode": "live"})
        assert live.status_code == 400 and "LIVE" in live.json()["detail"]
        assert (await c.put("/settings/mode", json={"mode": "analysis"})).json()[
            "mode"
        ] == "analysis"
        assert (await c.get("/settings")).json()["mode"] == "analysis" and (
            await c.get("/settings")
        ).json()["risk"]["capital"] == 20000
    await clean_all()


# ---------------- notizie ----------------
async def test_news_endpoints_rumors_are_shown_but_do_not_block():
    await clean_all()
    now = datetime.now(UTC)
    async with client() as c:
        r = await c.post(
            "/news/manual",
            json={
                "title": "Possibile escalation geopolitica",
                "ts": (now + timedelta(minutes=5)).isoformat(),
                "impact": "high",
                "status": "unconfirmed",
                "source": "agenzia X",
            },
        )
        assert (
            r.status_code == 200
            and r.json()["status"] == "unconfirmed"
            and r.json()["source"] == "agenzia X"
        )
        up = (await c.get("/news/upcoming?hours=24")).json()
        assert [e["title"] for e in up["events"]] == ["Possibile escalation geopolitica"] and up[
            "blackout"
        ]["active"] is False
        assert "forexfactory" in up["source_note"].lower() and "NON è fornito" in up["source_note"]
        ok = await c.post(
            "/news/manual",
            json={
                "title": "Evento confermato",
                "ts": (now + timedelta(minutes=10)).isoformat(),
                "impact": "high",
                "status": "confirmed",
            },
        )
        assert ok.status_code == 200
        bo = (await c.get("/news/upcoming")).json()["blackout"]
        assert bo["active"] is True and "Evento confermato" in bo["reason"]
        assert (
            await c.post("/news/manual", json={"title": "xx", "ts": now.isoformat()})
        ).status_code == 422
        assert (
            await c.post(
                "/news/manual",
                json={"title": "Senza fuso", "ts": "2026-01-01T10:00:00", "status": "confirmed"},
            )
        ).status_code == 400
        assert (
            await c.post(
                "/news/manual",
                json={"title": "Stato strano", "ts": now.isoformat(), "status": "boh"},
            )
        ).status_code == 400
        assert (await c.put("/settings/news", json={"enabled": False})).json()["enabled"] is False
        assert (await c.get("/news/upcoming")).json()["blackout"][
            "active"
        ] is False  # sospensione disattivabile
    await clean_all()


# ---------------- notifiche e sistema ----------------
async def test_notifications_test_requires_config_and_system_status(tmp_path, monkeypatch):
    await clean_all()
    async with client() as c:
        r = await c.post("/notifications/test")
        assert r.status_code == 400 and "TELEGRAM_BOT_TOKEN" in r.json()["detail"]
        assert (await c.get("/notifications")).json() == {"pending": 0, "notifications": []}
        (tmp_path / "davicash-2026-01-01.sql.gz").write_bytes(b"x" * 2048)
        monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
        get_settings.cache_clear()
        async with get_sessionmaker()() as s:
            await repo.set_heartbeat(s, "engine", "ok", {})
            await s.commit()
        j = (await c.get("/system/status")).json()
        assert (
            j["healthy"]
            and j["services"]["database"] == "ok"
            and j["services"]["engine"] == "ok"
            and j["mode"] == "paper"
        )
        assert (
            "DISABILITATO" in j["live_trading"]
            and j["backup"]["available"]
            and j["backup"]["latest"].endswith(".sql.gz")
        )
        assert (
            0 <= j["resources"]["mem_percent"] <= 100
            and j["resources"]["disk_free_gb"] >= 0
            and len(j["resources"]["load_avg"]) == 3
        )
        assert j["telegram"]["configured"] is False and j["auth"]["required"] is False
    get_settings.cache_clear()
    await clean_all()


# ---------------- backtest via API ----------------
async def _wait(c, rid, timeout=120):
    for _ in range(timeout * 4):
        j = (await c.get(f"/backtests/{rid}")).json()
        if j["status"] != "running":
            return j
        await asyncio.sleep(0.25)
    raise AssertionError("backtest non terminato")


async def test_backtest_api_uses_real_db_data_checks_sufficiency_and_stores_everything():
    from davicash.data.ingestion import Ingestor
    from fakes import FakeProvider
    from test_backtest import M1, START

    await clean_all()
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
            },
        )
        await s.commit()
    raw = M1[:6000]
    await Ingestor(FakeProvider(raw), get_sessionmaker(), SYM).ingest(
        raw, raw[-1].ts_open + timedelta(minutes=2)
    )
    start, end = START + timedelta(minutes=4000), START + timedelta(minutes=5900)
    async with client() as c:
        assert (
            await c.post("/backtests", json={"period": "custom", "tf": "M7"})
        ).status_code == 400
        assert (
            await c.post("/backtests", json={"period": "custom", "tf": "M5"})
        ).status_code == 400  # mancano start/end
        assert (
            await c.post(
                "/backtests",
                json={
                    "period": "custom",
                    "tf": "M5",
                    "start": end.isoformat(),
                    "end": start.isoformat(),
                },
            )
        ).status_code == 400
        too_early = await c.post(
            "/backtests",
            json={
                "period": "custom",
                "tf": "M5",
                "start": (START + timedelta(minutes=300)).isoformat(),
                "end": end.isoformat(),
            },
        )
        j0 = await _wait(c, too_early.json()["id"])
        assert (
            j0["status"] == "failed" and "storico insufficiente" in j0["error"]
        )  # servono 60 barre H1 prima
        year = await c.post("/backtests", json={"period": "1y", "tf": "M15"})
        assert (await _wait(c, year.json()["id"]))[
            "status"
        ] == "failed"  # nessun dato: rifiutato, non inventato
        r = await c.post(
            "/backtests",
            json={
                "period": "custom",
                "tf": "M5",
                "start": start.isoformat(),
                "end": end.isoformat(),
                "label": "prova",
            },
        )
        assert r.status_code == 200
        dup = await c.post(
            "/backtests",
            json={
                "period": "custom",
                "tf": "M5",
                "start": start.isoformat(),
                "end": end.isoformat(),
            },
        )
        assert dup.status_code == 409 and "già in esecuzione" in dup.json()["detail"]
        j = await _wait(c, r.json()["id"])
        assert j["status"] == "done", j
        assert (
            j["coverage"]["sufficient"]
            and j["coverage"]["fraction"] >= 0.95
            and j["decisions"]["evaluated"] > 300
        )
        assert (
            j["report"]["overall"] is not None
            and "by_confirmation" in j["report"]
            and j["report"]["equity"] is not None
        )
        assert any("spread fisso" in a for a in j["assumptions"]) and any(
            "filtro notizie NON applicato" in a for a in j["assumptions"]
        )
        assert (
            j["params"]["instrument"] == "generic_cfd_100oz"
            and j["trades_count"] == j["decisions"]["signal"]
        )
        full = (await c.get(f"/backtests/{r.json()['id']}?trades=true")).json()
        assert all(
            t["explanation"] and len(t["events"]) >= 1 and t["created_ts"] >= start.isoformat()
            for t in full["trades"]
        )
        lst = (await c.get("/backtests")).json()["backtests"]
        assert (
            lst[0]["id"] == r.json()["id"]
            and lst[0]["overall"] is not None
            and lst[0]["label"] == "prova"
        )
        assert (await c.get("/backtests/999999")).status_code == 404
    await clean_all()
