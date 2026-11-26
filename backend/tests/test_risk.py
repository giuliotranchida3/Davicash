import pytest

from davicash.trading.params import INSTRUMENT_PRESETS, InstrumentSpec, RiskParams, StrategyParams
from davicash.trading.risk import (
    AccountState,
    GateInputs,
    OpenPos,
    PlanRejection,
    TradePlan,
    check_gates,
    plan_trade,
    size_position,
)
from davicash.trading.signals import DirEval
from trhelp import mk_state, plan, swing, zone

INST = InstrumentSpec()
RP = RiskParams()


# ---------- dimensionamento ----------
def test_size_hand_computed_and_never_rounds_up():
    lots, risk, per_lot = size_position(50.0, 5.0, INST)  # 5 $/oz * 100 oz = 500 $/lotto
    assert (lots, risk, per_lot) == (pytest.approx(0.1), pytest.approx(50.0), 500.0)
    lots, risk, _ = size_position(50.0, 3.3, INST)  # 50/330 = 0.1515 -> 0.15 (mai 0.16)
    assert lots == pytest.approx(0.15) and risk <= 50.0
    assert risk == pytest.approx(0.15 * 330)


def test_size_below_min_lot_is_rejected_not_rounded_up():
    msg = size_position(50.0, 100.0, INST)  # 50/10000 = 0.005 lotti < 0.01
    assert isinstance(msg, str) and "lotto minimo" in msg
    assert isinstance(size_position(50.0, 0.0, INST), str)


def test_size_account_currency_and_broker_presets():
    eur = InstrumentSpec(
        account_ccy="EUR", usd_to_account=0.9
    )  # 1 USD = 0.9 EUR: la perdita in EUR è minore
    lots, risk, per_lot = size_position(45.0, 5.0, eur)
    assert (
        per_lot == pytest.approx(450.0)
        and lots == pytest.approx(0.1)
        and risk == pytest.approx(45.0)
    )
    units = INSTRUMENT_PRESETS["oanda_units"]  # 1 unità = 1 oz, passo 1 unità
    n, r, _ = size_position(50.0, 5.0, units)
    assert n == 10 and r == pytest.approx(50.0)
    n, _, _ = size_position(52.0, 5.0, units)  # 10.4 unità -> 10
    assert n == 10
    with pytest.raises(ValueError):
        InstrumentSpec(account_ccy="EUR").validate()  # conto EUR senza tasso: rifiutato
    InSpec = InstrumentSpec(max_lot=0.05)
    assert size_position(1000.0, 1.0, InSpec)[0] == pytest.approx(0.05)  # limite del broker


# ---------- protezioni ----------
def gate(acct=None, g=None, pl=None, rp=RP):
    return check_gates(
        pl or plan(entry=100.0, risk_amount=50.0),
        rp,
        acct or AccountState(),
        g or GateInputs(spread_observed=0.3, spread_median=0.3),
        1.0,
    )


def test_gates_clean_pass_has_only_the_standing_warning():
    r = gate()
    assert r.blocks == [] and any("non garantisce" in w for w in r.warnings)


def test_gate_data_unreliable_and_news():
    assert any("non affidabili" in b for b in gate(g=GateInputs(data_ok=False)).blocks)
    assert any("notizie" in b for b in gate(g=GateInputs(news_blackout="CPI")).blocks)


def test_gate_daily_loss_limit_and_aggregate():
    assert any(
        "limite di perdita giornaliero" in b
        for b in gate(AccountState(realized_pnl_today=-200.0)).blocks
    )  # 2% di 10000
    near = gate(AccountState(realized_pnl_today=-170.0))  # -170 realizzati + 50 nuovo > 200
    assert any("rischio giornaliero" in b for b in near.blocks)
    ok = gate(AccountState(realized_pnl_today=-100.0))
    assert ok.blocks == []


