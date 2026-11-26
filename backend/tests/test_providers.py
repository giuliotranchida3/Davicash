"""Parsing contro risposte SINTETICHE nel formato documentato delle API (non sono prezzi reali)."""

from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from davicash.data.oanda import OandaProvider, parse_time
from davicash.data.twelvedata import TwelveDataProvider
from davicash.data.types import ProviderAuthError, ProviderError, ProviderRateLimited

TD_OK = {
    "meta": {"symbol": "XAU/USD", "interval": "1min"},
    "values": [
        {
            "datetime": "2026-01-13 10:01:00",
            "open": "2.0",
            "high": "3.0",
            "low": "1.5",
            "close": "2.5",
        },
        {
            "datetime": "2026-01-13 10:00:00",
            "open": "1.0",
            "high": "2.2",
            "low": "0.9",
            "close": "2.0",
        },
    ],
    "status": "ok",
}


def td(handler, **kw):
    client = httpx.AsyncClient(base_url="https://x", transport=httpx.MockTransport(handler))
    return TwelveDataProvider("KEY", client=client, min_request_interval_s=0, **kw)


async def test_twelvedata_parse_sorted_and_header_not_url():
    seen = {}

    def h(req: httpx.Request):
        seen["auth"], seen["url"] = req.headers.get("authorization"), str(req.url)
        return httpx.Response(200, json=TD_OK)

    out = await td(h).fetch_candles("M1", count=2)
    assert [c.ts_open for c in out] == [
        datetime(2026, 1, 13, 10, 0, tzinfo=UTC),
        datetime(2026, 1, 13, 10, 1, tzinfo=UTC),
    ]
    assert out[0].close == Decimal("2.0") and out[0].complete is None
    assert seen["auth"] == "apikey KEY" and "KEY" not in seen["url"]
    assert "interval=1min" in seen["url"] and "XAU%2FUSD" in seen["url"]


@pytest.mark.parametrize(
    "resp,exc",
    [
        (
            httpx.Response(401, json={"code": 401, "message": "bad", "status": "error"}),
            ProviderAuthError,
        ),
        (
            httpx.Response(200, json={"code": 429, "message": "limit", "status": "error"}),
            ProviderRateLimited,
        ),
        (
            httpx.Response(200, json={"code": 500, "message": "boom", "status": "error"}),
            ProviderError,
        ),
        (httpx.Response(200, content=b"<html>"), ProviderError),
        (httpx.Response(200, json={"values": [{"datetime": "x"}], "status": "ok"}), ProviderError),
    ],
)
async def test_twelvedata_errors(resp, exc):
    with pytest.raises(exc):
        await td(lambda r: resp).fetch_candles("M1", count=1)


async def test_twelvedata_no_data_is_empty_and_missing_key():
    r = httpx.Response(
        200, json={"code": 400, "message": "No data is available", "status": "error"}
    )
    assert await td(lambda _: r).fetch_candles("M1", start=datetime(2026, 1, 1, tzinfo=UTC)) == []
    with pytest.raises(ProviderAuthError):
        await TwelveDataProvider("", min_request_interval_s=0).fetch_candles("M1", count=1)


def oanda(handler):
    client = httpx.AsyncClient(base_url="https://x", transport=httpx.MockTransport(handler))
    return OandaProvider("T", "ACC", client=client)


async def test_oanda_candles_and_quote():
    def h(req: httpx.Request):
        assert req.headers["authorization"] == "Bearer T"
        if "candles" in req.url.path:
            return httpx.Response(
                200,
                json={
                    "candles": [
                        {
                            "complete": True,
                            "volume": 7,
                            "time": "2026-01-13T10:00:00.000000000Z",
                            "mid": {"o": "1.0", "h": "2.0", "l": "0.5", "c": "1.5"},
                        },
                        {
                            "complete": False,
                            "volume": 1,
                            "time": "2026-01-13T10:01:00.000000000Z",
                            "mid": {"o": "1.5", "h": "1.6", "l": "1.4", "c": "1.5"},
                        },
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "prices": [
                    {
                        "time": "2026-01-13T10:01:23.123456789Z",
                        "bids": [{"price": "1.40"}],
                        "asks": [{"price": "1.60"}],
                    }
                ]
            },
        )

    p = oanda(h)
    c = await p.fetch_candles("M1", count=2)
    assert [x.complete for x in c] == [True, False] and c[0].volume == 7
    q = await p.fetch_quote()
    assert (q.bid, q.ask, q.mid) == (Decimal("1.40"), Decimal("1.60"), Decimal("1.50"))
    assert q.ts == datetime(2026, 1, 13, 10, 1, 23, 123456, tzinfo=UTC)


async def test_oanda_auth_and_ratelimit():
    with pytest.raises(ProviderAuthError):
        await oanda(lambda r: httpx.Response(401, json={})).fetch_quote()
    with pytest.raises(ProviderRateLimited):
        await oanda(lambda r: httpx.Response(429, json={})).fetch_candles("M1", count=1)


def test_parse_time_nanos():
    assert parse_time("2026-01-13T10:00:00.999999999Z").microsecond == 999999
