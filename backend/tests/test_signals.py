import pytest

from davicash.trading.params import DEFAULT_WEIGHTS, InstrumentSpec, RiskParams, StrategyParams
from davicash.trading.risk import AccountState, GateInputs, OpenPos
from davicash.trading.signals import NO_TRADE_TEXT, decide, evaluate_direction
from trhelp import event, mk_state, swing, zone

P = StrategyParams(min_bars=8)
RP, INST = RiskParams(), InstrumentSpec()
I = 170


def ctx_of(m15, h1=None, h4=None):
    d = {"M15": m15}
    if h1 is not None:
        d["H1"] = h1
    if h4 is not None:
        d["H4"] = h4
    return type("C", (), {"states": d})()


def htf(tf, direction="bull", close=101.0, ema=100.0):
    return mk_state(tf=tf, close=close, ema=ema, trend=direction)


def bull_events(extra=()):
    return [
        event(169, "ema_break_bull", "bull", "ema"),
        event(170, "bullish_engulfing", "bull", "pattern"),
        event(168, "bos_bull", "bull", level=99.0),
        event(169, "choch_confirmed_bull", "bull", level=99.5),
        event(166, "sweep_low", "bull", extreme=98.6, level=98.8),
        event(167, "sweep_reclaim_low", "bull"),
        event(170, "buy_pressure", "bull", "flow", size_basis="tick_volume"),
        *extra,
    ]


def full_bull_state(**kw):
    zones = [zone(None, "fvg", "bull", 100.4, 99.2, 165)]
    sw = [swing(160, "low", 98.5), swing(140, "high", 108.0)]
    return mk_state(
        close=100.0, ema=99.5, zones=zones, swings=sw, events=bull_events(kw.pop("extra", ())), **kw
    )


def test_weights_sum_to_100_and_validation():
    assert sum(DEFAULT_WEIGHTS.values()) == 100
    StrategyParams().validate()
    with pytest.raises(ValueError):
        StrategyParams(weights={**DEFAULT_WEIGHTS, "ema": 50}).validate()
    with pytest.raises(ValueError):
        StrategyParams(threshold_watch=80, threshold_interesting=70).validate()


@pytest.mark.parametrize(
    "score,level",
    [
        (0, "none"),
        (49.99, "none"),
        (50, "watch"),
        (69.99, "watch"),
        (70, "interesting"),
        (84.99, "interesting"),
        (85, "high_convergence"),
        (100, "high_convergence"),
    ],
)
def test_level_thresholds(score, level):
    assert StrategyParams().level(score) == level


def test_thresholds_are_configurable():
    p = StrategyParams(threshold_watch=40, threshold_interesting=60, threshold_high=90)
    assert (
        p.level(45) == "watch"
        and p.level(60) == "interesting"
        and p.level(89) == "interesting"
        and p.level(90) == "high_convergence"
    )


def test_each_family_scored_once_with_documented_weights():
    ev = evaluate_direction(ctx_of(full_bull_state(), htf("H1"), htf("H4")), "M15", I, "bull", P)
    pts = {k: round(c.points, 2) for k, c in ev.confs.items()}
    assert (
        pts["ema"] == 12 and pts["pattern"] == 10 and pts["structure"] == 15
    )  # CHoCH confermato: una volta sola
    assert pts["fvg"] == 10 and pts["sweep"] == 12 and pts["volume"] == 8 and pts["htf"] == 16
    assert ev.raw_score == pytest.approx(83 + pts.get("ob", 0))
    assert ev.vetoes == []
    assert all(
        c.evidence for k, c in ev.confs.items() if c.points > 0
    )  # ogni conferma cita i suoi eventi
    assert "CHoCH confermato" in ev.confs["structure"].label


