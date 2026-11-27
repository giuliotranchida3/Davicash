"""Spread: calcolo da bid/ask, stati, allargamenti, feed non disponibile. Dati sintetici di TEST."""

from datetime import UTC, datetime, timedelta

from davicash.analysis.spread import SpreadTracker, to_pips, to_points, trading_day

T0 = datetime(2026, 3, 4, 10, 0, tzinfo=UTC)


def tracker(**kw) -> SpreadTracker:
    return SpreadTracker(source="test-provider", **kw)


def feed(tr: SpreadTracker, n: int, spread: float = 0.30, start: datetime = T0) -> datetime:
    t = start
    for _ in range(n):
        assert tr.add(t, 2000.0, 2000.0 + spread)
        t += timedelta(seconds=10)
    return t - timedelta(seconds=10)


def test_conversion_points_and_pips():
    assert to_points(0.30) == 30.0
    assert to_pips(0.30) == 3.0
    assert to_points(0.05) == 5.0


def test_spread_is_ask_minus_bid_and_declares_source():
    tr = tracker()
    last = feed(tr, 25, 0.30)
    s = tr.snapshot(last, feed_ok=True)
    assert s["current"]["usd"] == 0.3 and s["current"]["points"] == 30.0
    assert s["source"] == "test-provider" and "0.01 USD" in s["convention"]
    assert s["state"] == "normal" and s["samples"] == 25


def test_incoherent_quotes_are_rejected_not_used():
    tr = tracker()
    assert not tr.add(T0, 2000.0, 1999.0)  # ask < bid
    assert not tr.add(T0, 0.0, 1.0)
    assert not tr.add(T0, -1.0, 1.0)
    assert tr.rejected == 3 and not tr.samples
    assert tr.snapshot(T0, feed_ok=True)["state"] == "unavailable"


def test_duplicate_timestamp_is_ignored():
    tr = tracker()
    assert tr.add(T0, 2000.0, 2000.3)
    assert not tr.add(T0, 2000.0, 2000.9)  # stessa quotazione, il provider non è avanzato
    assert len(tr.samples) == 1


def test_baseline_in_construction_never_blocks():
    tr = tracker(min_samples=20)
    last = feed(tr, 5, 0.30)
    tr.add(last + timedelta(seconds=10), 2000.0, 2003.0)  # picco enorme ma baseline assente
    s = tr.snapshot(last + timedelta(seconds=10), feed_ok=True)
    assert s["state"] == "learning"


def test_elevated_and_critical_thresholds_vs_median():
    for spread, expected in (
        (0.55, "normal"),
        (0.60, "elevated"),
        (0.89, "elevated"),
        (0.90, "critical"),
    ):
        tr = tracker(warn_mult=2.0, block_mult=3.0)
        last = feed(tr, 30, 0.30)
        t = last + timedelta(seconds=10)
        tr.add(t, 2000.0, 2000.0 + spread)
        assert tr.snapshot(t, feed_ok=True)["state"] == expected, spread


def test_sudden_widening_detected_only_when_elevated_and_jump_vs_previous():
    tr = tracker()
    last = feed(tr, 30, 0.30)
    t = last + timedelta(seconds=10)
    tr.add(t, 2000.0, 2001.0)  # 1.00 vs 0.30
    s = tr.snapshot(t, feed_ok=True)
    assert s["widening"] is True and s["change"]["usd"] == 0.7
    # spread alto ma già alto nel campione precedente: non è un "improvviso" allargamento
    t2 = t + timedelta(seconds=10)
    tr.add(t2, 2000.0, 2001.05)
    assert tr.snapshot(t2, feed_ok=True)["widening"] is False


def test_session_max_and_average_are_tracked_per_trading_day():
    tr = tracker()
    last = feed(tr, 25, 0.30)
    t = last + timedelta(seconds=10)
    tr.add(t, 2000.0, 2000.8)
    s = tr.snapshot(t, feed_ok=True)
    assert s["session_max"]["usd"] == 0.8
    assert s["average"]["usd"] > 0.3
    # nuova giornata di trading (dopo le 17:00 New York): il massimo riparte
    nxt = datetime(2026, 3, 4, 23, 0, tzinfo=UTC)  # 18:00 New York (EST)
    assert trading_day(T0) != trading_day(nxt)
    tr.add(nxt, 2000.0, 2000.3)
    s2 = tr.snapshot(nxt, feed_ok=True)
    assert s2["session_max"]["usd"] == 0.3


