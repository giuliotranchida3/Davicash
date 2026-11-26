"""Test di connessione al provider reale (nessuna scrittura su DB).

Uso: python -m davicash.data.check
Stampa provenienza, ultime candele M1 e, se disponibile, bid/ask.
"""

import asyncio

from davicash.core.config import get_settings
from davicash.data.market_hours import is_market_open, utcnow
from davicash.data.provider import build_provider
from davicash.data.types import ProviderError


async def main() -> int:
    s = get_settings()
    p = build_provider(s.data_provider)
    now = utcnow()
    print(
        f"provider={p.name} symbol={s.symbol} bid_ask={p.supports_bid_ask} "
        f"market_open={is_market_open(now)} now={now.isoformat()}"
    )
    try:
        candles = await p.fetch_candles("M1", count=5)
        for c in candles:
            print(f"  M1 {c.ts_open.isoformat()} O={c.open} H={c.high} L={c.low} C={c.close}")
        if not candles:
            print("  nessuna candela restituita")
        if p.supports_bid_ask:
            q = await p.fetch_quote()
            print(f"  quote {q.ts.isoformat()} bid={q.bid} ask={q.ask} mid={q.mid}")
    except ProviderError as exc:
        print(f"ERRORE {type(exc).__name__}: {exc}")
        return 1
    finally:
        await p.aclose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
