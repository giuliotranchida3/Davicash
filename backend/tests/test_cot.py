"""Fixture REALE: tests/fixtures/cftc_gold_disagg_real.json è una risposta vera della CFTC (dataset 72hh-3qpy,
oro COMEX, 60 settimane fino al 2026-11-17)."""

import itertools
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from davicash.api.main import app
from davicash.core.config import get_settings
from davicash.core.db import get_sessionmaker
from davicash.data.cot import CftcProvider, derive, net, parse_row, parse_rows, percentile_rank
from davicash.data.cot_service import cot_payload, expected_latest, refresh_if_needed
from davicash.data.types import ProviderError
from davicash.models import Candle, CotReport

RAW = json.loads((Path(__file__).parent / "fixtures" / "cftc_gold_disagg_real.json").read_text())
ROWS = parse_rows(RAW)


def test_real_data_parses_and_is_sorted():
    assert len(ROWS) == 60 and ROWS[-1].report_date == date(2026, 11, 17)
    assert [r.report_date for r in ROWS] == sorted(r.report_date for r in ROWS)
    last = ROWS[-1]
    assert (
        last.market_code == "088691"
        and last.open_interest == 407834
        and last.change_open_interest == 3109
    )
    mm = last.categories["managed_money"]
    assert (mm["long"], mm["short"], mm["spread"]) == (121994, 19052, 45048) and net(mm) == 102942


def test_real_data_internal_identities():
    for r in ROWS:  # long e short riportati + non riportati = open interest
        assert r.totals["tot_rept_long"] + r.totals["nonrept_long"] == r.open_interest
        assert r.totals["tot_rept_short"] + r.totals["nonrept_short"] == r.open_interest
    checked = 0
    for a, b in itertools.pairwise(ROWS):
        if b.report_date - a.report_date != timedelta(days=7):
            continue  # settimane saltate (es. novembre 2025): dato reale, non errore
        checked += 1
        assert b.open_interest - a.open_interest == b.change_open_interest
        for k, c in b.categories.items():
            assert net(c) - net(a.categories[k]) == c["change_long"] - c["change_short"], (
                b.report_date,
                k,
            )
    assert checked >= 50


def test_derive_metrics_and_percentile_are_labelled_interpretations():
    d = derive(ROWS, 52)
    mm = d["categories"]["managed_money"]
    assert d["report_date"] == "2026-11-17" and d["open_interest"] == 407834
    assert d["change_open_interest_pct"] == pytest.approx(100 * 3109 / (407834 - 3109))
    assert mm["net"] == 102942 and mm["net_pct_oi"] == pytest.approx(100 * 102942 / 407834)
    assert mm["change_net"] == (-5412) - 3987
    nets = [net(r.categories["managed_money"]) for r in ROWS[-52:]]
    assert mm["percentile_52w"] == pytest.approx(100 * sum(x <= 102942 for x in nets) / 52)
    assert mm["extreme"] in (None, "long", "short")
    assert percentile_rank(5, [1, 2, 3, 4, 5]) == 100.0 and percentile_rank(0, [1, 2]) == 0.0
    assert derive([]) == {}


def test_parse_errors():
    row = dict(RAW[0])
    del row["m_money_positions_long_all"]
    with pytest.raises(ProviderError):
        parse_row(row)
    with pytest.raises(ProviderError):
        parse_row({**RAW[0], "report_date_as_yyyy_mm_dd": "boh"})
    with pytest.raises(ProviderError):
        parse_row({**RAW[0], "open_interest_all": "abc"})


def provider(handler):
    return CftcProvider(
        httpx.AsyncClient(base_url="https://x", transport=httpx.MockTransport(handler))
    )


async def test_provider_request_and_errors():
    seen = {}

    def ok(req: httpx.Request):
        seen["q"] = dict(req.url.params)
        seen["path"] = req.url.path
        return httpx.Response(200, json=RAW)

    rows = await provider(ok).fetch(60)
    assert (
        len(rows) == 60
        and seen["q"]["cftc_contract_market_code"] == "088691"
        and seen["q"]["$limit"] == "60"
    )
    assert seen["path"] == "/resource/72hh-3qpy.json"
    for resp in (
        httpx.Response(500),
        httpx.Response(200, content=b"<html>"),
        httpx.Response(200, json={"e": 1}),
    ):
        with pytest.raises(ProviderError):
            await provider(lambda r, resp=resp: resp).fetch(5)


def test_expected_latest_release_schedule():
    assert expected_latest(date(2026, 11, 26)) == date(
        2026, 11, 17
    )  # giovedì: ultimo venerdì 20/11 -> martedì 17
    assert expected_latest(date(2026, 11, 20)) == date(2026, 11, 17)  # venerdì di rilascio
    assert expected_latest(date(2026, 11, 19)) == date(
        2026, 11, 10
    )  # prima del rilascio: ancora il precedente


async def test_refresh_idempotent_and_payload():
    async with get_sessionmaker()() as s:
        await s.execute(delete(CotReport))
        await s.commit()
    calls = {"n": 0}

    def h(req):
        calls["n"] += 1
        return httpx.Response(200, json=RAW)

    prov = provider(h)
    sm = get_sessionmaker()
    now = datetime(2026, 11, 26, 12, tzinfo=UTC)
    assert await refresh_if_needed(sm, prov, now) == 60
    assert (
        await refresh_if_needed(sm, prov, now) == 0 and calls["n"] == 1
    )  # già aggiornato: nessuna chiamata
    later = datetime(2026, 12, 1, 12, tzinfo=UTC)  # nuovo report atteso (24/11)
    assert await refresh_if_needed(sm, prov, later) == 60
    async with sm() as s:
        n = len((await s.execute(select(CotReport))).scalars().all())
        p = await cot_payload(s, 52)
    assert n == 60  # upsert: nessun duplicato
    assert (
        p["available"]
        and p["kind"] == "observed"
        and p["categories"]["managed_money"]["net"] == 102942
    )
    assert (
        any("NON riguarda il mercato spot" in x for x in p["notes"]) and len(p["history_net"]) == 52
    )
    down = provider(lambda r: httpx.Response(503))
    assert (
        await refresh_if_needed(sm, down, datetime(2026, 12, 9, 12, tzinfo=UTC)) == 0
    )  # errore: non solleva
    async with sm() as s:
        await s.execute(delete(CotReport))
        await s.commit()


async def test_api_cot_and_overview_availability():
    sym = get_settings().symbol
    async with get_sessionmaker()() as s:
        await s.execute(delete(CotReport))
        await s.execute(delete(Candle).where(Candle.symbol == sym))
        await s.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        j = (await c.get("/flow/cot")).json()
        assert j["available"] is False and j["notes"]
        ov = (await c.get("/flow/overview?timeframe=M15")).json()
        av = {r["id"]: r for r in ov["availability"]}
        assert (
            not ov["has_volume"]
            and av["volume"]["status"] == "unavailable"
            and av["cot"]["status"] == "unavailable"
        )
        assert "COMEX" in ov["disclaimer"] and ov["volume_kind"] == "none"
        assert (await c.get("/flow/overview?timeframe=M2")).status_code == 400
        assert (await c.get("/flow/profile?hours=2")).json()["available"] is False
