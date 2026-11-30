"""Moduli puri del Radar: livelli HTF, bias MTF, volatilità, correlazione, slippage, snapshot, correzioni del punteggio.
Tutti i dati sono SINTETICI di test (non prezzi di mercato)."""

import math
from datetime import UTC, datetime, timedelta

import pytest

from davicash.analysis.flow.types import FBar
from davicash.analysis.sessions import killzone_state, session_label
from davicash.radar.adjust import RadarCtx, radar_adjust
from davicash.radar.bias import alignment_for, mtf_bias
from davicash.radar.correlation import macro_view, pearson, supports
from davicash.radar.levels import htf_levels, midnight_open_price, trading_week
from davicash.radar.slippage import signed, slippage_stats
from davicash.radar.snapshot import snapshot_id
from davicash.radar.view import build_view
from davicash.radar.volatility import market_regime, percentile_rank, session_behaviour, vol_regime
from davicash.trading.context import MarketContext
from davicash.trading.params import RadarParams
from trhelp import mk_state

U = lambda y, mo, d, h=0, mi=0: datetime(y, mo, d, h, mi, tzinfo=UTC)


# ---------------- A: sessioni / Killzone ----------------
def test_killzone_state_active_and_post_killzone():
    en = {"tokyo": True, "london": True, "newyork": True}
    s = killzone_state(U(2026, 1, 13, 9, 0), en, 180)  # 09:00 UTC = 09:00 GMT: Londra in Killzone
    assert "london" in s["active"] and s["killzone_active"] == ["london"] and not s["post_killzone"]
    s = killzone_state(
        U(2026, 1, 13, 12, 0), en, 180
    )  # Killzone Londra finita alle 11:00 (60 min fa); NY KZ non ancora
    assert (
        s["killzone_active"] == [] and s["post_killzone"] and s["minutes_since_killzone_end"] == 60
    )
    s = killzone_state(U(2026, 1, 13, 20, 0), en, 180)  # molte ore dopo la Killzone NY (16:00 UTC)
    assert not s["post_killzone"] and s["minutes_since_killzone_end"] == 240


def test_disabled_sessions_are_ignored():
    en = {"tokyo": False, "london": False, "newyork": True}
    s = killzone_state(U(2026, 1, 13, 9, 0), en, 180)
    assert s["active"] == [] and s["killzone_active"] == []


def test_session_label_overlap_and_off():
    assert session_label(U(2026, 1, 13, 14, 0)) == "overlap"
    assert session_label(U(2026, 1, 13, 9, 30)) == "london"
    assert session_label(U(2026, 1, 13, 3, 0)) == "tokyo"
    assert session_label(U(2026, 1, 13, 23, 0)) == "off"
    assert session_label(U(2026, 1, 10, 12, 0)) == "off"  # sabato


# ---------------- C: livelli HTF ----------------
def day_bars(day0, hi, lo, n=96):
    """barre M15 di un giorno di trading (dal rollover 22:00 UTC del giorno prima), con massimo/minimo noti"""
    out = []
    for k in range(n):
        t = day0 + timedelta(minutes=15 * k)
        h, low = 100.5, 99.5
        if k == 10:
            h = hi
        if k == 20:
            low = lo
        out.append(FBar(t, 100, h, low, 100, 0))
    return out


