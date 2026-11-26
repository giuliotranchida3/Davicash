from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import delete, select

from davicash.core import appconfig
from davicash.core.db import get_sessionmaker
from davicash.models import Notification, Setting
from davicash.notify import messages as msg
from davicash.notify.telegram import MAX_ATTEMPTS, TelegramClient, TelegramError, enqueue, flush

TOKEN = "123456:SECRET-TOKEN-VALUE"
SIG = {
    "id": 7,
    "direction": "BUY",
    "timeframe": "M15",
    "entry": 3430.0,
    "entry_type": "limit",
    "sl": 3424.0,
    "tp1": 3435.0,
    "tp2": 3440.0,
    "tp3": 3445.0,
    "score": 91.0,
    "risk_pct": 0.5,
    "lots": 0.08,
    "explanation": [
        "EMA 21 rialzista",
        "Bullish engulfing",
        "BOS rialzista",
        "FVG",
        "Liquidity Sweep",
        "Volume favorevole",
    ],
}


def test_signal_message_reproduces_the_requested_format():
    t = msg.signal_text(SIG, "pending", "paper")
    lines = t.splitlines()
    assert lines[0] == "DAVICASH – GOLD SIGNAL" and "DIREZIONE: BUY" in lines and "XAU/USD" in lines
    assert any(x.startswith("ENTRY: 3430.00") for x in lines) and "STOP LOSS: 3424.00" in lines
    assert [x for x in lines if x.startswith("TP")] == [
        "TP1: 3435.00",
        "TP2: 3440.00",
        "TP3: 3445.00",
    ]
    assert "TIMEFRAME: M15" in lines and "CONFLUENZA: 91/100" in lines and "CONFERME:" in lines
    assert "• EMA 21 rialzista" in lines and "• Volume favorevole" in lines
    assert "STATO: IN ATTESA DI INGRESSO." in lines
    assert (
        "PAPER TRADING" in t
        and "non garantisce" in t
        and "ordine" not in t.split("MODALITÀ")[0].lower()
    )


def test_other_messages_carry_the_facts():
    assert "TP2 RAGGIUNTO" in msg.event_text(SIG, "tp2", 3440.0) and "Segnale #7" in msg.event_text(
        SIG, "tp2", 3440.0
    )
    sl = msg.event_text(SIG, "sl", 3423.9, pnl=-40.0)
    assert "STOP LOSS RAGGIUNTO" in sl and "-40.00" in sl
    assert "IN AVVICINAMENTO" in msg.approaching_text(
        SIG, 3431.0, 0.4
    ) and "0.40 ATR" in msg.approaching_text(SIG, 3431.0, 0.4)
    assert "CHoCH RIALZISTA" in msg.structure_text(
        "H1", "choch_confirmed_bull", "bull", 3430.0, "2026-01-01T10:00"
    )
    assert "VOLATILITÀ ANOMALA" in msg.volatility_text("M5", 3.4, 3430.0)
    n = msg.news_text(
        "CPI m/m", "high", "13:30", 25, "forexfactory-calendar", "confirmed", "0.3%", None, True
    )
    assert (
        "previsto: 0.3%" in n.lower()
        and "Precedente: n/d" in n
        and "sospesi" in n
        and "confermata" in n
    )
    assert "INDISCREZIONE" in msg.news_text(
        "X", "high", "13:30", 5, "manuale", "unconfirmed", None, None, False
    )
    assert "PROBLEMA DI CONNESSIONE" in msg.connection_text(
        True, "feed interrotto"
    ) and "RIPRISTINATA" in msg.connection_text(False, "ok")


def client(handler, token=TOKEN, chat="42"):
    return TelegramClient(
        token, chat, httpx.AsyncClient(base_url="https://x", transport=httpx.MockTransport(handler))
    )


async def test_send_ok_and_token_never_leaks():
    seen = {}

    def ok(req: httpx.Request):
        seen["path"], seen["body"] = req.url.path, req.content.decode()
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 99}})

    c = client(ok)
    assert await c.send("ciao") == "99"
    assert seen["path"] == f"/bot{TOKEN}/sendMessage" and '"chat_id":"42"' in seen["body"].replace(
        " ", ""
    )
    assert TOKEN not in repr(c) and "configured=True" in repr(c)


