import pytest

from davicash.analysis.smc.fvg import find_fvgs
from davicash.analysis.smc.liquidity import liquidity
from davicash.analysis.smc.orderblocks import find_order_blocks
from davicash.analysis.smc.params import SMCParams
from davicash.analysis.smc.structure import smc_structure
from davicash.analysis.smc.swings import find_swings
from tahelp import bar, candles, from_closes, path

P = SMCParams()
BULL_FVG = [
    bar(0, 99, 100, 98, 99.5),
    bar(1, 99.5, 102, 99.4, 101.8),
    bar(2, 101.8, 103, 101, 102.5),
]


def fvg(bars, atr=1.0):
    z, ev = find_fvgs(bars, [atr] * len(bars), "M15", P)
    idx = {b.ts: i for i, b in enumerate(bars)}
    return z, [(idx[e.ts], e.kind) for e in ev]


# ---------------- FVG ----------------
def test_bullish_fvg_price_size_and_open_state():
    z, ev = fvg(BULL_FVG)
    assert len(z) == 1 and (z[0].bottom, z[0].top, z[0].direction, z[0].state) == (
        100,
        101,
        "bull",
        "open",
    )
    assert z[0].details["size"] == 1 and z[0].fill_pct == 0 and ev == [(2, "fvg_bull")]
    assert z[0].anchor_ts == BULL_FVG[1].ts and z[0].formed_ts == BULL_FVG[2].ts


def test_bearish_fvg():
    bars = [
        bar(0, 101, 102, 100, 100.5),
        bar(1, 100.5, 100.6, 98, 98.2),
        bar(2, 98.2, 99.0, 97, 97.5),
    ]
    z, _ = fvg(bars)
    assert (z[0].bottom, z[0].top, z[0].direction) == (99.0, 100, "bear")


def test_no_gap_when_wicks_touch_or_overlap():
    touch = [
        BULL_FVG[0],
        BULL_FVG[1],
        bar(2, 101.8, 103, 100.0, 102.5),
    ]  # low[2] == high[0]: nessun gap
    assert fvg(touch)[0] == []


def test_min_size_filter():
    small = [
        BULL_FVG[0],
        BULL_FVG[1],
        bar(2, 101.8, 103, 100.05, 102.5),
    ]  # ampiezza 0.05 < 0.10 ATR
    assert fvg(small)[0] == []
    assert len(fvg(small, atr=0.4)[0]) == 1  # con ATR piccolo supera la soglia


def test_fvg_partial_then_mitigated():
    bars = [
        *BULL_FVG,
        bar(3, 102.5, 103, 100.6, 101.0),
        bar(4, 101.0, 101.5, 100.7, 101.2),
        bar(5, 101.2, 101.4, 99.8, 100.0),
    ]
    z, ev = fvg(bars)
    assert z[0].state == "mitigated" and z[0].fill_pct == 1.0 and z[0].closed_ts == bars[5].ts
    assert ev == [(2, "fvg_bull"), (3, "fvg_partial_bull"), (5, "fvg_mitigated_bull")]


def test_fvg_partial_fill_percentage_and_no_shrink():
    bars = [*BULL_FVG, bar(3, 102.5, 103, 100.6, 101.0), bar(4, 101.0, 101.5, 100.9, 101.2)]
    z, _ = fvg(bars)
    assert (
        z[0].state == "partial" and z[0].fill_pct == pytest.approx(0.4) and z[0].closed_ts is None
    )


def test_fvg_not_touched_by_exact_edge():
    bars = [*BULL_FVG, bar(3, 102.5, 103, 101.0, 102.0)]  # low == top: non entra
    assert fvg(bars)[0][0].state == "open"


def test_fvg_filled_in_one_bar_emits_mitigated_only():
    bars = [*BULL_FVG, bar(3, 102.5, 103, 99.9, 100.5)]
    assert fvg(bars)[1] == [(2, "fvg_bull"), (3, "fvg_mitigated_bull")]


# ---------------- liquidità ----------------
def liq(bars, atr=1.0):
    sw = find_swings(bars, 2)
    ev, zs = liquidity(bars, [atr] * len(bars), sw, "M15", P)
    idx = {b.ts: i for i, b in enumerate(bars)}
    return [(idx[e.ts], e.kind) for e in ev], ev, zs


def test_equal_highs_and_lows_and_sweep_reclaim_same_bar():
    b = from_closes(path([100, 105, 101, 105, 101, 103]))
    x = b[-1]
    b += [bar(len(b), x.c, 106.0, x.c - 0.5, 104.0)] + from_closes(
        [103, 102, 101], start=len(b) + 1
    )
    got, ev, zs = liq(b)
    assert (15, "equal_highs") in got and (19, "equal_lows") in got
    assert (20, "sweep_high") in got and (20, "sweep_reclaim_high") in got
    s = next(e for e in ev if e.kind == "sweep_reclaim_high")
    assert s.details["bars_to_reclaim"] == 0 and s.details["level"] == pytest.approx(105.1)
    eqh = next(z for z in zs if z.kind == "eqh")
    assert eqh.state == "swept" and eqh.top == eqh.bottom == pytest.approx(105.1)


def test_equal_lows_sweep_low():
    got, *_ = liq(from_closes(path([100, 95, 99, 95, 99, 93, 97])))
    assert (
        (15, "equal_lows") in got and (22, "sweep_low") in got and (25, "sweep_reclaim_low") in got
    )


