"""CLI: python -m davicash.analysis.run [--history] [--window 3000]"""

import argparse
import asyncio

from davicash.analysis.service import AnalysisService
from davicash.core.config import get_settings
from davicash.core.db import dispose_engine, get_sessionmaker


async def main(history: bool, window: int | None) -> None:
    s = get_settings()
    counts = await AnalysisService(get_sessionmaker(), s.symbol).run(history=history, window=window)
    print("nuovi eventi per timeframe:", counts)
    await dispose_engine()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", action="store_true", help="salva gli eventi di tutta la finestra")
    ap.add_argument("--window", type=int, default=None)
    a = ap.parse_args()
    asyncio.run(main(a.history, a.window))
