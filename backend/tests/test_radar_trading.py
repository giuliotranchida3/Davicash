"""Radar F/G/H: costi, circuit breaker, MAE/MFE, Walk-Forward Gate. Dati SINTETICI di test."""

from datetime import UTC, datetime, timedelta

import pytest

from davicash.radar.trading import breaker_state, cost_view, excursion_record, excursion_stats
from davicash.trading.params import InstrumentSpec, RiskParams, SimParams
from davicash.trading.stats import TradeRec
from davicash.trading.walkforward import GateParams, evaluate_gate, make_folds, run_walk_forward
from test_backtest import BARS, M1, RELAXED, START

U = lambda y, mo, d, h=0: datetime(y, mo, d, h, tzinfo=UTC)
END = M1[-1].ts_open + timedelta(minutes=1)


# ---------------- circuit breaker ----------------
def test_breaker_thresholds_and_labels():
    rp = RiskParams()  # 10.000 di capitale, limite 2% = 200
    ok = breaker_state(-40.0, rp)
    assert (
        ok["state"] == "ok"
        and ok["limit"] == 200.0
        and ok["loss"] == 40.0
        and ok["pct_used"] == 20.0
        and ok["label"] == "Regolare"
    )
    w = breaker_state(-100.0, rp)
    assert w["state"] == "warning" and w["pct_used"] == 50.0
    t = breaker_state(-200.0, rp)
    assert (
        t["state"] == "tripped"
        and t["label"] == "CIRCUIT BREAKER ATTIVATO"
        and t["pct_used"] == 100.0
    )
    assert breaker_state(-350.0, rp)["pct_used"] == 175.0
    assert (
        breaker_state(120.0, rp)["loss"] == 0.0 and breaker_state(120.0, rp)["state"] == "ok"
    )  # un utile non è perdita
    assert "non vengono chiuse indiscriminatamente" in t["effect"]


def test_breaker_follows_configured_limit():
    r = RiskParams(capital=50_000, daily_loss_limit_pct=1.0)
    assert (
        breaker_state(-499.0, r)["state"] == "warning"
        and breaker_state(-500.0, r)["state"] == "tripped"
    )


# ---------------- costi ----------------
def test_costs_are_per_lot_labelled_by_source_and_never_presented_as_broker_data():
    c = cost_view(
        SimParams(spread=0.3, commission_per_lot=3.5), RiskParams(), InstrumentSpec(), None
    )
    pl = c["per_lot"]
    assert pl["commission_per_side"] == 3.5 and pl["commission_round_turn"] == 7.0
    assert pl["spread_cost"] == 30.0 and pl["total_round_turn"] == 37.0  # 0.30 USD x 100 oz
    assert (
        "impostata dall'utente" in c["sources"]["commission"]
        and "non ricavata dal broker" in c["sources"]["commission"]
    )
    assert "assunto" in c["sources"]["spread"] and c["broker_connected"] is False
    assert c["sources"]["other_costs"].startswith("n/d") and c["tp_split"] == [0.4, 0.4, 0.2]
    assert "pareggio NETTO" in c["breakeven_note"]


def test_costs_use_observed_spread_when_available_and_declare_no_commission():
    snap = {"state": "normal", "current": {"usd": 0.45, "points": 45, "pips": 4.5}}
    c = cost_view(SimParams(), RiskParams(), InstrumentSpec(), snap)
    assert c["per_lot"]["spread_usd"] == 0.45 and "osservato" in c["sources"]["spread"]
    assert (
        "nessuna commissione configurata" in c["sources"]["commission"]
        and "nessuna commissione" in c["breakeven_note"]
    )
    down = cost_view(
        SimParams(spread=0.3),
        RiskParams(),
        InstrumentSpec(),
        {"state": "unavailable", "current": None},
    )
    assert down["per_lot"]["spread_usd"] == 0.3 and "assunto" in down["sources"]["spread"]


# ---------------- MAE / MFE ----------------
def rec(id_, mfe, mae, rd=2.0, **kw):
    sig = {
        "id": id_,
        "result": {"mfe": mfe, "mae": mae, "risk_dist": rd},
        "opened_ts": U(2026, 1, 13, 10),
        "direction": "BUY",
        "timeframe": "M15",
        "strategy_version": "strategy-2",
        "status": "closed_tp3",
    }
    sig.update(kw)
    return excursion_record(sig)