def test_pdh_pdl_and_week_levels_with_consumed_state():
    # lun 12/01 22:00 UTC = inizio giornata di trading di martedì 13; domenica 11/01 22:00 inizio lunedì 12
    mon = day_bars(U(2026, 1, 11, 22), 110.0, 90.0)  # giornata di lunedì 12/01
    tue = day_bars(U(2026, 1, 12, 22), 105.0, 95.0, n=40)  # martedì 13/01 (in corso)
    r = htf_levels(mon + tue, price=100.0, atr=2.0)
    lv = {x["key"]: x for x in r["levels"]}
    assert lv["PDH"]["price"] == 110.0 and lv["PDL"]["price"] == 90.0
    assert not lv["PDH"]["consumed"] and not lv["PDL"]["consumed"]
    assert (
        lv["PDH"]["distance"] == -10.0
        and lv["PDH"]["distance_atr"] == -5.0
        and lv["PDH"]["side"] == "sopra il prezzo"
    )
    assert lv["PDL"]["side"] == "sotto il prezzo"
    # oggi il prezzo supera il PDH: liquidità consumata, con orario
    tue2 = day_bars(U(2026, 1, 12, 22), 111.0, 95.0, n=40)
    r2 = htf_levels(mon + tue2, 100.0, 2.0)
    pdh = next(x for x in r2["levels"] if x["key"] == "PDH")
    assert pdh["consumed"] and pdh["consumed_ts"] and "consumata" in pdh["status"]


def test_week_levels_use_previous_trading_week():
    wk1 = day_bars(U(2026, 1, 4, 22), 120.0, 80.0, n=96 * 5)  # settimana di trading del 05-09/01
    wk2 = day_bars(U(2026, 1, 11, 22), 105.0, 95.0, n=96 * 2)  # settimana corrente (lun-mar)
    r = htf_levels(wk1 + wk2, 100.0, 2.0)
    lv = {x["key"]: x for x in r["levels"]}
    assert lv["PWH"]["price"] == 120.0 and lv["PWL"]["price"] == 80.0
    assert (
        trading_week(U(2026, 1, 11, 22))
        == trading_week(U(2026, 1, 12, 10))
        != trading_week(U(2026, 1, 11, 21))
    )


def test_levels_without_history_declare_reason():
    r = htf_levels(day_bars(U(2026, 1, 12, 22), 101, 99, n=10), 100.0, 1.0)
    assert not r["available"] and "insufficiente" in r["reason"]
    assert not htf_levels([], 100.0, 1.0)["available"]


def test_midnight_open_price_and_missing_data():
    bars = [
        FBar(U(2026, 1, 13, 5) + timedelta(minutes=15 * k), 2000 + k, 2001 + k, 1999, 2000, 0)
        for k in range(10)
    ]
    assert midnight_open_price(bars, U(2026, 1, 13, 7)) == 2000  # 00:00 NY = 05:00 UTC
    late = [FBar(U(2026, 1, 13, 9), 2005, 2006, 2004, 2005, 0)]
    assert midnight_open_price(late, U(2026, 1, 13, 10)) is None  # primo dato 4 ore dopo


# ---------------- C: bias MTF ----------------
def ctx(m15, h1, h4):
    """m15/h1/h4 = (trend, side) con side 'above'|'below' rispetto all'EMA21"""
    states = {}
    for tf, (tr, side) in (("M15", m15), ("H1", h1), ("H4", h4)):
        st = mk_state(tf, n=120, close=100.0, ema=99.0 if side == "above" else 101.0, trend=tr)
        states[tf] = st
    return MarketContext(states)


T = U(2026, 9, 1)  # dopo l'ultima barra di tutti gli stati sintetici: ogni TF ha 120 barre chiuse


def test_bias_per_timeframe_and_alignment_example_from_spec():
    c = ctx(
        ("bull", "above"), ("bull", "above"), (None, "above")
    )  # M15 rialzista, H1 rialzista, H4 neutro
    r = mtf_bias(c, T, ("M15", "H1", "H4"))
    assert [x["bias"] for x in r["tfs"]] == ["bull", "bull", "neutral"]
    assert r["direction"] == "bull" and r["alignment"] == pytest.approx(2 / 3, abs=1e-3)  # 66%
    assert alignment_for(r, "bull") == pytest.approx(2 / 3) and alignment_for(r, "bear") == 0.0


