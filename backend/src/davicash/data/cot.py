"""COT (Commitments of Traders) - CFTC, Disaggregated Futures Only, GOLD - COMMODITY EXCHANGE INC. (cod. 088691).

DATO OSSERVATO ma con limiti da dichiarare sempre:
- riguarda i FUTURES COMEX oro (GC), NON il mercato spot/CFD XAU/USD;
- fotografia di MARTEDÌ, pubblicata il venerdì (ritardo >= 3 giorni): non è un dato intraday;
- le categorie sono aggregati di operatori classificati dalla CFTC, non singole banche o fondi.
Fonte: https://publicreporting.cftc.gov (dataset Socrata 72hh-3qpy), gratuita, senza chiave.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import httpx

from davicash.data.types import ProviderError

BASE_URL = "https://publicreporting.cftc.gov"
DATASET = "72hh-3qpy"
GOLD_CODE = "088691"

# categoria -> (campo long, campo short, campo spread | None, campo change long, change short)
CATEGORIES: dict[str, tuple[str, str, str | None, str, str]] = {
    "producer_merchant": (
        "prod_merc_positions_long",
        "prod_merc_positions_short",
        None,
        "change_in_prod_merc_long",
        "change_in_prod_merc_short",
    ),
    "swap_dealers": (
        "swap_positions_long_all",
        "swap__positions_short_all",
        "swap__positions_spread_all",
        "change_in_swap_long_all",
        "change_in_swap_short_all",
    ),
    "managed_money": (
        "m_money_positions_long_all",
        "m_money_positions_short_all",
        "m_money_positions_spread",
        "change_in_m_money_long_all",
        "change_in_m_money_short_all",
    ),
    "other_reportables": (
        "other_rept_positions_long",
        "other_rept_positions_short",
        "other_rept_positions_spread",
        "change_in_other_rept_long",
        "change_in_other_rept_short",
    ),
    "non_reportable": (
        "nonrept_positions_long_all",
        "nonrept_positions_short_all",
        None,
        "change_in_nonrept_long_all",
        "change_in_nonrept_short_all",
    ),
}


@dataclass(frozen=True, slots=True)
class CotRow:
    report_date: date
    market_code: str
    open_interest: int
    change_open_interest: int
    categories: dict[str, dict[str, int | None]]  # long, short, spread, change_long, change_short
    totals: dict[str, int]  # tot_rept_long/short, nonrept_long/short


def _i(row: dict[str, Any], key: str) -> int:
    try:
        return int(float(row[key]))
    except (KeyError, ValueError, TypeError) as exc:
        raise ProviderError(f"campo COT mancante o non numerico: {key}") from exc


def parse_row(row: dict[str, Any]) -> CotRow:
    try:
        d = datetime.fromisoformat(str(row["report_date_as_yyyy_mm_dd"])[:10]).date()
    except (KeyError, ValueError) as exc:
        raise ProviderError("data del report COT non valida") from exc
    cats: dict[str, dict[str, int | None]] = {}
    for name, (lg, sh, sp, cl, cs) in CATEGORIES.items():
        cats[name] = {
            "long": _i(row, lg),
            "short": _i(row, sh),
            "spread": _i(row, sp) if sp else None,
            "change_long": _i(row, cl),
            "change_short": _i(row, cs),
        }
    return CotRow(
        report_date=d,
        market_code=str(row.get("cftc_contract_market_code", GOLD_CODE)).strip(),
        open_interest=_i(row, "open_interest_all"),
        change_open_interest=_i(row, "change_in_open_interest_all"),
        categories=cats,
        totals={
            "tot_rept_long": _i(row, "tot_rept_positions_long_all"),
            "tot_rept_short": _i(row, "tot_rept_positions_short"),
            "nonrept_long": _i(row, "nonrept_positions_long_all"),
            "nonrept_short": _i(row, "nonrept_positions_short_all"),
        },
    )


def parse_rows(rows: list[dict[str, Any]]) -> list[CotRow]:
    return sorted((parse_row(r) for r in rows), key=lambda r: r.report_date)


class CftcProvider:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client or httpx.AsyncClient(base_url=BASE_URL, timeout=30)

    async def fetch(self, weeks: int = 60) -> list[CotRow]:
        params = {
            "cftc_contract_market_code": GOLD_CODE,
            "$order": "report_date_as_yyyy_mm_dd DESC",
            "$limit": str(weeks),
        }
        try:
            r = await self._client.get(f"/resource/{DATASET}.json", params=params)
        except httpx.HTTPError as exc:
            raise ProviderError(f"rete: {type(exc).__name__}") from exc
        if r.status_code != 200:
            raise ProviderError(f"CFTC HTTP {r.status_code}")
        try:
            data = r.json()
        except ValueError as exc:
            raise ProviderError("risposta CFTC non JSON") from exc
        if not isinstance(data, list):
            raise ProviderError("risposta CFTC inattesa")
        return parse_rows(data)

    async def aclose(self) -> None:
        await self._client.aclose()


# ---------------- metriche derivate ----------------
def net(c: dict[str, int | None]) -> int:
    return int(c["long"] or 0) - int(c["short"] or 0)


def percentile_rank(value: float, history: list[float]) -> float:
    """Percentuale di osservazioni storiche <= value (0-100). INTERPRETAZIONE statistica, non un dato CFTC."""
    return 100.0 * sum(1 for h in history if h <= value) / len(history) if history else 50.0


def derive(rows: list[CotRow], lookback: int = 52) -> dict[str, Any]:
    """Posizionamento per categoria: net, % dell'OI, variazione, percentile sulle ultime `lookback` settimane."""
    if not rows:
        return {}
    last = rows[-1]
    win = rows[-lookback:]
    cats: dict[str, Any] = {}
    for name, c in last.categories.items():
        nets = [float(net(r.categories[name])) for r in win]
        n_now = net(c)
        pr = percentile_rank(n_now, nets)
        cats[name] = {
            "long": c["long"],
            "short": c["short"],
            "spread": c["spread"],
            "net": n_now,
            "net_pct_oi": 100.0 * n_now / last.open_interest if last.open_interest else None,
            "change_net": int(c["change_long"] or 0) - int(c["change_short"] or 0),
            "percentile_52w": pr,
            "weeks_in_percentile": len(nets),
            "extreme": "long" if pr >= 90 else "short" if pr <= 10 else None,
        }
    prev_oi = last.open_interest - last.change_open_interest
    return {
        "report_date": last.report_date.isoformat(),
        "open_interest": last.open_interest,
        "change_open_interest": last.change_open_interest,
        "change_open_interest_pct": 100.0 * last.change_open_interest / prev_oi
        if prev_oi
        else None,
        "categories": cats,
    }
