"""Provider Twelve Data (REST).

LIMITAZIONI DOCUMENTATE
- Nessun bid/ask: time_series fornisce solo OHLC (prezzo di tipo "mid/last"). `supports_bid_ask=False`.
- Nessun tick: la frequenza minima è la candela M1; timestamp con precisione al minuto.
- Piano gratuito: ~8 richieste/min e ~800 crediti/giorno (1 credito per richiesta time_series);
  il WebSocket è riservato ai piani a pagamento. Il servizio feed lo rispetta con un
  intervallo di polling configurabile e un limitatore di richieste.
- La chiave viaggia nell'header Authorization, mai nell'URL (non finisce nei log).
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

import httpx

from davicash.data.provider import DataProvider
from davicash.data.types import ProviderAuthError, ProviderError, ProviderRateLimited, RawCandle

INTERVALS = {"M1": "1min", "M5": "5min", "M15": "15min", "H1": "1h", "H4": "4h", "D1": "1day"}
BASE_URL = "https://api.twelvedata.com"
MAX_OUTPUT = 5000


class TwelveDataProvider(DataProvider):
    name = "twelvedata"
    supports_bid_ask = False

    def __init__(
        self,
        api_key: str,
        symbol: str = "XAU_USD",
        client: httpx.AsyncClient | None = None,
        min_request_interval_s: float = 8.0,
    ) -> None:
        self._key = api_key
        self._symbol = symbol.replace("_", "/")
        self._client = client or httpx.AsyncClient(base_url=BASE_URL, timeout=20)
        self._min_interval = min_request_interval_s
        self._last_request = 0.0
        self._lock = asyncio.Lock()

    async def _throttle(self) -> None:
        async with self._lock:
            wait = self._last_request + self._min_interval - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request = time.monotonic()

    async def fetch_candles(
        self,
        timeframe: str,
        *,
        count: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[RawCandle]:
        if not self._key:
            raise ProviderAuthError("TWELVEDATA_API_KEY non configurata")
        params: dict[str, str | int] = {
            "symbol": self._symbol,
            "interval": INTERVALS[timeframe],
            "timezone": "UTC",
            "order": "ASC",
            "outputsize": min(count or MAX_OUTPUT, MAX_OUTPUT),
        }
        if start:
            params["start_date"] = start.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")
        if end:
            params["end_date"] = end.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")
        if count is not None and (start or end):
            params.pop("outputsize")
        await self._throttle()
        try:
            r = await self._client.get(
                "/time_series", params=params, headers={"Authorization": f"apikey {self._key}"}
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"rete: {type(exc).__name__}") from exc
        return self.parse(r)

    @staticmethod
    def parse(r: httpx.Response) -> list[RawCandle]:
        if r.status_code in (401, 403):
            raise ProviderAuthError(f"HTTP {r.status_code}")
        if r.status_code == 429:
            raise ProviderRateLimited("HTTP 429", retry_after=60)
        try:
            body = r.json()
        except ValueError as exc:
            raise ProviderError(f"risposta non JSON (HTTP {r.status_code})") from exc
        if isinstance(body, dict) and body.get("status") == "error":
            code, msg = body.get("code"), str(body.get("message", ""))[:200]
            if code in (401, 403):
                raise ProviderAuthError(msg)
            if code == 429:
                raise ProviderRateLimited(msg, retry_after=60)
            if code == 400 and "no data" in msg.lower():
                return []
            raise ProviderError(f"code={code}: {msg}")
        if r.status_code >= 400 or not isinstance(body, dict) or "values" not in body:
            raise ProviderError(f"risposta inattesa (HTTP {r.status_code})")
        out: list[RawCandle] = []
        try:
            for v in body["values"]:
                ts = datetime.strptime(
                    v["datetime"][:19].replace("T", " ") + "+0000", "%Y-%m-%d %H:%M:%S%z"
                )  # Twelve Data è richiesto in UTC (timezone=UTC nella richiesta)
                out.append(
                    RawCandle(
                        ts_open=ts.replace(tzinfo=UTC),
                        open=Decimal(v["open"]),
                        high=Decimal(v["high"]),
                        low=Decimal(v["low"]),
                        close=Decimal(v["close"]),
                        volume=int(float(v.get("volume", 0) or 0)),
                        complete=None,
                    )
                )
        except (KeyError, ValueError, InvalidOperation, TypeError) as exc:
            raise ProviderError(f"formato candela non valido: {type(exc).__name__}") from exc
        return sorted(out, key=lambda c: c.ts_open)

    async def aclose(self) -> None:
        await self._client.aclose()