def test_excursions_in_r_and_missing_data_is_skipped_not_invented():
    r = rec(1, 3.0, 1.0)  # rischio 2.0: MFE 1.5R, MAE 0.5R
    assert (
        r["mfe_r"] == 1.5
        and r["mae_r"] == 0.5
        and r["session"] == "london"
        and r["weekday"] == "Mar"
    )
    assert (
        excursion_record(
            {
                "id": 2,
                "result": {},
                "opened_ts": U(2026, 1, 13),
                "direction": "BUY",
                "timeframe": "M15",
                "strategy_version": "s",
                "status": "x",
            }
        )
        is None
    )
    assert (
        excursion_record(
            {
                "id": 3,
                "result": {"mfe": 1, "mae": 1, "risk_dist": 0},
                "opened_ts": None,
                "direction": "BUY",
                "timeframe": "M15",
                "strategy_version": "s",
                "status": "x",
            }
        )
        is None
    )


def test_excursion_distribution_mean_max_histogram():
    recs = [
        rec(1, 0.4, 0.2),
        rec(2, 1.0, 1.0),
        rec(3, 2.0, 2.0),
        rec(4, 4.0, 6.5),
        rec(5, 12.0, 0.5),
    ]  # R: mfe .2 .5 1 2 6 ; mae .1 .5 1 3.25 .25
    st = excursion_stats(recs)
    assert st["trades"] == 5 and st["mfe"]["n"] == 5
    assert st["mfe"]["max"] == 6.0 and st["mfe"]["mean"] == pytest.approx(
        (0.2 + 0.5 + 1 + 2 + 6) / 5, abs=1e-3
    )
    h = {b["label"]: b["n"] for b in st["mfe"]["histogram"]}
    assert h == {"0–0.5R": 1, "0.5–1R": 1, "1–1.5R": 1, "1.5–2R": 0, "2–3R": 1, "≥3R": 1}
    assert st["mae"]["max"] == 3.25 and st["mae"]["median"] == 0.5
    assert "non sono operazioni reali" in st["basis"]
    assert excursion_stats([])["mfe"]["n"] == 0 and excursion_stats([])["mfe"]["max"] is None


def test_excursion_filters_by_session_day_strategy_direction_timeframe():
    a = rec(1, 2.0, 1.0)  # martedì, Londra, BUY, M15, strategy-2
    b = rec(
        2,
        4.0,
        2.0,
        opened_ts=U(2026, 1, 14, 14),
        direction="SELL",
        timeframe="H1",
        strategy_version="strategy-1",
    )  # mercoledì, overlap
    recs = [a, b]
    assert excursion_stats(recs, session="london")["trades"] == 1
    assert (
        excursion_stats(recs, session="overlap")["trades"] == 1
        and excursion_stats(recs, session="overlap")["mfe"]["max"] == 2.0
    )
    assert excursion_stats(recs, weekday="Mer")["trades"] == 1
    assert excursion_stats(recs, strategy="strategy-1")["trades"] == 1
    assert (
        excursion_stats(recs, direction="BUY")["trades"] == 1
        and excursion_stats(recs, tf="H1")["trades"] == 1
    )
    assert excursion_stats(recs, direction="BUY", tf="H1")["trades"] == 0  # filtri combinati
    assert excursion_stats(recs)["options"]["session"] == ["london", "overlap"]


# ---------------- Walk-Forward Gate ----------------
def trade(day, pnl, r):
    t = U(2026, 3, 1) + timedelta(days=day)
    return TradeRec("M15", "BUY", pnl, r, t, t + timedelta(hours=2))


def fold(i, is_pnls, oos_pnls):
    a = U(2026, 1, 1) + timedelta(days=30 * i)
    mk = lambda ps, off: [trade(30 * i + off + k, p, p / 100) for k, p in enumerate(ps)]
    from davicash.trading.stats import summary

    isr, oor = mk(is_pnls, 0), mk(oos_pnls, 20)
    return {
        "start": a,
        "split": a + timedelta(days=20),
        "end": a + timedelta(days=30),
        "is": summary(isr, 10_000),
        "oos": summary(oor, 10_000),
        "is_trades": isr,
        "oos_trades": oor,
    }