def test_trading_day_follows_us_daylight_saving():
    # 20:59 UTC: 16:59 New York con ora legale (EDT) -> ancora la stessa giornata; 21:00 UTC -> nuova
    d1 = trading_day(datetime(2026, 7, 1, 20, 59, tzinfo=UTC))
    d2 = trading_day(datetime(2026, 7, 1, 21, 0, tzinfo=UTC))
    assert d1 != d2
    # con ora solare (EST) il cambio è alle 22:00 UTC
    assert trading_day(datetime(2026, 1, 12, 21, 59, tzinfo=UTC)) == trading_day(
        datetime(2026, 1, 12, 21, 0, tzinfo=UTC)
    )
    assert trading_day(datetime(2026, 1, 12, 22, 0, tzinfo=UTC)) != trading_day(
        datetime(2026, 1, 12, 21, 59, tzinfo=UTC)
    )


def test_feed_not_available_hides_current_and_keeps_last_known():
    tr = tracker()
    last = feed(tr, 25, 0.30)
    s = tr.snapshot(last, feed_ok=False, unavailable_reason="feed interrotto")
    assert s["state"] == "unavailable" and s["label"] == "FEED NON DISPONIBILE"
    assert s["current"] is None  # il vecchio valore NON è presentato come attuale
    assert s["last_known"]["usd"] == 0.3 and s["last_update"] == last.isoformat()
    assert "average" not in s and s["reason"] == "feed interrotto"


def test_stale_quotes_become_unavailable_even_if_feed_flag_ok():
    tr = tracker(stale_after_s=120)
    last = feed(tr, 25, 0.30)
    s = tr.snapshot(last + timedelta(seconds=300), feed_ok=True)
    assert s["state"] == "unavailable" and s["current"] is None
    assert s["last_known_age_s"] == 300.0


def test_no_quotes_at_all_declares_reason_from_caller():
    tr = tracker()
    s = tr.snapshot(T0, feed_ok=True, unavailable_reason="il provider non fornisce bid/ask")
    assert s["state"] == "unavailable" and s["reason"] == "il provider non fornisce bid/ask"
    assert s["last_update"] is None and s["last_known"] is None


def test_minute_aggregates_are_closed_only_when_minute_changes():
    tr = tracker()
    tr.add(T0, 2000.0, 2000.2)
    tr.add(T0 + timedelta(seconds=20), 2000.0, 2000.4)
    assert tr.pop_closed_minutes() == []
    tr.add(T0 + timedelta(seconds=70), 2000.0, 2000.3)
    (agg,) = tr.pop_closed_minutes()
    assert agg.n == 2 and abs(agg.avg - 0.3) < 1e-9 and agg.min == 0.2 and agg.max == 0.4
    assert tr.pop_closed_minutes() == []


def test_warm_restores_baseline_after_restart():
    from davicash.analysis.spread import MinuteAgg

    rows = [
        MinuteAgg(T0 + timedelta(minutes=i), 6, 0.3, 0.3, 0.3, 2000.0, 2000.3) for i in range(25)
    ]
    tr = tracker(min_samples=20)
    tr.warm(rows)
    t = T0 + timedelta(minutes=25)
    tr.add(t, 2000.0, 2000.3)
    assert tr.snapshot(t, feed_ok=True)["state"] == "normal"


def test_warm_never_discards_live_samples_and_does_not_use_system_clock():
    """Regressione: warm() senza righe salvate cancellava le quotazioni appena ricevute."""
    from davicash.analysis.spread import MinuteAgg

    tr = tracker()
    tr.add(T0, 2000.0, 2000.3)
    tr.warm([])
    assert len(tr.samples) == 1
    old = [
        MinuteAgg(T0 - timedelta(minutes=i), 5, 0.3, 0.3, 0.3, 2000.0, 2000.3) for i in range(1, 6)
    ]
    tr.warm(old)
    assert len(tr.samples) == 6 and tr.samples[-1][0] == T0
    assert [t for t, _ in tr.samples] == sorted(t for t, _ in tr.samples)
