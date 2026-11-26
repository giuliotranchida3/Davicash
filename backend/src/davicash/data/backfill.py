"""CLI: python -m davicash.data.backfill --days 30 (storico M1 + timeframe superiori)."""

import argparse
import asyncio
from datetime import timedelta

from davicash.core.config import get_settings
from davicash.core.db import dispose_engine, get_sessionmaker
from davicash.data.ingestion import Ingestor
from davicash.data.market_hours import utcnow
from davicash.data.provider import build_provider


async def main(days: int) -> None:
    s = get_settings()
    provider = build_provider(s.data_provider)
    try:
        now = utcnow()
        n = await Ingestor(provider, get_sessionmaker(), s.symbol).backfill(
            now - timedelta(days=days), now, now
        )
        print(f"{provider.name}: {n} candele M1 salvate (ultimi {days} giorni)")
    finally:
        await provider.aclose()
        await dispose_engine()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    asyncio.run(main(ap.parse_args().days))
