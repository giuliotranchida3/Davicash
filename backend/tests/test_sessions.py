"""Sessioni, Killzone, overlap, aperture e ora legale. Candele SINTETICHE di test (non prezzi di mercato)."""

from datetime import UTC, datetime, timedelta

from davicash.analysis.sessions import build_sessions


def U(y, mo, d, h=0, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


def flat_bars(t0, t1, step=5, price=100.0):
    out, t, k = [], t0, 0
    while t < t1:
        p = price + (k % 10) * 0.1  # lieve variazione: high/low distinti
        out.append((t, p, p + 0.2, p - 0.2, p + 0.05))
        t += timedelta(minutes=step)
        k += 1
    return out


def sess(res, key, day):
    return next(s for s in res["sessions"] if s["key"] == key and s["local_date"] == day)


def build(t0, t1, bars=None, now=None):
    return build_sessions(bars or [], now or t1, t0, t1, 5)


# ---------- orari delle tre sessioni ----------
def test_session_times_in_winter_utc():
    r = build(U(2026, 1, 12), U(2026, 1, 14))  # lun-mar, tutti in ora solare
    assert (
        sess(r, "tokyo", "2026-01-12")["start"] == U(2026, 1, 12, 0).isoformat()
    )  # 09:00 JST = 00:00 UTC
    assert sess(r, "tokyo", "2026-01-12")["end"] == U(2026, 1, 12, 9).isoformat()
    assert sess(r, "london", "2026-01-12")["start"] == U(2026, 1, 12, 8).isoformat()
    assert sess(r, "london", "2026-01-12")["end"] == U(2026, 1, 12, 17).isoformat()
    assert sess(r, "newyork", "2026-01-12")["start"] == U(2026, 1, 12, 13).isoformat()  # 08:00 EST
    assert sess(r, "newyork", "2026-01-12")["end"] == U(2026, 1, 12, 22).isoformat()


def test_local_labels_weekday_and_zone_abbreviation():
    r = build(U(2026, 1, 12), U(2026, 1, 14))
    s = sess(r, "london", "2026-01-12")
    assert (
        s["weekday"] == "Lun" and s["start_local"] == "08:00 GMT" and s["end_local"] == "17:00 GMT"
    )
    assert sess(r, "newyork", "2026-01-13")["weekday"] == "Mar"
    assert sess(r, "newyork", "2026-01-13")["start_local"] == "08:00 EST"
    assert sess(r, "tokyo", "2026-01-13")["start_local"] == "09:00 JST"


def test_no_sessions_on_weekends():
    r = build(U(2026, 1, 9), U(2026, 1, 13))  # ven-mar: sab/dom esclusi
    days = {s["local_date"] for s in r["sessions"]}
    assert "2026-01-10" not in days and "2026-01-11" not in days
    assert {"2026-01-09", "2026-01-12"} <= days


def test_killzone_times_and_market_opens():
    r = build(U(2026, 1, 12), U(2026, 1, 13))
    kz = {k["key"]: k for k in r["killzones"] if k["start"].startswith("2026-01-12")}
    assert (
        kz["london"]["start"] == U(2026, 1, 12, 8).isoformat()
        and kz["london"]["end"] == U(2026, 1, 12, 11).isoformat()
    )
    assert kz["newyork"]["start"] == U(2026, 1, 12, 13).isoformat()
    assert kz["tokyo"]["start_local"] == "09:00 JST" and kz["tokyo"]["end_local"] == "11:00 JST"
    mo = {m["key"]: m for m in r["market_opens"] if m["ts"].startswith("2026-01-12")}
    assert (
        mo["london"]["ts"] == U(2026, 1, 12, 8).isoformat() and "europeo" in mo["london"]["label"]
    )
    assert (
        mo["newyork"]["ts"] == U(2026, 1, 12, 14, 30).isoformat()
        and "americano" in mo["newyork"]["label"]
    )  # 09:30 EST


# ---------- ora legale ----------
def test_london_open_shifts_by_one_hour_when_uk_goes_to_bst():
    # UK: ora legale dal 29/03/2026; venerdì 27/03 GMT, lunedì 30/03 BST
    r = build(U(2026, 3, 26), U(2026, 3, 31))
    assert sess(r, "london", "2026-03-27")["start"] == U(2026, 3, 27, 8).isoformat()
    assert sess(r, "london", "2026-03-30")["start"] == U(2026, 3, 30, 7).isoformat()
    assert sess(r, "london", "2026-03-30")["start_local"] == "08:00 BST"


def test_new_york_open_shifts_when_us_goes_to_edt():
    # USA: ora legale dall'08/03/2026; venerdì 06/03 EST, lunedì 09/03 EDT
    r = build(U(2026, 3, 5), U(2026, 3, 11))
    assert sess(r, "newyork", "2026-03-06")["start"] == U(2026, 3, 6, 13).isoformat()
    assert sess(r, "newyork", "2026-03-09")["start"] == U(2026, 3, 9, 12).isoformat()
    assert sess(r, "newyork", "2026-03-09")["start_local"] == "08:00 EDT"


def test_tokyo_has_no_daylight_saving():
    r = build(U(2026, 1, 12), U(2026, 7, 14))
    assert sess(r, "tokyo", "2026-01-12")["start"][11:16] == "00:00"
    assert sess(r, "tokyo", "2026-07-14")["start"][11:16] == "00:00"


def test_overlap_duration_changes_in_the_weeks_us_and_uk_switch_on_different_dates():
    r = build(U(2026, 2, 1), U(2026, 4, 5))
    ov = {o["start"][:10]: o for o in r["overlaps"]}
    assert ov["2026-03-03"]["minutes"] == 4 * 60  # inverno: 13:00-17:00 UTC
    assert ov["2026-03-03"]["start"] == U(2026, 3, 3, 13).isoformat()
    assert ov["2026-03-10"]["minutes"] == 5 * 60  # USA già in EDT, UK ancora GMT: 12:00-17:00
    assert ov["2026-03-10"]["start"] == U(2026, 3, 10, 12).isoformat()
    assert ov["2026-03-31"]["minutes"] == 4 * 60  # entrambi in ora legale: 12:00-16:00
    assert ov["2026-03-31"]["start"] == U(2026, 3, 31, 12).isoformat()


# ---------- massimo / minimo / range osservati ----------
def test_session_high_low_range_are_observed_from_candles():
    t0, t1 = U(2026, 1, 12, 0), U(2026, 1, 12, 23)
    bars = flat_bars(t0, t1)
    # un picco e un minimo noti dentro Londra (08:00-17:00 UTC)
    bars = [(t, o, h, lo, c) for (t, o, h, lo, c) in bars]
    bars[120] = (
        bars[120][0],
        100.0,
        110.0,
        99.8,
        100.0,
    )  # 10:00 UTC: solo Londra (Tokyo finisce alle 09:00)
    bars[150] = (bars[150][0], 100.0, 100.3, 90.0, 100.0)  # 12:30 UTC: dentro Londra
    r = build(t0, t1, bars)
    ld = sess(r, "london", "2026-01-12")
    assert ld["high"] == 110.0 and ld["low"] == 90.0 and ld["range"] == 20.0
    assert ld["coverage"] == 1.0 and ld["status"] == "closed"
    tk = sess(r, "tokyo", "2026-01-12")
    assert tk["high"] < 110.0 and tk["low"] > 90.0  # il picco di Londra non finisce in Tokyo


def test_missing_data_gives_none_not_invented_values():
    r = build(U(2026, 1, 12), U(2026, 1, 13), bars=[])
    s = sess(r, "london", "2026-01-12")
    assert s["high"] is None and s["low"] is None and s["range"] is None and s["coverage"] == 0.0
    assert all(o["price"] is None for o in r["opens"]["midnight"])


def test_active_session_is_marked_partial_and_active():
    t0 = U(2026, 1, 12, 0)
    now = U(2026, 1, 12, 10)
    r = build_sessions(flat_bars(t0, now), now, t0, U(2026, 1, 12, 23), 5)
    ld = sess(r, "london", "2026-01-12")
    assert ld["status"] == "active" and 0 < ld["coverage"] < 1
    assert "london" in r["active_sessions"] and "LONDRA Killzone" in r["active_killzones"]
    assert sess(r, "newyork", "2026-01-12")["status"] == "upcoming"
    assert r["overlap_active"] is False
    r2 = build_sessions(
        flat_bars(t0, U(2026, 1, 12, 15)), U(2026, 1, 12, 15), t0, U(2026, 1, 12, 23), 5
    )
    assert r2["overlap_active"] is True  # 13:00-17:00 UTC


# ---------- aperture ----------
def test_midnight_daily_and_weekly_opens():
    # settimana: dom 17:00 NY = 22:00 UTC (inverno)
    t0, t1 = U(2026, 1, 11, 21), U(2026, 1, 13, 12)
    bars = [
        (U(2026, 1, 11, 22) + timedelta(minutes=5 * k), 2000 + k, 2001 + k, 1999 + k, 2000.5 + k)
        for k in range(400)
    ]
    r = build(t0, t1, bars)
    wk = r["opens"]["weekly"]
    assert len(wk) == 1 and wk[0]["ts"] == U(2026, 1, 11, 22).isoformat() and wk[0]["price"] == 2000
    assert wk[0]["weekday"] == "Dom" and wk[0]["local"] == "17:00 EST"
    mid = r["opens"]["midnight"]  # 00:00 NY = 05:00 UTC di lunedì 12
    m = next(x for x in mid if x["ts"] == U(2026, 1, 12, 5).isoformat())
    assert (
        m["price"] == 2000 + 84 and m["weekday"] == "Lun" and m["local"] == "00:00 EST"
    )  # 7h = 84 barre da 5 min
    daily = [d["ts"] for d in r["opens"]["daily"]]
    assert U(2026, 1, 11, 22).isoformat() in daily and U(2026, 1, 12, 22).isoformat() in daily


def test_midnight_open_reached_state_and_no_open_when_data_starts_late():
    t0, t1 = U(2026, 1, 12, 0), U(2026, 1, 12, 12)
    # prezzo parte a 2000 alle 05:00 UTC (midnight) e poi sale e non torna mai sotto: ma il suo range include 2000 (open)
    bars = [
        (
            U(2026, 1, 12, 5) + timedelta(minutes=5 * k),
            2000 + k * 0.5,
            2000.4 + k * 0.5,
            2000 + k * 0.5 - 0.1,
            2000.2 + k * 0.5,
        )
        for k in range(60)
    ]
    r = build(t0, t1, bars)
    m = next(x for x in r["opens"]["midnight"] if x["ts"] == U(2026, 1, 12, 5).isoformat())
    assert m["price"] == 2000
    late = build(
        t0, t1, [(U(2026, 1, 12, 9), 2005, 2006, 2004, 2005)]
    )  # primo dato 4 ore dopo: nessun prezzo
    m2 = next(x for x in late["opens"]["midnight"] if x["ts"] == U(2026, 1, 12, 5).isoformat())
    assert m2["price"] is None


def test_definitions_and_honest_note_are_exposed():
    r = build(U(2026, 1, 12), U(2026, 1, 13))
    assert (
        r["definitions"]["london"]["session"] == "08:00-17:00"
        and r["definitions"]["tokyo"]["tz"] == "Asia/Tokyo"
    )
    assert "non sono flussi" in r["note"]