def test_bias_trend_against_ema_is_neutral_and_ties_have_no_alignment():
    c = ctx(
        ("bull", "below"), ("bear", "below"), ("bull", "above")
    )  # M15: trend su ma sotto EMA -> neutro
    r = mtf_bias(c, T, ("M15", "H1", "H4"))
    assert [x["bias"] for x in r["tfs"]] == ["neutral", "bear", "bull"]
    assert r["direction"] == "neutral" and r["alignment"] == 0.0


def test_bias_needs_at_least_two_timeframes():
    st = {"M15": mk_state("M15", n=120, close=100.0, ema=99.0, trend="bull")}
    r = mtf_bias(MarketContext(st), T, ("M15", "H1", "H4"))
    assert not r["available"] and r["alignment"] is None and alignment_for(r, "bull") is None


# ---------------- D: volatilità ----------------
def test_percentile_rank_and_classes():
    vals = [float(i) for i in range(1, 101)]  # 1..100
    assert percentile_rank(vals, 50) == 49.5 and percentile_rank(vals, 100) == 99.5
    assert percentile_rank([5.0] * 50, 5.0) == 50.0  # serie piatta: né bassa né estrema
    series = vals[:]
    for cur, cls in ((10, "low"), (50, "normal"), (85, "high"), (97, "extreme")):
        s = series + [float(cur)]
        r = vol_regime(s, len(s) - 1, 1000, 20, 80, 95)
        # la finestra include il valore corrente: il rango riflette tutta la storia
        assert r["available"] and r["class"] == cls, (cur, r)


def test_vol_regime_unavailable_without_history():
    assert not vol_regime([None] * 50, 49, 1000, 20, 80, 95)["available"]
    r = vol_regime([1.0] * 30, 29, 1000, 20, 80, 95)
    assert not r["available"] and "storico insufficiente" in r["reason"]


def test_market_regime_trend_range_mixed():
    trend = [100 + i for i in range(60)]
    zig = [100 + (1 if i % 2 else -1) for i in range(60)]
    assert market_regime(trend)["regime"] == "trend" and market_regime(zig)["regime"] == "range"
    assert not market_regime([1.0] * 10)["available"]


def test_session_behaviour_descriptive_with_n():
    mk = lambda d, o, c, rng, cov=1.0, st="closed": {
        "key": "london",
        "status": st,
        "coverage": cov,
        "open": o,
        "close": c,
        "range": rng,
    }
    inst = [mk(i, 100, 101, 2.0) for i in range(8)] + [
        mk(9, 100, 99, 4.0),
        mk(10, 100, 99, 4.0, cov=0.3),
        mk(11, 100, 105, 9, st="active"),
    ]
    b = session_behaviour(inst, days=10)["london"]
    assert (
        b["n"] == 9 and b["up_days"] == 8 and b["down_days"] == 1 and b["tendency"] == "rialzista"
    )  # esclude coverage bassa e sessione in corso
    assert b["avg_range"] == pytest.approx((8 * 2 + 4) / 9, abs=1e-3)
    assert session_behaviour([], 10) == {}


# ---------------- E: correlazione macro ----------------
def series(values, t0=None, step=15):
    t0 = t0 or U(2026, 1, 12)
    return [(t0 + timedelta(minutes=step * i), v) for i, v in enumerate(values)]


def wave(n, f, a=1.0, base=100.0, phase=0.0):
    return [base + a * math.sin(i * f + phase) + 0.01 * i for i in range(n)]


def test_pearson_known_values_and_degenerate_cases():
    x = [float(i) for i in range(20)]
    assert pearson(x, [2 * v + 1 for v in x]) == pytest.approx(1.0)
    assert pearson(x, [-v for v in x]) == pytest.approx(-1.0)
    assert pearson(x, [5.0] * 20) is None and pearson([1.0] * 5, [2.0] * 5) is None