def test_equal_tolerance_boundary():
    def eq(second_peak):
        b = from_closes(path([100, 105, 101, second_peak, 101]))
        return any(k == "equal_highs" for _, k in liq(b)[0])

    assert eq(104.95)  # secondo picco 105.05 vs 105.10: delta 0.05 <= 0.10 ATR
    assert not eq(104.7)  # delta 0.40 > 0.10 ATR
    # un secondo picco OLTRE il primo livello lo spazza (sweep) invece di formare "uguali"
    b = from_closes(path([100, 105, 101, 105.05, 101]))
    kinds = [k for _, k in liq(b)[0]]
    assert "sweep_high" in kinds and "equal_highs" not in kinds


def test_equal_requires_min_gap_and_no_exceed_between():
    tight = from_closes([100, 104, 105, 104, 105, 104, 100, 99, 98])  # troppo vicini (< 3 barre)
    assert not any(k == "equal_highs" for _, k in liq(tight)[0])
    exceeded = from_closes(path([100, 105, 101, 108, 101, 105, 101]))  # tra i due 105 c'è un 108
    assert not any(k == "equal_highs" and i == 15 for i, k in liq(exceeded)[0])


def test_sweep_without_reclaim_in_window_has_no_reclaim_event():
    b = from_closes(path([100, 105, 101, 103]))
    b += [bar(len(b), 103, 106, 102.9, 105.9)] + from_closes([105.9] * 4 + [104], start=len(b) + 1)
    got, *_ = liq(b)
    assert (12, "sweep_high") in got and not any(k == "sweep_reclaim_high" for _, k in got)


def test_one_sweep_event_for_several_pools_same_bar():
    b = from_closes(path([100, 105, 101, 104, 102, 103]))
    b += [bar(len(b), 103, 107, 102.9, 106.5)]
    _got, ev, _ = liq(b)
    s = [e for e in ev if e.kind == "sweep_high"]
    assert len(s) == 1 and len(s[0].details["pools"]) == 2
    assert s[0].details["level_min"] == pytest.approx(104.1) and s[0].details[
        "level_max"
    ] == pytest.approx(105.1)


# ---------------- order block ----------------
BASE = [105, 106, 107, 108, 109, 110, 108, 106, 104, 102, 100, 102, 104, 106, 108, 110, 112]
SPK = {5: (0.3, 0), 10: (0, 0.3)}


def obs(closes, spikes=SPK, atr=1.0):
    bars = candles(closes, spikes)
    a = [atr] * len(bars)
    _, br, _ = smc_structure(bars, a, find_swings(bars, 2), "M15", P)
    fz, _ = find_fvgs(bars, a, "M15", P)
    zs, ev = find_order_blocks(bars, a, br, fz, "M15", P)
    idx = {b.ts: i for i, b in enumerate(bars)}
    return zs, [(idx[e.ts], e.kind) for e in ev], idx


def test_bullish_order_block_exact_prices():
    zs, ev, idx = obs(BASE)
    assert len(zs) == 1 and ev == [(16, "ob_bull")]
    z = zs[0]
    assert (z.direction, z.state, idx[z.anchor_ts]) == ("bull", "active", 10)
    assert (z.bottom, z.top) == (pytest.approx(99.5), pytest.approx(102.2))
    assert z.details["trigger"] == "bos" and z.details["impulse_atr"] == pytest.approx(12.5)


def test_bearish_order_block_mirror():
    zs, ev, _ = obs([210 - c for c in BASE], {5: (0, 0.3), 10: (0.3, 0)})
    z = zs[0]
    assert ev == [(16, "ob_bear")] and (z.bottom, z.top) == (
        pytest.approx(107.8),
        pytest.approx(110.5),
    )


def test_ob_retest_marks_mitigated_and_counts_once_per_visit():
    zs, ev, _ = obs(BASE + [108, 104, 101.5, 101.0, 105, 104, 101.0])
    assert zs[0].state == "mitigated" and zs[0].retest_count == 2
    assert [e for e in ev if e[1] == "ob_retest_bull"] == [
        (19, "ob_retest_bull"),
        (23, "ob_retest_bull"),
    ]


def test_ob_invalidated_by_close_beyond_distal_side():
    zs, ev, _ = obs(BASE + [108, 104, 99, 100])
    ob = next(z for z in zs if z.direction == "bull")
    assert ob.state == "invalidated" and (19, "ob_invalidated_bull") in ev
    wick = obs(BASE + [108, 104, 100.0, 103])[0][
        0
    ]  # chiusura 100.0 >= 99.5 (bottom): non invalidata
    assert wick.state == "mitigated"


def test_no_ob_when_impulse_too_small_or_not_confirmed():
    assert obs(BASE, atr=20.0)[0] == []  # impulso 12.5 < 1.0 x ATR 20
    assert obs(BASE[:-1] + [110.1])[0] == []  # nessun BOS confermato


def test_ob_needs_opposite_candle_near_origin():
    up_only = [
        100,
        101,
        102,
        103,
        104,
        103,
        102,
        101,
        100,
        99,
        98,
        99,
        100,
        101,
        102,
        103,
        104,
        106,
    ]
    zs, *_ = obs(up_only, {})
    for z in zs:  # ogni OB trovato deve coincidere con una candela opposta
        assert z.top > z.bottom