def good_folds(n=4, k=10):
    pat = [100.0, 100.0, -50.0]  # PF 4, expectancy > 0
    return [fold(i, pat * 4, (pat * k)[:k]) for i in range(n)]


def test_gate_validates_only_when_every_criterion_is_met():
    g = evaluate_gate(good_folds(4, 9), 10_000)  # 4 finestre x 9 operazioni OOS = 36
    assert (
        g["validated"]
        and g["passed"] == g["total"] == 7
        and g["progress"] == 1.0
        and g["missing"] == []
    )
    assert (
        g["verdict"].startswith("VALIDATA")
        and g["folds_completed"] == 4
        and len(g["checkpoints"]) == 4
    )


def test_gate_not_validated_with_too_few_trades_even_if_results_are_great():
    g = evaluate_gate(good_folds(4, 3), 10_000)  # 12 operazioni OOS < 30
    assert not g["validated"] and "Operazioni fuori campione" in g["missing"]
    crit = {c["id"]: c for c in g["criteria"]}
    assert (
        crit["pf"]["passed"] is True and crit["oos_trades"]["passed"] is False
    )  # il buon risultato non basta
    assert g["verdict"] == "NON VALIDATA" and 0 < g["progress"] < 1


def test_gate_fails_on_poor_profit_factor_and_on_degradation_out_of_sample():
    bad = [
        fold(i, [100.0, 100.0, 100.0, -50.0] * 5, [-60.0, 30.0, -60.0, 30.0, -60.0] * 2)
        for i in range(4)
    ]  # IS ottimo, OOS in perdita
    g = evaluate_gate(bad, 10_000)
    crit = {c["id"]: c for c in g["criteria"]}
    assert (
        not g["validated"]
        and crit["pf"]["passed"] is False
        and crit["expectancy"]["passed"] is False
    )
    assert crit["degradation"]["passed"] is False and crit["positive_folds"]["passed"] is False


def test_gate_progress_counts_only_real_criteria_and_empty_is_undetermined():
    g = evaluate_gate([], 10_000)
    assert (
        not g["validated"]
        and g["passed"] == 0
        and g["progress"] == 0.0
        and g["folds_completed"] == 0
    )
    assert (
        all(c["passed"] in (False, None) for c in g["criteria"])
        and "Profit Factor OOS" in g["missing"]
    )


def test_gate_thresholds_are_configurable():
    folds = good_folds(2, 9)  # solo 2 finestre
    assert not evaluate_gate(folds, 10_000)["validated"]
    assert evaluate_gate(folds, 10_000, GateParams(min_folds=2, min_oos_trades=15))["validated"]


def test_make_folds_are_consecutive_and_validated():
    f = make_folds(U(2026, 1, 1), U(2026, 1, 1) + timedelta(days=120), 4, 0.25)
    assert (
        len(f) == 4
        and f[0]["start"] == U(2026, 1, 1)
        and f[-1]["end"] == U(2026, 1, 1) + timedelta(days=120)
    )
    assert all(f[i]["end"] == f[i + 1]["start"] for i in range(3))
    assert f[0]["split"] - f[0]["start"] == timedelta(days=22, hours=12)  # 75% in campione
    for bad in ((0, 0.3), (3, 0.0), (3, 1.0)):
        with pytest.raises(ValueError):
            make_folds(U(2026, 1, 1), U(2026, 2, 1), *bad)


def test_run_walk_forward_end_to_end_is_deterministic_and_never_overclaims():
    a = run_walk_forward(
        BARS, "M5", START, END, 2, 0.3, RELAXED, RiskParams(), InstrumentSpec(), SimParams()
    )
    b = run_walk_forward(
        BARS, "M5", START, END, 2, 0.3, RELAXED, RiskParams(), InstrumentSpec(), SimParams()
    )
    assert a["folds_total"] == 2 and len(a["folds"]) == 2 and a["method"]
    assert a == b  # deterministico
    assert not a["validated"]  # pochi dati sintetici: mai dichiarata validata
    assert a["oos"]["trades"] + a["in_sample"]["trades"] >= 0
    assert (
        a["folds"][0]["split"] < a["folds"][0]["end"]
        and a["folds"][0]["end"] == a["folds"][1]["start"]
    )
