"""Interfaccia unica verso i fornitori di dati: cambiare provider = una classe."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from davicash.data.types import ProviderError, Quote, RawCandle


class DataProvider(ABC):
    name: str
    #: True solo se il provider fornisce davvero bid/ask (altrimenti fetch_quote non è usato).
    supports_bid_ask: bool = False

    @abstractmethod
    async def fetch_candles(
        self,
        timeframe: str,
        *,
        count: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[RawCandle]:
        """Candele in ordine crescente. Può includere l'ultima candela in formazione."""

    async def fetch_quote(self) -> Quote:
        raise ProviderError(f"{self.name} non fornisce prezzi bid/ask")

    async def aclose(self) -> None:  # pragma: no cover - default no-op
        return None


def build_provider(name: str) -> DataProvider:
    from davicash.core.config import get_settings

    s = get_settings()
    if name == "twelvedata":
        from davicash.data.twelvedata import TwelveDataProvider

        return TwelveDataProvider(api_key=s.twelvedata_api_key, symbol=s.symbol)
    if name == "oanda":
        from davicash.data.oanda import OandaProvider

        return OandaProvider(
            token=s.oanda_api_token, account_id=s.oanda_account_id, symbol=s.symbol
        )
    raise ValueError(f"provider sconosciuto: {name}")