def test_no_double_counting_ema_and_structure():
    only_close = mk_state(close=100.0, ema=99.5)  # solo prezzo sopra EMA, pendenza piatta
    ev = evaluate_direction(
        ctx_of(only_close), "M15", I, "bull", StrategyParams(min_bars=8, htf_map={"M15": ()})
    )
    assert ev.confs["ema"].points == pytest.approx(12 * 4 / 12)  # lato EMA senza pendenza concorde
    both = mk_state(close=100.0, ema=99.5, events=[event(169, "ema_break_bull", "bull", "ema")])
    ev2 = evaluate_direction(
        ctx_of(both), "M15", I, "bull", StrategyParams(min_bars=8, htf_map={"M15": ()})
    )
    assert ev2.confs["ema"].points == 12  # breakout NON si somma al lato EMA
    two = mk_state(
        events=[
            event(169, "bos_bull", "bull", level=99.0),
            event(169, "choch_bull", "bull", level=99.0),
        ]
    )
    ev3 = evaluate_direction(
        ctx_of(two), "M15", I, "bull", StrategyParams(min_bars=8, htf_map={"M15": ()})
    )
    assert ev3.confs["structure"].points == pytest.approx(
        15 * 0.87
    )  # solo il migliore, mai la somma


def test_order_block_from_same_break_is_not_counted_twice():
    ob_same = zone(None, "ob", "bull", 100.2, 99.4, 168)  # nato alla barra 68 = stessa del BOS
    st = mk_state(
        close=100.0, ema=99.5, zones=[ob_same], events=[event(168, "bos_bull", "bull", level=99.0)]
    )
    ev = evaluate_direction(
        ctx_of(st), "M15", I, "bull", StrategyParams(min_bars=8, htf_map={"M15": ()})
    )
    assert ev.confs["ob"].points == 0 and "doppio conteggio" in ev.confs["ob"].note
    other = zone(None, "ob", "bull", 100.2, 99.4, 160)  # nato da un'altra rottura
    st2 = mk_state(
        close=100.0, ema=99.5, zones=[other], events=[event(168, "bos_bull", "bull", level=99.0)]
    )
    ev2 = evaluate_direction(
        ctx_of(st2), "M15", I, "bull", StrategyParams(min_bars=8, htf_map={"M15": ()})
    )
    assert ev2.confs["ob"].points == 5


def test_false_break_cancels_structure_and_old_events_expire():
    st = mk_state(
        events=[
            event(166, "bos_bull", "bull", level=99),
            event(168, "false_bos_bull", "bear", level=99),
        ]
    )
    ev = evaluate_direction(
        ctx_of(st), "M15", I, "bull", StrategyParams(min_bars=8, htf_map={"M15": ()})
    )
    assert "structure" not in ev.confs
    old = mk_state(
        events=[event(150, "bullish_engulfing", "bull", "pattern")]
    )  # 20 barre fa: fuori finestra (8)
    assert (
        "pattern"
        not in evaluate_direction(
            ctx_of(old), "M15", I, "bull", StrategyParams(min_bars=8, htf_map={"M15": ()})
        ).confs
    )


def test_sweep_without_reclaim_counts_half_and_volume_without_ticks_half():
    st = mk_state(
        events=[
            event(168, "sweep_low", "bull", extreme=98.6),
            event(170, "buy_pressure", "bull", "flow", size_basis="range_atr"),
        ]
    )
    ev = evaluate_direction(
        ctx_of(st), "M15", I, "bull", StrategyParams(min_bars=8, htf_map={"M15": ()})
    )
    assert (
        ev.confs["sweep"].points == 6
        and ev.confs["volume"].points == 4
        and "nessun volume" in ev.confs["volume"].label
    )


def test_htf_context_partial_missing_and_opposed_veto():
    p = StrategyParams(min_bars=8)
    one = evaluate_direction(
        ctx_of(mk_state(close=100, ema=99.5), htf("H1"), None), "M15", I, "bull", p
    )
    assert (
        one.confs["htf"].points == 8 and "H4: dati insufficienti" in one.confs["htf"].note
    )  # TF mancante = 0 (conservativo)
    half = evaluate_direction(
        ctx_of(mk_state(close=100, ema=99.5), htf("H1", "bull", 99.0, 100.0), htf("H4")),
        "M15",
        I,
        "bull",
        p,
    )
    assert half.confs["htf"].points == pytest.approx(
        4 + 8
    )  # H1: solo trend concorde (0.5) ; H4 pieno
    both_opp = evaluate_direction(
        ctx_of(
            mk_state(close=100, ema=99.5), htf("H1", "bear", 99, 100), htf("H4", "bear", 99, 100)
        ),
        "M15",
        I,
        "bull",
        p,
    )
    assert any("timeframe superiori contrari" in v for v in both_opp.vetoes)
    mixed = evaluate_direction(
        ctx_of(mk_state(close=100, ema=99.5), htf("H1", "bear", 99, 100), htf("H4")),
        "M15",
        I,
        "bull",
        p,
    )
    assert mixed.vetoes == []
    off = evaluate_direction(
        ctx_of(
            mk_state(close=100, ema=99.5), htf("H1", "bear", 99, 100), htf("H4", "bear", 99, 100)
        ),
        "M15",
        I,
        "bull",
        StrategyParams(min_bars=8, veto_htf_opposed=False),
    )
    assert off.vetoes == []


