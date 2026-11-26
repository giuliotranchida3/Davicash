"""Doppi di test. I dati qui sono SINTETICI e servono solo a verificare la logica:
non rappresentano mai prezzi di mercato e non vengono usati fuori dai test."""

from datetime import datetime, timedelta
from decimal import Decimal

from davicash.data.provider import DataProvider
from davicash.data.types import ProviderError, Quote, RawCandle

UTC_MIN = timedelta(minutes=1)


def candle(ts: datetime, price: str = "100.00", spread: str = "0.50") -> RawCandle:
    p, d = Decimal(price), Decimal(spread)
    return RawCandle(ts, p, p + d, p - d, p + d / 2)


class FakeProvider(DataProvider):
    name = "fake"

    def __init__(self, candles: list[RawCandle] | None = None, bid_ask: bool = False) -> None:
        self.candles = candles or []
        self.supports_bid_ask = bid_ask
        self.error: Exception | None = None
        self.quote: Quote | None = None
        self.calls = 0

    async def fetch_candles(self, timeframe, *, count=None, start=None, end=None):
        self.calls += 1
        if self.error:
            raise self.error
        out = [
            c
            for c in self.candles
            if (start is None or c.ts_open >= start) and (end is None or c.ts_open < end)
        ]
        return out[-count:] if count else out

    async def fetch_quote(self) -> Quote:
        if self.error:
            raise self.error
        if self.quote is None:
            raise ProviderError("no quote")
        return self.quote