def test_gate_max_concurrent_aggregate_opposite_and_proximity():
    three = AccountState(open_positions=[OpenPos("bull", 90 + k * 5, 50.0) for k in range(3)])
    assert any("3 operazioni" in b for b in gate(three).blocks)
    agg = AccountState(
        open_positions=[OpenPos("bull", 80.0, 100.0), OpenPos("bull", 85.0, 60.0)]
    )  # 160 + 50 > 200
    assert any("rischio aggregato" in b for b in gate(agg).blocks)
    assert any(
        "opposto" in b
        for b in gate(AccountState(open_positions=[OpenPos("bear", 90.0, 10.0)])).blocks
    )
    assert any(
        "troppo vicino" in b
        for b in gate(AccountState(open_positions=[OpenPos("bull", 100.5, 10.0)])).blocks
    )  # 0.5 < 0.75 ATR
    assert gate(AccountState(open_positions=[OpenPos("bull", 90.0, 10.0)])).blocks == []


def test_gate_spread_block_warn_unknown():
    assert any(
        "anomalo" in b for b in gate(g=GateInputs(spread_observed=1.0, spread_median=0.3)).blocks
    )
    w = gate(g=GateInputs(spread_observed=0.7, spread_median=0.3))
    assert w.blocks == [] and any("elevato" in x for x in w.warnings)
    assert any("non disponibile" in x for x in gate(g=GateInputs()).warnings)


# ---------- piano: stop, target, spazio ----------
def ev_with(**confs):
    return DirEval("bull", confs, [], "x")


def build(zones=(), swings=(), direction="bull", close=100.0, atr=1.0, rp=RP, conf=None, **kw):
    st = mk_state(close=close, atr=atr, zones=zones, swings=swings, **kw)
    ctx = type("C", (), {"states": {"M15": st}})()
    return plan_trade(
        ctx, "M15", 70, direction, ev_with(**(conf or {})), rp, INST, StrategyParams(), None
    ), st


def test_stop_beyond_invalidation_with_buffer_and_not_tightened():
    p, _ = build(swings=[swing(60, "low", 98.5), swing(50, "high", 106.0)])
    assert isinstance(p, TradePlan)
    # invalidazione = ultimo minimo 98.5; buffer = max(0.25*1, 1.5*0.3+0.1=0.55) = 0.55 -> sl 97.95
    assert p.invalidation == pytest.approx(98.5) and p.sl == pytest.approx(97.95)
    assert p.entry == 100.0 and p.entry_type == "market" and p.spread_source == "assumed"
    assert "ultimo minimo" in p.invalidation_source


def test_min_sl_distance_widens_never_tightens():
    # invalidazione 99.9, buffer 0.55 -> sl naturale 99.35 (0.65 ATR): troppo stretto, portato a 0.8 ATR
    p, _ = build(swings=[swing(60, "low", 99.9), swing(50, "high", 110.0)])
    assert isinstance(p, TradePlan) and p.entry - p.sl == pytest.approx(0.8)  # 0.8 ATR minimo
    assert any("minimo" in n for n in p.notes)


def test_stop_too_wide_is_rejected():
    p, _ = build(swings=[swing(60, "low", 94.0)])
    assert isinstance(p, PlanRejection) and "troppo ampio" in p.reason


def test_entry_on_zone_edge_and_sl_below_zone():
    z = zone(None, "fvg", "bull", 99.0, 98.2, 65)
    p, _ = build(zones=[z], swings=[swing(40, "high", 108.0)])
    assert (
        isinstance(p, TradePlan)
        and p.entry == 99.0
        and p.entry_type == "limit"
        and p.entry_zone == (98.2, 99.0)
    )
    assert p.invalidation == 98.2 and p.sl < 98.2 - 0.25
    far = zone(None, "fvg", "bull", 96.0, 95.0, 65)  # a 4 ATR: troppo lontana per un limite
    p2, _ = build(zones=[far], swings=[swing(60, "low", 98.5), swing(40, "high", 108.0)])
    assert p2.entry_type == "market" and p2.entry == 100.0