def test_no_chasing_after_extended_move():
    far = mk_state(
        close=100.0, ema=95.0, events=[event(169, "ema_break_bull", "bull", "ema")]
    )  # 5 ATR sopra la EMA
    ev = evaluate_direction(
        ctx_of(far), "M15", I, "bull", StrategyParams(min_bars=8, htf_map={"M15": ()})
    )
    assert any("inseguimento" in v and "EMA" in v for v in ev.vetoes)
    ran = mk_state(
        close=100.0, ema=99.0, events=[event(169, "bos_bull", "bull", level=96.0)]
    )  # 4 ATR oltre il livello rotto
    ev2 = evaluate_direction(
        ctx_of(ran), "M15", I, "bull", StrategyParams(min_bars=8, htf_map={"M15": ()})
    )
    assert any("breakout già esteso" in v for v in ev2.vetoes)
    near = mk_state(close=100.0, ema=99.0, events=[event(169, "bos_bull", "bull", level=99.0)])
    assert (
        evaluate_direction(
            ctx_of(near), "M15", I, "bull", StrategyParams(min_bars=8, htf_map={"M15": ()})
        ).vetoes
        == []
    )


# ---------- decisione ----------
def decide_bull(state=None, acct=None, gates=None, p=P, h1=None, h4=None):
    return decide(
        ctx_of(state or full_bull_state(), h1 or htf("H1"), h4 or htf("H4")),
        "M15",
        I,
        p,
        RP,
        INST,
        acct or AccountState(),
        gates or GateInputs(spread_observed=0.3, spread_median=0.3),
    )


def test_full_signal_is_actionable_and_explained():
    d = decide_bull()
    assert d.kind == "signal" and d.direction == "BUY" and d.actionable
    assert d.score == pytest.approx(95.0) and d.level == "high_convergence"  # 83 + spazio 12
    assert d.plan is not None and d.plan.sl < d.plan.entry < d.plan.targets[0].price
    assert {"ema", "pattern", "structure", "fvg", "sweep", "volume", "htf", "space"} == set(
        d.families
    )
    assert any("CHoCH confermato" in e for e in d.explanation) and any(
        "Sweep" in e for e in d.explanation
    )
    assert d.fingerprint and d.scores["BUY"] == 95.0 and d.scores["SELL"] < 50
    assert any("non garantisce" in w for w in d.warnings)


def test_no_trade_text_and_reasons_when_nothing_aligns():
    d = decide_bull(
        state=mk_state(close=100, ema=100.0),
        h1=htf("H1", "bull", 99, 100),
        h4=htf("H4", "bull", 99, 100),
    )
    assert (
        d.kind == "no_trade"
        and d.text == NO_TRADE_TEXT
        and not d.actionable
        and d.direction is None
    )
    assert d.reasons and "sotto la soglia" in d.reasons[0] and d.fingerprint is None


def test_insufficient_data_never_signals():
    d = decide(ctx_of(mk_state(n=5)), "M15", 4, P, RP, INST, AccountState(), GateInputs())
    assert d.kind == "no_trade" and "dati insufficienti" in d.reasons[0] and d.text == NO_TRADE_TEXT


def test_score_bands_watch_vs_signal_via_min_signal_score():
    d = decide_bull(p=StrategyParams(min_bars=8, min_signal_score=96))
    assert d.kind == "watch" and "OPPORTUNITÀ DA MONITORARE" in d.text and not d.actionable
    weak = mk_state(
        close=100.0,
        ema=99.5,
        events=[
            event(168, "bos_bull", "bull", level=99.0),
            event(170, "bullish_engulfing", "bull", "pattern"),
        ],
        swings=[swing(160, "low", 98.5), swing(140, "high", 108.0)],
    )
    w = decide_bull(state=weak, h1=htf("H1"), h4=htf("H4"))
    assert 50 <= w.score < 70 and w.kind == "watch" and w.plan is not None


