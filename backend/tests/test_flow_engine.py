"""Dati SINTETICI e dichiarati tali: verificano la logica, non rappresentano mercato."""

import random
from datetime import timedelta

import pytest

from davicash.analysis.flow.availability import availability
from davicash.analysis.flow.engine import analyze_flow
from davicash.analysis.flow.metrics import buy_pct, clv, cvd, est_delta, robust_z, volume_available
from davicash.analysis.flow.params import FlowParams
from davicash.analysis.flow.profile import volume_profile
from davicash.analysis.flow.types import FBar
from tahelp import T0


def fb(i, o, h, lo, c, v=0.0):
    return FBar(T0 + timedelta(minutes=15 * i), o, h, lo, c, v)


def flat(n, vol=None, start=0):
    """Barre neutre: range 10 attorno a 100, chiusura a metà (buy 50%), volume alternato 100/110."""
    return [
        fb(start + k, 100, 105, 95, 100, (100 if k % 2 else 110) if vol is None else vol)
        for k in range(n)
    ]


def kinds(r):
    return [(e.kind, e.ts) for e in r.events]


# ---------- metriche ----------
def test_clv_buy_pct_delta_exact():
    b = fb(0, 100, 110, 100, 107, 200)
    assert clv(b) == pytest.approx(0.4) and buy_pct(b) == pytest.approx(70.0)
    assert est_delta(b) == pytest.approx(80.0)  # 200 * 0.4
    assert clv(fb(0, 5, 5, 5, 5, 10)) is None and est_delta(fb(0, 5, 5, 5, 5, 10)) is None
    assert est_delta(fb(0, 100, 110, 100, 107, 0)) is None  # senza volume non esiste delta stimato


def test_robust_z_hand_computed():
    win = [100, 110] * 25  # mediana 105, MAD 5
    assert robust_z(140, win) == pytest.approx(35 / (1.4826 * 5))
    assert robust_z(105, [100] * 10) is None  # MAD = 0: non definito


def test_volume_available_and_cvd():
    assert not volume_available([fb(i, 1, 2, 0, 1, 0) for i in range(10)])
    assert volume_available(flat(10))
    bars = [
        fb(0, 100, 110, 100, 110, 10),
        fb(1, 100, 110, 100, 100, 10),
        fb(2, 100, 110, 100, 105, 10),
    ]
    assert cvd(bars) == [10.0, 0.0, 0.0]  # +10, -10, 0
    assert cvd([fb(0, 1, 2, 0, 1, 0)] * 3) == [None, None, None]


# ---------- eventi ----------
def test_insufficient_data():
    r = analyze_flow(flat(30), "M15")
    assert r.status == "insufficient_data" and r.events == []


def test_volume_spike_robust_z():
    bars = flat(80)
    bars[70] = fb(70, 100, 105, 95, 100, 140)  # z = 4.72
    bars[75] = fb(75, 100, 105, 95, 100, 115)  # z = 1.35: nessun evento
    r = analyze_flow(bars, "M15")
    sp = [e for e in r.events if e.kind == "volume_spike"]
    assert [e.ts for e in sp] == [bars[70].ts]
    assert (
        sp[0].details["z"] == pytest.approx(35 / (1.4826 * 5))
        and sp[0].details["volume_kind"] == "tick_volume"
    )
    assert sp[0].details["quality"]["volume"] == "observed" and sp[0].timeframe == "M15"