def test_targets_from_structure():
    sw = [
        swing(60, "low", 98.5),
        swing(40, "high", 103.0),
        swing(30, "high", 106.0),
        swing(20, "high", 109.0),
    ]
    p, _ = build(swings=sw)
    assert isinstance(p, TradePlan)
    risk = p.entry - p.sl  # 100 - 97.95 = 2.05
    # ogni target è posto 0.1 ATR PRIMA del livello: 102.9, 105.9, 108.9
    assert [round(t.price, 2) for t in p.targets] == [102.9, 105.9, 108.9]
    assert all(t.source == "massimo precedente" for t in p.targets)
    assert p.targets[0].r == pytest.approx(2.9 / risk) and p.space_r == pytest.approx(2.9 / risk)
    assert p.targets[0].r >= 1.0 and p.targets[1].r >= 1.8 and p.targets[2].r >= 2.8


def test_missing_levels_fall_back_to_rr_multiples_and_say_so():
    p, _ = build(swings=[swing(60, "low", 98.5), swing(40, "high", 103.0)])  # un solo ostacolo
    assert [t.source for t in p.targets][1:] == ["rapporto R/R (nessun livello strutturale)"] * 2
    risk = p.entry - p.sl  # 2.05
    # TP2 di riserva: max(1.8R, TP1 + 0.5R) = 2.9 + 1.025 = 3.925 (1.91R); TP3: max(2.8R, 3.925 + 1.025) = 5.74 (2.8R)
    assert p.targets[1].r == pytest.approx(3.925 / risk) and p.targets[2].r == pytest.approx(2.8)


def test_insufficient_space_before_first_obstacle_is_rejected():
    sw = [swing(60, "low", 98.5), swing(40, "high", 101.2)]  # ostacolo a ~1.1 ATR, R=0.5
    p, _ = build(swings=sw)
    assert isinstance(p, PlanRejection) and "spazio insufficiente" in p.reason


def test_no_obstacle_gives_none_space_and_rr_targets():
    p, _ = build(swings=[swing(60, "low", 98.5)])
    assert isinstance(p, TradePlan) and p.space_r is None
    assert all("R/R" in t.source for t in p.targets)
    assert [round(t.r, 2) for t in p.targets] == [1.0, 1.8, 2.8]


def test_opposing_zone_and_eqh_are_targets_and_fallback_stays_increasing():
    supply = zone(None, "ob", "bear", 107.0, 106.0, 50)
    eqh = zone(None, "eqh", "bear", 104.0, 104.0, 55)
    p, _ = build(zones=[supply, eqh], swings=[swing(60, "low", 98.5)])
    assert isinstance(p, TradePlan)
    assert [round(t.price, 2) for t in p.targets[:2]] == [103.9, 105.9]
    assert p.targets[0].source == "Equal Highs" and p.targets[1].source == "Order Block avversario"
    assert (
        p.targets[2].price > p.targets[1].price and "R/R" in p.targets[2].source
    )  # il fallback non scende sotto il TP2
    assert p.space_r == pytest.approx(3.9 / (p.entry - p.sl))


def test_risk_includes_spread_and_slippage_in_sizing():
    p, _ = build(swings=[swing(60, "low", 98.5)])
    dist = p.entry - p.sl
    assert p.loss_per_lot == pytest.approx((dist + p.spread + p.slippage) * 100)
    assert p.risk_amount <= 50.0 + 1e-9 and p.lots == pytest.approx(
        int(50 / p.loss_per_lot / 0.01) * 0.01
    )


def test_bearish_plan_is_mirror():
    sw = [swing(60, "high", 101.5)]
    st = mk_state(swings=sw)
    ctx = type("C", (), {"states": {"M15": st}})()
    p = plan_trade(
        ctx, "M15", 70, "bear", DirEval("bear", {}, [], "x"), RP, INST, StrategyParams(), None
    )
    assert isinstance(p, TradePlan) and p.sl > p.entry and p.invalidation == 101.5
    assert p.sl == pytest.approx(101.5 + 0.55) and all(
        p.targets[k].price > p.targets[k + 1].price for k in range(2)
    )