async def test_send_errors_are_classified_and_sanitized():
    echo = lambda r: httpx.Response(401, json={"ok": False, "description": f"Unauthorized {TOKEN}"})
    with pytest.raises(TelegramError) as e:
        await client(echo).send("x")
    assert not e.value.retryable and TOKEN not in str(e.value) and "***" in str(e.value)
    with pytest.raises(TelegramError) as e2:
        await client(
            lambda r: httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 17}})
        ).send("x")
    assert e2.value.retryable and e2.value.retry_after == 17

    def boom(req):
        raise httpx.ConnectError(f"cannot connect to {req.url}")

    with pytest.raises(TelegramError) as e3:
        await client(boom).send("x")
    assert e3.value.retryable and TOKEN not in str(e3.value) and "ConnectError" in str(e3.value)
    with pytest.raises(TelegramError) as e4:
        await client(boom, token="", chat="").send("x")
    assert not e4.value.retryable and "non configurato" in str(e4.value)
    with pytest.raises(TelegramError):
        await client(lambda r: httpx.Response(500)).send("x")


async def _clean():
    async with get_sessionmaker()() as s:
        await s.execute(delete(Notification))
        await s.execute(delete(Setting).where(Setting.key.in_(("notify", "mode"))))
        await s.commit()


async def _all():
    async with get_sessionmaker()() as s:
        return {n.dedupe_key: n for n in (await s.execute(select(Notification))).scalars()}


ALWAYS = lambda cat: True


async def valid(sig, cat):
    return True


async def test_enqueue_is_deduplicated_and_flush_sends_once():
    await _clean()
    sm = get_sessionmaker()
    async with sm() as s:
        assert await enqueue(s, "sig:1:new", "new_signal_buy", "testo", 1) is True
        assert (
            await enqueue(s, "sig:1:new", "new_signal_buy", "testo", 1) is False
        )  # duplicato: ignorato
        await s.commit()
    sent = []

    def ok(req):
        sent.append(req.content)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 5}})

    c = client(ok)
    out = await flush(sm, c, ALWAYS, valid)
    assert out["sent"] == 1 and len(sent) == 1
    again = await flush(sm, c, ALWAYS, valid)  # "riavvio": nulla viene rinviato
    assert again["sent"] == 0 and len(sent) == 1
    n = (await _all())["sig:1:new"]
    assert (
        n.status == "sent" and n.external_id == "5" and n.sent_at is not None and n.signal_id == 1
    )


async def test_disabled_categories_stale_and_invalid_signals_are_skipped():
    await _clean()
    sm = get_sessionmaker()
    async with sm() as s:
        for k, cat in (
            ("a", "tp1"),
            ("b", "new_signal_sell"),
            ("c", "new_signal_buy"),
            ("d", "approaching"),
        ):
            await enqueue(s, k, cat, "t", 1)
        await s.execute(
            Notification.__table__.update()
            .where(Notification.dedupe_key == "c")
            .values(created_at=datetime.now(UTC) - timedelta(hours=2))
        )
        await s.commit()
    calls = []

    async def inval(sig, cat):
        calls.append(cat)
        return cat != "approaching"

    c = client(lambda r: httpx.Response(200, json={"ok": True, "result": {"message_id": 1}}))
    out = await flush(sm, c, lambda cat: cat != "tp1", inval)
    ns = await _all()
    assert ns["a"].last_error == "categoria disattivata" and ns["a"].status == "skipped"
    assert (
        ns["c"].last_error == "notifica obsoleta" and ns["d"].last_error == "segnale non più valido"
    )
    assert ns["b"].status == "sent" and out == {
        "sent": 1,
        "skipped": 3,
        "retry": 0,
        "failed": 0,
        "pending_unconfigured": 0,
    }
    assert "new_signal_buy" not in calls  # l'obsoleta non arriva nemmeno al controllo


async def test_retry_with_backoff_then_success_and_permanent_failure():
    await _clean()
    sm = get_sessionmaker()
    async with sm() as s:
        await enqueue(s, "r", "tp1", "t", 1)
        await enqueue(s, "p", "tp2", "t", 1)
        await s.commit()
    mode = {"fail": True}

    def h(req):
        body = req.content.decode()
        if '"chat_id"' in body and mode["fail"]:
            return httpx.Response(500)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 3}})

    c = client(h)
    t0 = datetime.now(UTC)
    out = await flush(sm, c, ALWAYS, valid, now=t0)
    assert out["retry"] == 2
    ns = await _all()
    assert (
        ns["r"].status == "pending"
        and ns["r"].attempts == 1
        and ns["r"].next_attempt_at >= t0 + timedelta(seconds=4)
    )
    assert (await flush(sm, c, ALWAYS, valid, now=t0 + timedelta(seconds=1)))[
        "retry"
    ] == 0  # non ancora il momento
    mode["fail"] = False
    out2 = await flush(sm, c, ALWAYS, valid, now=t0 + timedelta(seconds=60))
    assert out2["sent"] == 2
    await _clean()
    async with sm() as s:
        await enqueue(s, "z", "tp1", "t", 1)
        await s.commit()
    always_fail = client(lambda r: httpx.Response(500))
    t = datetime.now(UTC)
    for k in range(MAX_ATTEMPTS):
        await flush(sm, always_fail, ALWAYS, valid, now=t + timedelta(hours=k + 1))
    z = (await _all())["z"]
    assert z.status == "failed" and z.attempts == MAX_ATTEMPTS and "500" in (z.last_error or "")
    await _clean()
    async with sm() as s:
        await enqueue(s, "n", "tp1", "t", 1)
        await s.commit()
    nr = await flush(
        sm,
        client(lambda r: httpx.Response(401, json={"ok": False, "description": "bad"})),
        ALWAYS,
        valid,
    )
    assert nr["failed"] == 1 and (await _all())["n"].attempts == 1  # non ritentabile: subito failed