def test_blocks_are_reported_not_hidden():
    d = decide_bull(gates=GateInputs(data_ok=False))
    assert (
        d.kind == "blocked"
        and not d.actionable
        and "non affidabili" in d.text
        and d.score == pytest.approx(95.0)
    )
    n = decide_bull(gates=GateInputs(news_blackout="CPI alle 13:30"))
    assert n.kind == "blocked" and "notizie" in n.text
    assert decide_bull(acct=AccountState(realized_pnl_today=-250.0)).kind == "blocked"
    assert (
        decide_bull(acct=AccountState(open_positions=[OpenPos("bear", 90, 10)])).kind == "blocked"
    )
    chase = decide_bull(
        state=full_bull_state(),
        h1=htf("H1"),
        h4=htf("H4"),
        p=StrategyParams(min_bars=8, max_extension_atr=0.2),
    )
    assert chase.kind == "blocked" and "inseguimento" in chase.text


def test_contradictory_signals_produce_no_trade():
    ev = bull_events() + [
        event(169, "ema_break_bear", "bear", "ema"),
        event(170, "bearish_engulfing", "bear", "pattern"),
        event(168, "bos_bear", "bear", level=101.0),
        event(166, "sweep_high", "bear", extreme=101.4),
        event(167, "sweep_reclaim_high", "bear"),
        event(170, "sell_pressure", "bear", "flow", size_basis="tick_volume"),
    ]
    st = mk_state(
        close=100.0,
        ema=99.5,
        events=ev,
        swings=[
            swing(160, "low", 98.5),
            swing(140, "high", 108.0),
            swing(155, "high", 101.5),
            swing(130, "low", 92.0),
        ],
        zones=[
            zone(None, "fvg", "bull", 100.4, 99.2, 165),
            zone(None, "fvg", "bear", 100.9, 99.8, 165),
        ],
    )
    d = decide_bull(
        state=st, p=StrategyParams(min_bars=8, veto_htf_opposed=False, contradiction_margin=40)
    )
    assert d.kind == "no_trade" and "contraddittori" in d.reasons[0] and d.text == NO_TRADE_TEXT


def test_fingerprint_stable_for_same_setup_and_changes_with_new_anchor():
    a = decide_bull()
    st2 = full_bull_state()
    b = decide(
        ctx_of(st2, htf("H1"), htf("H4")),
        "M15",
        I + 1,
        P,
        RP,
        INST,
        AccountState(),
        GateInputs(spread_observed=0.3, spread_median=0.3),
    )
    assert a.fingerprint == b.fingerprint  # stessa rottura => stesso setup, niente duplicati
    st3 = full_bull_state(extra=[event(170, "choch_confirmed_bull", "bull", level=99.6)])
    c = decide_bull(state=st3)
    assert c.fingerprint != a.fingerprint


def test_decision_is_deterministic():
    a, b = decide_bull(), decide_bull()
    assert (a.kind, a.score, a.fingerprint, a.plan.to_dict(), a.explanation) == (
        b.kind,
        b.score,
        b.fingerprint,
        b.plan.to_dict(),
        b.explanation,
    )


def test_bearish_mirror_is_a_sell():
    ev = [
        event(169, "ema_break_bear", "bear", "ema"),
        event(170, "bearish_engulfing", "bear", "pattern"),
        event(169, "choch_confirmed_bear", "bear", level=100.5),
        event(166, "sweep_high", "bear", extreme=101.4),
        event(167, "sweep_reclaim_high", "bear"),
        event(170, "sell_pressure", "bear", "flow", size_basis="tick_volume"),
    ]
    st = mk_state(
        close=100.0,
        ema=100.5,
        events=ev,
        zones=[zone(None, "fvg", "bear", 100.8, 99.6, 165)],
        swings=[swing(160, "high", 101.5), swing(140, "low", 92.0)],
    )
    d = decide(
        ctx_of(st, htf("H1", "bear", 99, 100), htf("H4", "bear", 99, 100)),
        "M15",
        I,
        P,
        RP,
        INST,
        AccountState(),
        GateInputs(spread_observed=0.3, spread_median=0.3),
    )
    assert (
        d.kind == "signal"
        and d.direction == "SELL"
        and d.plan.sl > d.plan.entry > d.plan.targets[0].price
        and d.score >= 85
    )
