"""Provider OANDA v20 (SOLO ambiente practice, sola lettura).

- Fornisce bid/ask reali (endpoint pricing) con timestamp al nanosecondo.
- Candele con price=M (mid) e flag `complete` nativo.
- Granularità native: M1, M5, M15, H1, H4, D. Nessun ordine viene mai inviato.
- Disponibilità del conto practice API dipende dal paese/entità OANDA dell'utente.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

import httpx

from davicash.data.provider import DataProvider
from davicash.data.types import (
    ProviderAuthError,
    ProviderError,
    ProviderRateLimited,
    Quote,
    RawCandle,
)

GRANULARITY = {"M1": "M1", "M5": "M5", "M15": "M15", "H1": "H1", "H4": "H4", "D1": "D"}
BASE_URL = "https://api-fxpractice.oanda.com"  # volutamente fisso: nessun host live


def parse_time(s: str) -> datetime:
    """RFC3339 con nanosecondi -> datetime UTC (microsecondi)."""
    s = s.rstrip("Z")
    if "." in s:
        head, frac = s.split(".")
        s = f"{head}.{frac[:6]}"
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%f").replace(tzinfo=UTC)
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=UTC)


def _check(r: httpx.Response) -> dict[str, object]:
    if r.status_code in (401, 403):
        raise ProviderAuthError(f"HTTP {r.status_code}")
    if r.status_code == 429:
        raise ProviderRateLimited("HTTP 429", retry_after=30)
    if r.status_code >= 400:
        raise ProviderError(f"HTTP {r.status_code}")
    try:
        body = r.json()
    except ValueError as exc:
        raise ProviderError("risposta non JSON") from exc
    if not isinstance(body, dict):
        raise ProviderError("risposta inattesa")
    return body


class OandaProvider(DataProvider):
    name = "oanda"
    supports_bid_ask = True

    def __init__(
        self,
        token: str,
        account_id: str,
        symbol: str = "XAU_USD",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._token = token
        self._account = account_id
        self._symbol = symbol
        self._client = client or httpx.AsyncClient(base_url=BASE_URL, timeout=20)

    def _headers(self) -> dict[str, str]:
        if not self._token:
            raise ProviderAuthError("OANDA_API_TOKEN non configurato")
        return {"Authorization": f"Bearer {self._token}"}

    async def fetch_candles(
        self,
        timeframe: str,
        *,
        count: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[RawCandle]:
        params: dict[str, str | int] = {"granularity": GRANULARITY[timeframe], "price": "M"}
        if start or end:
            if start:
                params["from"] = start.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000000000Z")
            if end:
                params["to"] = end.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000000000Z")
        else:
            params["count"] = min(count or 500, 5000)
        try:
            r = await self._client.get(
                f"/v3/instruments/{self._symbol}/candles", params=params, headers=self._headers()
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"rete: {type(exc).__name__}") from exc
        body = _check(r)
        out: list[RawCandle] = []
        try:
            for c in body["candles"]:  # type: ignore[attr-defined]
                m = c["mid"]
                out.append(
                    RawCandle(
                        ts_open=parse_time(c["time"]),
                        open=Decimal(m["o"]),
                        high=Decimal(m["h"]),
                        low=Decimal(m["l"]),
                        close=Decimal(m["c"]),
                        volume=int(c.get("volume", 0)),
                        complete=bool(c["complete"]),
                    )
                )
        except (KeyError, ValueError, InvalidOperation, TypeError) as exc:
            raise ProviderError(f"formato candela non valido: {type(exc).__name__}") from exc
        return sorted(out, key=lambda c: c.ts_open)

    async def fetch_quote(self) -> Quote:
        if not self._account:
            raise ProviderAuthError("OANDA_ACCOUNT_ID non configurato")
        try:
            r = await self._client.get(
                f"/v3/accounts/{self._account}/pricing",
                params={"instruments": self._symbol},
                headers=self._headers(),
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"rete: {type(exc).__name__}") from exc
        body = _check(r)
        try:
            p = body["prices"][0]  # type: ignore[index]
            return Quote(
                ts=parse_time(p["time"]),
                bid=Decimal(p["bids"][0]["price"]),
                ask=Decimal(p["asks"][0]["price"]),
            )
        except (KeyError, IndexError, ValueError, InvalidOperation, TypeError) as exc:
            raise ProviderError(f"formato prezzo non valido: {type(exc).__name__}") from exc

    async def aclose(self) -> None:
        await self._client.aclose()