async def test_unconfigured_keeps_notifications_pending():
    await _clean()
    sm = get_sessionmaker()
    async with sm() as s:
        await enqueue(s, "u", "tp1", "t", 1)
        await s.commit()
    out = await flush(sm, client(lambda r: httpx.Response(200), token="", chat=""), ALWAYS, valid)
    assert out["pending_unconfigured"] == 1 and (await _all())["u"].status == "pending"


# ---------- configurazione ----------
async def test_appconfig_validation_modes_and_categories():
    sm = get_sessionmaker()
    async with sm() as s:
        await s.execute(
            delete(Setting).where(
                Setting.key.in_(("risk", "strategy", "news", "notify", "mode", "instrument"))
            )
        )
        await s.commit()
    async with sm() as s:
        r = await appconfig.load(s, "risk")
        assert (
            r.risk_per_trade_pct == 0.5
            and r.daily_loss_limit_pct == 2.0
            and r.max_concurrent == 3
            and r.capital == 10000
        )
        saved = await appconfig.save(s, "risk", {"capital": 25000, "risk_per_trade_pct": 0.25})
        assert saved["capital"] == 25000 and saved["max_concurrent"] == 3
        for bad in (
            {"risk_per_trade_pct": 9},
            {"capital": -1},
            {"foo": 1},
            {"risk_per_trade_pct": 3, "daily_loss_limit_pct": 2},
            {"tp_split": [0.5, 0.5, 0.5]},
        ):
            with pytest.raises(appconfig.ConfigError):
                await appconfig.save(s, "risk", dict(bad))
        assert (
            await appconfig.load(s, "risk")
        ).capital == 25000  # le richieste non valide non cambiano nulla
        st = await appconfig.save(
            s, "strategy", {"min_signal_score": 75, "weights": {"ema": 14, "pattern": 8}}
        )
        assert (
            st["weights"]["ema"] == 14
            and st["weights"]["pattern"] == 8
            and st["weights"]["structure"] == 15
        )
        with pytest.raises(appconfig.ConfigError):
            await appconfig.save(s, "strategy", {"weights": {"ema": 40}})  # somma != 100
        with pytest.raises(appconfig.ConfigError):
            await appconfig.save(s, "strategy", {"signal_tfs": ["M7"]})
        n = await appconfig.save(s, "news", {"before_min": 30, "after_min": 45})
        assert (
            n["before_min"] == 30
            and n["extended"]["fed_rate"] == [30, 60]
            or n["extended"]["fed_rate"] == (30, 60)
        )
        assert (await appconfig.save(s, "instrument", {"preset": "oanda_units"}))[
            "contract_size"
        ] == 1.0
        with pytest.raises(appconfig.ConfigError):
            await appconfig.save(s, "instrument", {"account_ccy": "EUR"})  # senza tasso di cambio
        assert (await appconfig.get_notify(s)) == dict.fromkeys(appconfig.NOTIFY_CATEGORIES, True)
        after = await appconfig.save_notify(s, {"news": False, "tp3": False})
        assert after["news"] is False and after["sl_hit"] is True
        with pytest.raises(appconfig.ConfigError):
            await appconfig.save_notify(s, {"nonesiste": True})
        assert await appconfig.get_mode(s) == "paper"
        assert (
            await appconfig.set_mode(s, "analysis") == "analysis"
            and await appconfig.get_mode(s) == "analysis"
        )
        with pytest.raises(appconfig.ConfigError, match="LIVE"):
            await appconfig.set_mode(s, "live")
        await s.commit()
    async with sm() as s:  # persistenza
        assert (await appconfig.load(s, "risk")).risk_per_trade_pct == 0.25 and (
            await appconfig.get_mode(s)
        ) == "analysis"
        assert (await appconfig.load(s, "strategy")).weights["ema"] == 14 and (
            await appconfig.load(s, "instrument")
        ).name == "oanda_units"
        await s.execute(
            delete(Setting).where(
                Setting.key.in_(("risk", "strategy", "news", "notify", "mode", "instrument"))
            )
        )
        await s.commit()