def test_buy_pressure_boundary_and_activity_filter():
    def run(close, vol):
        bars = flat(80)
        bars[70] = fb(70, 100, 105, 95, close, vol)
        return [e for e in analyze_flow(bars, "H1").events if e.kind.endswith("_pressure")]

    ev = run(102.0, 300)  # buy_pct 70.0 esatti, volume 2.86 x mediana
    assert [e.kind for e in ev] == ["buy_pressure"] and ev[0].direction == "bull"
    assert ev[0].details["buy_pct"] == pytest.approx(70.0) and ev[0].details[
        "sell_pct"
    ] == pytest.approx(30.0)
    assert ev[0].details["size_basis"] == "tick_volume" and ev[0].details[
        "size_ratio"
    ] == pytest.approx(300 / 105)
    assert ev[0].details["delta_estimate"] == pytest.approx(300 * 0.4)
    assert run(101.9, 300) == []  # 69% < 70%: nessuna pressione
    assert run(102.0, 105) == []  # volume normale: attività insufficiente
    sell = run(98.0, 300)  # buy 30% esatto -> pressione venditrice
    assert [e.kind for e in sell] == ["sell_pressure"] and sell[0].direction == "bear"
    assert sell[0].details["quality"]["pressure"] == "interpretation"
    assert sell[0].details["quality"]["buy_pct"] == "estimate"


def test_without_volume_pressure_uses_range_atr_and_declares_it():
    bars = flat(80, vol=0)
    bars[70] = fb(70, 100, 107, 93, 105, 0)  # range 14 = 1.4 ATR, buy_pct 85.7
    r = analyze_flow(bars, "M5")
    assert not r.snapshot["has_volume"] and r.snapshot["volume_kind"] == "none"
    p = [e for e in r.events if e.kind == "buy_pressure"]
    assert (
        len(p) == 1 and p[0].details["size_basis"] == "range_atr" and p[0].details["volume"] is None
    )
    assert (
        p[0].details["quality"]["volume"] == "unavailable"
        and p[0].details["quality"]["delta"] == "unavailable"
    )
    assert p[0].details["delta_estimate"] is None
    assert not [
        e for e in r.events if e.kind == "volume_spike"
    ]  # niente anomalie di volume senza volume


def test_range_expansion_is_observed_price_action():
    bars = flat(80)
    bars[70] = fb(70, 100, 130, 99, 125, 110)
    e = [x for x in analyze_flow(bars, "M15").events if x.kind == "range_expansion"]
    assert (
        len(e) == 1 and e[0].direction == "bull" and e[0].details["quality"]["range"] == "observed"
    )


def test_accumulation_and_distribution_candidates():
    def run(close):
        bars = [fb(k, 100, 101, 99, 100, 100) for k in range(55)]
        bars += [fb(k, 100, 101, 99, close, 100) for k in range(55, 80)]
        return [
            (e.kind, e.ts)
            for e in analyze_flow(bars, "M15").events
            if e.kind in ("accumulation_candidate", "distribution_candidate")
        ], bars

    acc, bars = run(100.8)
    assert acc == [("accumulation_candidate", bars[78].ts)]
    dist, bars = run(99.2)
    assert dist == [("distribution_candidate", bars[78].ts)]
    r = analyze_flow(run(100.8)[1], "M15")
    e = next(x for x in r.events if x.kind == "accumulation_candidate")
    assert (
        e.details["flow_ratio"] == pytest.approx(0.8)
        and e.details["quality"]["accumulation_distribution"] == "interpretation"
    )
    # nessuna accumulazione se il prezzo non è in consolidamento
    trend = [fb(k, 100 + k, 101 + k, 99 + k, 100.8 + k, 100) for k in range(80)]
    assert not [x for x in analyze_flow(trend, "M15").events if x.kind.endswith("_candidate")]


def walk(n, seed, with_volume=True):
    rng = random.Random(seed)
    p, out = 2000.0, []
    for i in range(n):
        o, c = p, p + rng.gauss(0, 2)
        h, lo = max(o, c) + abs(rng.gauss(0, 1)), min(o, c) - abs(rng.gauss(0, 1))
        v = (
            max(1.0, rng.gauss(500, 150)) * (4 if rng.random() < 0.03 else 1)
            if with_volume
            else 0.0
        )
        out.append(fb(i, o, h, lo, c, v))
        p = c
    return out