def test_inverse_relation_is_detected_and_coherent():
    g = wave(600, 0.21)
    d = [200 - (v - 100) * 1.0 for v in g]  # DXY speculare all'oro
    mv = macro_view("DXY", series(g), series(d), (16, 96, 480), 0.3)
    assert mv["available"] and mv["expected"] == "inversa" and mv["corr"]["480"] < -0.9
    assert mv["status"] in ("coherent", "divergence")


def test_divergence_when_short_term_relation_flips():
    n = 600
    g = wave(n, 0.21)
    gr = [g[i] / g[i - 1] - 1 for i in range(1, n)]
    # rendimenti del DXY: opposti a quelli dell'oro per 503 barre, uguali nelle ultime 96 (nessun salto artificiale)
    dr = [-r if i < 503 else r for i, r in enumerate(gr)]
    d2 = [100.0]
    for r in dr:
        d2.append(d2[-1] * (1 + r))
    mv = macro_view("DXY", series(g), series(d2), (16, 96, 480), 0.3)
    assert mv["expected"] == "inversa" and mv["corr"]["96"] > 0.3 and mv["status"] == "divergence"
    assert "breve" in mv["detail"]


def test_not_significant_correlation_gives_no_indication():
    import random

    rnd = random.Random(7)
    g = [100 + rnd.random() for _ in range(600)]
    o = [50 + rnd.random() for _ in range(600)]
    mv = macro_view("US10Y", series(g), series(o), (16, 96, 480), 0.5)
    assert mv["status"] == "neutral" and mv["expected"] is None and supports(mv, True) is None


def test_missing_source_is_pending_connection_not_invented():
    mv = macro_view("DXY", series(wave(100, 0.2)), None, (16, 96, 480), 0.3)
    assert not mv["available"] and mv["status"] == "pending_connection"
    assert not macro_view("DXY", series(wave(100, 0.2)), [], (16, 96, 480), 0.3)["available"]


def test_supports_follows_expected_relation():
    base = {"available": True, "expected": "inversa", "direction": "giù"}
    assert (
        supports(base, True) == "support" and supports(base, False) == "contrary"
    )  # DXY giù, relazione inversa: oro su
    assert supports({**base, "direction": "su"}, True) == "contrary"
    assert supports({**base, "expected": "diretta", "direction": "su"}, True) == "support"
    assert supports({**base, "direction": "fermo"}, True) is None


# ---------------- E: slippage ----------------
def test_signed_slippage_positive_is_worse():
    assert signed("BUY", 100.0, 100.3, "entry") == pytest.approx(0.3)  # pagato di più
    assert signed("BUY", 100.0, 99.9, "entry") == pytest.approx(-0.1)  # miglioramento
    assert signed("SELL", 100.0, 99.7, "entry") == pytest.approx(0.3)
    assert signed("BUY", 98.0, 97.9, "stop") == pytest.approx(
        0.1
    )  # stop eseguito più in basso = peggio
    assert signed("SELL", 102.0, 102.2, "stop") == pytest.approx(0.2)


def test_slippage_stats_mean_max_by_session_and_simulated_label():
    rec = lambda s, sess, req, ex: {
        "ts": "t",
        "session": sess,
        "direction": "BUY",
        "kind": "entry",
        "requested": req,
        "executed": ex,
        "source": "simulated",
    }
    st = slippage_stats(
        [rec(1, "london", 100, 100.2), rec(2, "london", 100, 100.4), rec(3, "newyork", 100, 100.0)]
    )
    assert st["count"] == 3 and st["mean"] == pytest.approx(0.2) and st["max"] == pytest.approx(0.4)
    assert (
        st["by_session"]["london"]["mean"] == pytest.approx(0.3)
        and st["by_session"]["newyork"]["n"] == 1
    )
    assert (
        st["source"] == "simulated"
        and "SIMULATO" in st["state"]
        and "non è slippage reale" in st["state"]
    )
    assert not slippage_stats([])["available"]


