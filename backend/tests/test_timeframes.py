from datetime import UTC, datetime, timedelta

from davicash.data.market_hours import is_market_open
from davicash.data.timeframes import aggregate_all, bucket_bounds
from fakes import candle


def utc(*a):
    return datetime(*a, tzinfo=UTC)


def test_market_hours():
    assert not is_market_open(utc(2026, 1, 10, 12))  # sabato
    assert not is_market_open(utc(2026, 1, 11, 21, 59))  # domenica prima delle 17 ET (22:00 UTC)
    assert is_market_open(utc(2026, 1, 11, 22, 0))  # domenica 17:00 ET
    assert is_market_open(utc(2026, 1, 13, 12))  # martedì
    assert not is_market_open(utc(2026, 1, 13, 22, 30))  # pausa 17-18 ET (inverno)
    assert is_market_open(utc(2026, 1, 13, 23, 0))
    assert not is_market_open(utc(2026, 1, 16, 22, 0))  # venerdì 17:00 ET: chiuso
    assert not is_market_open(utc(2026, 7, 14, 21, 30))  # pausa in ora legale (21-22 UTC)
    assert is_market_open(utc(2026, 7, 14, 22, 0))


def test_bucket_basic():
    s, e = bucket_bounds(utc(2026, 1, 13, 10, 17, 42), "M15")
    assert (s, e) == (utc(2026, 1, 13, 10, 15), utc(2026, 1, 13, 10, 30))
    assert bucket_bounds(utc(2026, 1, 13, 10, 17), "H1")[0] == utc(2026, 1, 13, 10)


def test_d1_h4_anchored_to_ny_1700():
    # inverno: 17:00 ET = 22:00 UTC; estate: 21:00 UTC
    assert bucket_bounds(utc(2026, 1, 13, 10), "D1") == (utc(2026, 1, 12, 22), utc(2026, 1, 13, 22))
    assert bucket_bounds(utc(2026, 7, 14, 10), "D1") == (utc(2026, 7, 13, 21), utc(2026, 7, 14, 21))
    assert bucket_bounds(utc(2026, 1, 13, 1), "H4") == (utc(2026, 1, 12, 22), utc(2026, 1, 13, 2))
    assert bucket_bounds(utc(2026, 1, 13, 21), "H4")[1] == utc(2026, 1, 13, 22)


def test_dst_day_last_h4_bucket_ends_at_session_end():
    # 8 marzo 2026: scatta l'ora legale, la sessione 7->8 marzo dura 23 ore
    s, e = bucket_bounds(utc(2026, 3, 8, 20, 30), "H4")
    d1s, d1e = bucket_bounds(utc(2026, 3, 8, 20, 30), "D1")
    assert d1e - d1s == timedelta(hours=23)
    assert e == d1e and e - s == timedelta(hours=3)


def test_aggregate_ohlc_and_only_closed_buckets():
    start = utc(2026, 1, 13, 10, 0)
    m1 = [candle(start + timedelta(minutes=i), price=str(100 + i)) for i in range(7)]
    now = utc(2026, 1, 13, 10, 7)
    aggs = [a for a in aggregate_all(m1, now, ("M5",))]
    assert len(aggs) == 1  # il bucket 10:05-10:10 non è chiuso
    a = aggs[0]
    assert a.ts_open == start and a.n_source == 5 and a.n_expected == 5 and a.complete
    assert a.open == m1[0].open and a.close == m1[4].close
    assert a.high == max(c.high for c in m1[:5]) and a.low == min(c.low for c in m1[:5])


def test_aggregate_flags_incomplete_bucket():
    start = utc(2026, 1, 13, 10, 0)
    m1 = [candle(start + timedelta(minutes=i)) for i in (0, 1, 4)]  # mancano 2 minuti su 5
    a = aggregate_all(m1, utc(2026, 1, 13, 11), ("M5",))[0]
    assert (a.n_source, a.n_expected, a.complete) == (3, 5, False)


def test_expected_excludes_closed_market_minutes():
    # H1 22:00-23:00 UTC di martedì in inverno = pausa: 0 minuti attesi
    m1 = [candle(utc(2026, 1, 13, 22, 5))]
    a = aggregate_all(m1, utc(2026, 1, 14, 0), ("H1",))[0]
    assert a.n_expected == 0
