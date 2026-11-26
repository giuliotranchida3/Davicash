from datetime import UTC, datetime, timedelta
from decimal import Decimal

from davicash.data.status import Connection, Freshness, evaluate
from davicash.data.types import RawCandle
from davicash.data.validation import missing_ranges, validate_candles
from fakes import candle

NOW = datetime(2026, 1, 13, 12, 0, tzinfo=UTC)  # martedì, mercato aperto


def test_validate_rejects_bad_and_dedups():
    ok = candle(NOW - timedelta(minutes=5))
    dup = candle(NOW - timedelta(minutes=5), price="100.10")
    bad_ohlc = RawCandle(
        NOW - timedelta(minutes=4), Decimal(10), Decimal(5), Decimal(9), Decimal(8)
    )
    future = candle(NOW + timedelta(minutes=30))
    neg = RawCandle(NOW - timedelta(minutes=3), Decimal(-1), Decimal(1), Decimal(-1), Decimal(1))
    unaligned = candle((NOW - timedelta(minutes=2)).replace(second=13))
    valid, rej = validate_candles([ok, dup, bad_ohlc, future, neg, unaligned], NOW)
    assert valid == [dup]
    assert {r.reason for r in rej} == {
        "OHLC incoerente",
        "timestamp nel futuro",
        "prezzo non positivo",
        "timestamp non allineato al minuto",
    }


def test_validate_spike_vs_previous_close():
    c = candle(NOW - timedelta(minutes=1), price="110")
    valid, rej = validate_candles([c], NOW, prev_close=Decimal(100))
    assert not valid and "salto" in rej[0].reason


def test_missing_ranges_skips_closed_market():
    t0 = datetime(2026, 1, 13, 21, 55, tzinfo=UTC)  # prima della pausa delle 22:00 UTC
    present = {t0 + timedelta(minutes=i) for i in (0, 1, 2, 3, 4, 70, 71)}
    r = missing_ranges(present, t0, t0 + timedelta(minutes=73))
    # 22:00-23:00 è pausa: nessun gap lì; mancano 23:01-23:04 (min 66..69) e 23:07 (72)... verifica esatta:
    assert r[0][0] == t0 + timedelta(minutes=65)  # 23:00 UTC
    assert all(a >= t0 + timedelta(minutes=65) for a, _ in r)


def _st(**kw):
    base = {
        "now": NOW,
        "last_success_at": NOW,
        "consecutive_failures": 0,
        "data_age_s": 10.0,
        "last_error": None,
        "fresh_max_age_s": 240,
    }
    return evaluate(**{**base, **kw})


def test_status_matrix():
    s = _st()
    assert (s.connection, s.freshness, s.market_open) == (
        Connection.CONNECTED,
        Freshness.FRESH,
        True,
    )
    assert s.tradable_data
    assert _st(data_age_s=500).freshness is Freshness.DELAYED
    d = _st(consecutive_failures=3, data_age_s=5)
    assert d.connection is Connection.DISCONNECTED and d.freshness is Freshness.DELAYED
    assert not d.tradable_data
    assert _st(consecutive_failures=2).connection is Connection.CONNECTED
    assert _st(last_success_at=None).connection is Connection.UNKNOWN
    assert _st(data_age_s=None).freshness is Freshness.NO_DATA
    sat = datetime(2026, 1, 10, 12, tzinfo=UTC)
    c = _st(now=sat, data_age_s=99999)
    assert c.freshness is Freshness.MARKET_CLOSED and not c.market_open and not c.tradable_data