# ---------------- snapshot ----------------
def test_snapshot_id_is_deterministic_and_content_sensitive():
    a = {"x": 1, "y": [1, 2, {"z": 3}]}
    assert snapshot_id(a) == snapshot_id(
        {"y": [1, 2, {"z": 3}], "x": 1}
    )  # ordine delle chiavi irrilevante
    assert snapshot_id(a) != snapshot_id({"x": 2, "y": [1, 2, {"z": 3}]})
    assert len(snapshot_id(a)) == 40


# ---------------- correzioni del punteggio ----------------
def view(**over):
    v = {
        "asof": "x",
        "price": 100.0,
        "sessions": {
            "active": ["london"],
            "killzone_active": ["london"],
            "post_killzone": False,
            "minutes_since_killzone_end": None,
        },
        "vol": {
            "available": True,
            "atr": 2.0,
            "percentile": 50.0,
            "class": "normal",
            "label": "Volatilità normale",
        },
        "bias": {
            "available": True,
            "tfs": [
                {"tf": "M15", "bias": "bull", "label": "Rialzista"},
                {"tf": "H1", "bias": "bull", "label": "Rialzista"},
                {"tf": "H4", "bias": "neutral", "label": "Neutro"},
            ],
        },
        "levels": {
            "available": True,
            "levels": [
                {
                    "key": "PDH",
                    "kind": "high",
                    "price": 110.0,
                    "consumed": False,
                    "distance_atr": -5.0,
                },
                {
                    "key": "PDL",
                    "kind": "low",
                    "price": 90.0,
                    "consumed": False,
                    "distance_atr": 5.0,
                },
            ],
        },
        "macro": {"available": False},
        "slippage": {"available": False},
    }
    v.update(over)
    return v


def adj(v, d="bull", **p):
    return radar_adjust(RadarCtx(v, RadarParams(**p)), d)


def ids(a):
    return {c["id"]: c for c in a.checks}


def test_all_favourable_no_penalty_and_every_check_explained():
    a = adj(view())
    assert a.points == 0 and not a.blocks
    c = ids(a)
    assert set(c) == {"session", "volatility", "bias", "liquidity", "macro", "slippage"}
    assert all(x["detail"] for x in a.checks)
    assert (
        c["macro"]["status"] == "n/d" and c["slippage"]["status"] == "n/d"
    )  # dati assenti: dichiarati, nessun effetto


def test_session_filter_blocks_outside_enabled_sessions_and_post_killzone_penalizes():
    out = view(
        sessions={
            "active": [],
            "killzone_active": [],
            "post_killzone": False,
            "minutes_since_killzone_end": 500,
        }
    )
    assert adj(out).points == 0 and not adj(out).blocks  # filtro spento: nessun effetto
    a = adj(out, session_filter=True)
    assert a.blocks and "nessuna sessione abilitata attiva" in a.blocks[0]
    post = view(
        sessions={
            "active": ["london"],
            "killzone_active": [],
            "post_killzone": True,
            "minutes_since_killzone_end": 90,
        }
    )
    a = adj(post)
    assert (
        a.points == -5.0
        and ids(a)["session"]["status"] == "penalty"
        and "dopo la Killzone" in ids(a)["session"]["detail"]
    )


def test_volatility_low_extreme_and_block_option():
    mk = lambda cls: view(
        vol={"available": True, "atr": 2.0, "percentile": 99.0, "class": cls, "label": cls}
    )
    assert (
        adj(mk("low")).points == -5.0
        and adj(mk("extreme")).points == -10.0
        and adj(mk("high")).points == 0
    )
    a = adj(mk("extreme"), vol_extreme_block=True)
    assert a.blocks and a.points == 0 and ids(a)["volatility"]["status"] == "block"
    assert (
        ids(adj(view(vol={"available": False, "reason": "poco storico"})))["volatility"]["status"]
        == "n/d"
    )