@pytest.mark.parametrize("with_volume", [True, False])
def test_no_lookahead_and_determinism(with_volume):
    bars = walk(600, 5, with_volume)
    full = analyze_flow(bars, "M15")
    assert len(full.events) > 20
    key = lambda e: (e.ts, e.kind, e.direction, repr(e.details))
    for k in (150, 300, 599):
        pre = analyze_flow(bars[:k], "M15")
        assert [key(e) for e in pre.events] == [
            key(e) for e in full.events if e.ts <= bars[k - 1].ts
        ]
    assert [key(e) for e in analyze_flow(bars, "M15").events] == [key(e) for e in full.events]
    assert all(e.details["volume_kind"] != "futures" for e in full.events)


# ---------- volume profile ----------
def bimodal(v=100.0):
    bars = [fb(i, 100.5, 101, 100, 100.5, v) for i in range(10)]
    bars += [fb(10 + i, 110.5, 111, 110, 110.5, v) for i in range(10)]
    bars += [fb(20, 100.5, 111, 100, 105, 20), fb(21, 105, 111, 100, 105, 20)]
    return bars


def test_profile_conserves_weight_and_finds_poc_hvn_lvn():
    p = volume_profile(bimodal(), FlowParams(profile_bins=22))
    assert p["basis"] == "tick_volume_estimate" and p["volume_kind"] == "tick_volume"
    assert sum(b["value"] for b in p["bins"]) == pytest.approx(2040.0)  # 20*100 + 2*20
    assert p["bin_size"] == pytest.approx(0.5) and p["low"] == 100 and p["high"] == 111
    assert p["poc"]["price"] == pytest.approx(100.25)  # bin più alto (parità: il più basso)
    assert len(p["hvn"]) == 2 and p["hvn"][0]["price"] < 101 and p["hvn"][1]["price"] > 110
    assert len(p["lvn"]) == 1 and 101 < p["lvn"][0]["price"] < 110
    inside = sum(b["value"] for b in p["bins"] if p["val"] <= b["low"] and b["high"] <= p["vah"])
    assert inside >= 0.70 * p["total"] and p["val"] <= p["poc"]["price"] <= p["vah"]
    assert p["quality"]["distribution_inside_bar"] == "assumption_uniform"


def test_profile_time_at_price_without_volume():
    bars = [FBar(b.ts, b.o, b.h, b.l, b.c, 0.0) for b in bimodal()]
    p = volume_profile(bars, FlowParams(profile_bins=22))
    assert p["basis"] == "time_at_price" and p["volume_kind"] == "none"
    assert p["total"] == pytest.approx(len(bars))  # 1 per barra, distribuito
    assert volume_profile([], FlowParams()) is None
    assert volume_profile([fb(0, 5, 5, 5, 5, 10)] * 3, FlowParams()) is None  # range nullo


# ---------- disponibilità ----------
def test_availability_never_claims_unavailable_data():
    rows = {r["id"]: r for r in availability(False, False, False, "twelvedata")}
    assert rows["volume"]["status"] == "unavailable" and "twelvedata" in rows["volume"]["note"]
    assert rows["volume_delta"]["status"] == "unavailable"
    for k in ("footprint", "bid_ask_imbalance"):
        assert rows[k]["status"] == "unavailable"
    assert (
        rows["open_interest"]["status"] == "unavailable" and rows["cot"]["status"] == "unavailable"
    )
    on = {r["id"]: r for r in availability(True, True, True, "oanda")}
    assert on["volume"]["status"] == "available" and "non volume COMEX" in on["volume"]["note"]
    assert on["volume_delta"]["status"] == "estimated" and on["volume_delta"]["kind"] == "estimate"
    assert (
        on["footprint"]["status"] == "unavailable"
        and on["bid_ask_imbalance"]["status"] == "unavailable"
    )
    assert (
        on["open_interest"]["status"] == "available"
        and "settimanale" in on["open_interest"]["note"]
    )
    assert {r["kind"] for r in on.values()} <= {"observed", "estimate", "interpretation"}
