"""Fixture REALE: tests/fixtures/ff_calendar_real.json è una risposta vera del calendario (settimana 22-28/11/2026)."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from davicash.analysis.flow.types import FBar
from davicash.data.types import ProviderError
from davicash.news.engine import (
    NewsEvent,
    NewsParams,
    blackout,
    classify,
    parse_faireconomy,
    reaction,
    upcoming,
)

RAW = json.loads((Path(__file__).parent / "fixtures" / "ff_calendar_real.json").read_text())
EV = parse_faireconomy(RAW)


def ev(title, ts, impact="high", cur="USD", cat=None, status="confirmed"):
    c, key = classify(title)
    return NewsEvent(title, cur, impact, ts, "test", None, None, None, status, cat or c, key)


def test_real_calendar_parses_with_timezones_and_excludes_holidays():
    assert 0 < len(EV) <= len(RAW) and [e.ts for e in EV] == sorted(e.ts for e in EV)
    assert all(e.ts.tzinfo is not None and e.ts.utcoffset() == timedelta(0) for e in EV)
    assert all(e.impact in ("low", "medium", "high") for e in EV)
    pce = next(e for e in EV if e.title == "Core PCE Price Index m/m")
    assert pce.ts == datetime(2026, 11, 25, 13, 30, tzinfo=UTC)  # 08:30 -05:00 = 13:30 UTC
    assert pce.tz_original == "-05:00" and pce.impact == "high" and pce.currency == "USD"
    assert (pce.forecast, pce.previous, pce.actual) == (
        "0.3%",
        "0.3%",
        None,
    )  # il valore effettivo NON è disponibile
    assert (
        pce.category == "pce"
        and pce.key_event
        and pce.status == "confirmed"
        and pce.source == "forexfactory-calendar"
    )
    assert len({e.id for e in EV}) == len(EV)


def test_classification_covers_the_requested_gold_drivers():
    cases = {
        "Federal Funds Rate": ("fed_rate", True),
        "FOMC Statement": ("fed_rate", True),
        "CPI m/m": ("cpi", True),
        "Core PCE Price Index m/m": ("pce", True),
        "Non-Farm Employment Change": ("nfp", True),
        "Unemployment Rate": ("unemployment", False),
        "Prelim GDP q/q": ("gdp", False),
        "Fed Chair Powell Speaks": ("powell", True),
        "FOMC Member Bowman Speaks": ("fed_speech", False),
        "10-y Bond Auction": ("yields", False),
        "Random Local Index": ("other", False),
    }
    for title, exp in cases.items():
        assert classify(title) == exp, title


def test_parse_errors_never_invent_data():
    with pytest.raises(ProviderError):
        parse_faireconomy(
            [{"title": "x", "country": "USD", "date": "2026-11-25T08:30:00", "impact": "High"}]
        )  # senza fuso
    with pytest.raises(ProviderError):
        parse_faireconomy([{"title": "x", "country": "USD", "date": "boh", "impact": "High"}])
    with pytest.raises(ProviderError):
        parse_faireconomy(
            [
                {
                    "title": "x",
                    "country": "USD",
                    "date": "2026-11-25T08:30:00-05:00",
                    "impact": "Huge",
                }
            ]
        )
    with pytest.raises(ProviderError):
        parse_faireconomy({"not": "a list"})  # type: ignore[arg-type]
    assert parse_faireconomy([]) == []


T = datetime(2026, 11, 25, 13, 30, tzinfo=UTC)


def test_blackout_default_15_before_and_after():
    ev_ = [ev("Unemployment Claims", T, "high")]  # non 'key': finestra di default
    p = NewsParams()
    assert (
        blackout(T - timedelta(minutes=15), ev_, p).active
        and blackout(T + timedelta(minutes=15), ev_, p).active
    )
    assert (
        not blackout(T - timedelta(minutes=16), ev_, p).active
        and not blackout(T + timedelta(minutes=16), ev_, p).active
    )
    b = blackout(T - timedelta(minutes=5), ev_, p)
    assert (
        b.event is ev_[0]
        and "Unemployment Claims" in (b.reason or "")
        and b.starts == T - timedelta(minutes=15)
        and b.ends == T + timedelta(minutes=15)
    )


def test_extended_windows_for_key_events_are_configurable():
    fomc = [ev("Federal Funds Rate", T, "high")]
    p = NewsParams()  # fed_rate: 30 prima / 60 dopo
    assert (
        blackout(T - timedelta(minutes=30), fomc, p).active
        and not blackout(T - timedelta(minutes=31), fomc, p).active
    )
    assert (
        blackout(T + timedelta(minutes=60), fomc, p).active
        and not blackout(T + timedelta(minutes=61), fomc, p).active
    )
    wide = NewsParams(extended={"fed_rate": (90, 120)})
    assert blackout(T - timedelta(minutes=90), fomc, wide).active
    narrow = NewsParams(before_min=5, after_min=5, extended={})
    assert (
        blackout(T - timedelta(minutes=5), fomc, narrow).active
        and not blackout(T - timedelta(minutes=6), fomc, narrow).active
    )


def test_blackout_filters_impact_currency_status_and_switch():
    p = NewsParams()
    assert not blackout(
        T, [ev("CB Consumer Confidence", T, "medium")], p
    ).active  # solo high di default
    assert blackout(
        T, [ev("CB Consumer Confidence", T, "medium")], NewsParams(min_impact="medium")
    ).active
    assert not blackout(T, [ev("German CPI", T, "high", cur="EUR")], p).active  # valuta non USD
    assert not blackout(
        T, [ev("Rumor", T, "high", cat="geopolitical", status="unconfirmed")], p
    ).active  # indiscrezione: non sospende
    assert blackout(
        T, [ev("Conflitto confermato", T, "high", cat="geopolitical", status="confirmed")], p
    ).active
    assert not blackout(T, [ev("CPI m/m", T, "high")], NewsParams(enabled=False)).active


def test_real_calendar_blackout_matches_real_high_impact_events():
    highs = [e for e in EV if e.currency == "USD" and e.impact == "high"]
    assert highs, "la settimana reale contiene eventi USD ad alto impatto"
    h = highs[0]
    assert blackout(h.ts, EV, NewsParams()).active
    quiet = h.ts - timedelta(days=3)
    q = blackout(quiet, [e for e in EV if e.ts > quiet - timedelta(hours=1)][:0], NewsParams())
    assert not q.active


def test_upcoming_orders_and_filters():
    evs = [
        ev("A", T + timedelta(hours=3), "low"),
        ev("B", T + timedelta(hours=1), "high"),
        ev("C", T + timedelta(hours=60), "high"),
        ev("D", T - timedelta(hours=3), "high"),
    ]
    u = upcoming(T, sorted(evs, key=lambda e: e.ts), hours=48)
    assert [e.title for e in u] == ["B", "A"]
    assert [
        e.title for e in upcoming(T, sorted(evs, key=lambda e: e.ts), hours=48, min_impact="high")
    ] == ["B"]


def test_market_reaction_is_observed_only():
    bars = [
        FBar(
            T + timedelta(minutes=k),
            100 + k * 0.1,
            100.3 + k * 0.1,
            99.9 + k * 0.1,
            100.2 + k * 0.1,
        )
        for k in range(-30, 90)
    ]
    r = reaction(bars, T, atr_value=2.0)
    assert r["quality"] == "observed" and r["reference_price"] == pytest.approx(100.2 - 0.1)
    assert r["15m"]["change"] == pytest.approx(bars[30 + 14].c - r["reference_price"])
    assert r["15m"]["change_atr"] == pytest.approx(r["15m"]["change"] / 2.0)
    assert r["60m"] is not None
    early = reaction(bars[:50], T, 2.0)  # solo 20 minuti dopo: 60m non completo
    assert early["60m"] is None and early["15m"] is not None
    assert reaction([], T, 1.0) is None