def test_bias_penalty_only_when_aligned_share_is_below_threshold_and_never_a_bonus():
    assert adj(view()).points == 0  # 2/3 concordi con BUY: nessun bonus
    assert adj(view(), "bear").points == -8.0  # 0/2... nessun TF ribassista: sotto soglia
    assert adj(view(), "bear", bias_min_alignment=0.0).points == 0


def test_liquidity_consumed_on_target_side_penalizes():
    v = view(
        levels={
            "available": True,
            "levels": [
                {
                    "key": "PDH",
                    "kind": "high",
                    "price": 99.0,
                    "consumed": True,
                    "distance_atr": 0.5,
                },
                {
                    "key": "PDL",
                    "kind": "low",
                    "price": 90.0,
                    "consumed": False,
                    "distance_atr": 5.0,
                },
            ],
        }
    )
    a = adj(v)  # BUY: l'unico massimo è già sotto il prezzo e consumato
    assert a.points == -6.0 and "consumati" in ids(a)["liquidity"]["detail"]
    assert (
        ids(adj(v, "bear"))["liquidity"]["status"] == "ok"
    )  # SELL: il PDL è intatto davanti al prezzo


def test_macro_divergence_penalizes_once_per_contrary_instrument():
    contrary = {
        "available": True,
        "name": "DXY",
        "expected": "inversa",
        "direction": "su",
        "status": "divergence",
        "detail": "DXY: relazione inversa ma ...",
    }
    a = adj(view(macro={"dxy": contrary, "us10y": {"available": False}}))
    assert a.points == -5.0 and ids(a)["macro"]["status"] == "penalty"
    a = adj(view(macro={"dxy": contrary, "us10y": {**contrary, "name": "US10Y"}}))
    assert a.points == -10.0
    ok = {**contrary, "direction": "giù", "status": "coherent"}
    assert adj(view(macro={"dxy": ok, "us10y": {"available": False}})).points == 0
    assert ids(adj(view(macro={"dxy": contrary}), macro_enabled=False))["macro"]["status"] == "info"


def test_slippage_warning_and_total_penalty_cap():
    sl = {"available": True, "mean": 0.6, "source": "simulated", "state": "SIMULATO"}
    a = adj(view(slippage=sl))
    assert a.warnings and "simulato" in a.warnings[0] and a.points == 0
    bad = view(
        sessions={
            "active": ["london"],
            "killzone_active": [],
            "post_killzone": True,
            "minutes_since_killzone_end": 90,
        },
        vol={"available": True, "atr": 2.0, "percentile": 99, "class": "extreme", "label": "x"},
        levels={
            "available": True,
            "levels": [
                {"key": "PDH", "kind": "high", "price": 99.0, "consumed": True, "distance_atr": 1}
            ],
        },
        macro={
            "dxy": {
                "available": True,
                "name": "DXY",
                "expected": "inversa",
                "direction": "su",
                "status": "divergence",
                "detail": "d",
            }
        },
    )
    a = adj(bad, "bull", vol_extreme_penalty=20.0, post_kz_penalty=20.0)
    assert a.points == -30.0  # tetto


def test_build_view_from_context_is_as_of_and_declares_missing():
    c = ctx(("bull", "above"), ("bull", "above"), ("bull", "above"))
    v = build_view(c, T, RadarParams(), 60)
    assert (
        v["asof"] == T.isoformat()
        and v["bias"]["direction"] == "bull"
        and v["bias"]["alignment"] == 1.0
    )
    # ATR piatto: percentile 50, nessun falso «estremo»
    assert (
        v["vol"]["available"] and v["vol"]["class"] == "normal" and v["vol"]["percentile"] == 50.0
    )
    assert v["macro"]["available"] is False and "non collegati" in v["macro"]["reason"]
    assert set(v["sessions"]) >= {"active", "killzone_active", "allowed", "filter_on"}
    only = build_view(MarketContext({}), T, RadarParams(), 60)
    assert not only["bias"]["available"] and not only["levels"]["available"]
