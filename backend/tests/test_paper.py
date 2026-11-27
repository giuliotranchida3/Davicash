from datetime import UTC, datetime, timedelta

import pytest

from davicash.trading.paper import rollover_nights, simulate
from davicash.trading.params import InstrumentSpec, RiskParams, SimParams
from trhelp import T0, fbar, plan

RP, INST = RiskParams(), InstrumentSpec()
SIM = SimParams(spread=0.2)
CREATED = T0
EXP = T0 + timedelta(minutes=10)


def run(pl, bars, sim=SIM, expire=EXP, rp=RP):
    bars = [fbar(k, *b, tf="M1", t0=CREATED) for k, b in enumerate(bars)]
    return simulate(pl, bars, CREATED, expire, rp, INST, sim)


def test_full_winner_hand_computed_pnl():
    # BUY limit 100, SL 98, TP 102/104/106, 0.1 lotti: legs 0.04/0.04/0.02 (40/40/20) -> 8 + 16 + 12 = 36
    r = run(
        plan(),
        [
            (100.5, 100.6, 99.9, 100.2),
            (101, 102.3, 101, 102),
            (102, 104.3, 101.5, 104),
            (104, 106.3, 103, 106),
        ],
    )
    assert r.status == "closed_tp3" and r.final and r.filled
    assert [e.type for e in r.events] == ["created", "entry", "tp1", "tp2", "tp3"]
    assert (
        r.entry_price == pytest.approx(100.0)
        and r.pnl == pytest.approx(36.0)
        and r.r == pytest.approx(36 / 50)
    )


def test_stop_loss_uses_bid_and_slippage():
    # entry 100; stop 98, bid_low = 97.8-0.1... uscita a sl - slip = 97.9: (97.9-100)*0.1*100 = -21
    r = run(plan(), [(100.5, 100.6, 99.9, 100.2), (100, 100.2, 97.5, 98.0)])
    assert r.status == "closed_sl" and r.pnl == pytest.approx(-21.0) and r.exit_ts is not None


def test_stop_and_target_same_bar_assumes_stop_and_counts_it():
    r = run(plan(), [(100.5, 100.6, 99.9, 100.2), (100, 102.5, 97.5, 101)])
    assert (
        r.status == "closed_sl"
        and r.ambiguous_bars == 1
        and any("stessa barra" in n for n in r.notes)
    )


def test_breakeven_after_tp1_and_remaining_closed_at_entry():
    r = run(
        plan(), [(100.5, 100.6, 99.9, 100.2), (101, 102.3, 101, 102), (101.5, 101.6, 99.5, 100)]
    )
    assert r.status == "closed_be" and [e.type for e in r.events][-2:] == ["tp1", "be"]
    assert r.pnl == pytest.approx(
        8.0 - 0.1 * 0.06 * 100
    )  # TP1 +8; il resto esce a pareggio MENO lo slippage dello stop (0.1)


def test_tp1_and_breakeven_in_same_bar_assumes_breakeven():
    r = run(plan(), [(100.5, 100.6, 99.9, 100.2), (101, 102.5, 99.5, 100.5)])
    assert r.status == "closed_be" and r.ambiguous_bars == 1


def test_gap_through_stop_exits_at_open_not_stop():
    r = run(plan(), [(100.5, 100.6, 99.9, 100.2), (96.0, 96.5, 95.5, 96.0)])
    assert r.status == "closed_sl" and r.events[-1].price == pytest.approx(
        95.9
    )  # bid open = 96 - 0.1
    assert r.pnl < -21.0  # peggio dello stop: gap dichiarato
    assert r.events[-1].note == "gap"


def test_limit_not_filled_expires_and_invalidation_cancels():
    r = run(plan(), [(101.5, 102.0, 101.2, 101.5)] * 12, expire=T0 + timedelta(minutes=5))
    assert r.status == "expired" and not r.filled and r.pnl == 0.0 and r.r is None
    # Il prezzo attraversa l'ingresso e chiude oltre lo stop nella stessa barra: l'ordine limite SI ESEGUE e
    # viene fermato (perdita registrata). Prima della correzione veniva «annullato» e la perdita spariva.
    c = run(plan(), [(100.8, 101, 100.5, 100.6), (99, 99.5, 97.0, 97.5)])
    assert c.filled and c.status == "closed_sl" and c.pnl < 0
    m = run(plan(), [(101.5, 102.6, 101.2, 102.5)])  # TP1 senza ingresso
    assert (
        m.status == "invalidated"
        and "TP1" in m.events[-1].note
        and m.decay["reason_code"] == "tp1_before_entry"
    )


def test_market_entry_next_open_plus_slippage():
    r = run(
        plan(entry_type="market", entry=100.0),
        [(100.4, 100.6, 100.0, 100.5), (100.5, 100.6, 100.0, 100.2)],
    )
    assert r.entry_price == pytest.approx(100.4 + 0.1 + 0.1)  # open + half spread + slippage
    assert r.status == "open" and not r.final and r.lots_open == pytest.approx(0.1)


def test_sell_is_mirror_with_ask_side():
    p = plan("bear", entry=100.0, sl=102.0, tps=(98.0, 96.0, 94.0))
    r = run(
        p, [(99.5, 100.1, 99.4, 99.8), (99, 99, 97.6, 98), (98, 98, 95.6, 96), (96, 96, 93.6, 94)]
    )
    assert r.status == "closed_tp3" and r.pnl == pytest.approx(36.0)
    sl = run(p, [(99.5, 100.1, 99.4, 99.8), (100, 102.4, 99.8, 102)])
    assert sl.status == "closed_sl" and sl.pnl == pytest.approx(
        -(102.1 - 100.0) * 10
    )  # ask stop + slippage


def test_commission_and_swap_costs():
    sim = SimParams(spread=0.2, commission_per_lot=7.0, swap_long_per_lot_night=-5.0)
    fri = datetime(
        2026, 1, 14, 20, 0, tzinfo=UTC
    )  # mercoledì: attraversa il rollover (17 NY = 22 UTC)
    bars = [(100.5, 100.6, 99.9, 100.2)] + [(100.2, 100.4, 100.0, 100.2)] * 5
    pl = plan()
    bs = [fbar(k, *b, tf="M1", t0=fri) for k, b in enumerate(bars)] + [
        fbar(300, 101, 102.5, 100.9, 102, tf="M1", t0=fri)
    ]
    r = simulate(pl, bs, fri, fri + timedelta(hours=1), RP, INST, sim)
    assert r.costs["commission"] == pytest.approx(
        7.0 * 0.1 + 7.0 * 0.04
    )  # entrata su 0.1 + uscita TP1 su 0.04
    assert r.costs["swap"] == pytest.approx(
        0.04 * 3 * -5.0
    )  # TP1 dopo il rollover di mercoledì: 3 notti
    assert r.pnl == pytest.approx(8.0 - r.costs["commission"] + r.costs["swap"])


def test_rollover_nights_rules():
    ny = lambda *a: datetime(*a, tzinfo=UTC)
    assert (
        rollover_nights(ny(2026, 1, 12, 12), ny(2026, 1, 12, 20)) == 0
    )  # lunedì 12-20 UTC: prima del rollover (22 UTC)
    assert rollover_nights(ny(2026, 1, 12, 12), ny(2026, 1, 12, 23)) == 1  # lunedì: 1 notte
    assert rollover_nights(ny(2026, 1, 14, 12), ny(2026, 1, 14, 23)) == 3  # mercoledì: triplo
    assert (
        rollover_nights(ny(2026, 1, 16, 12), ny(2026, 1, 19, 12)) == 1
    )  # ven 22:00 conta 1; sab/dom/lun-mattina nulla
    assert rollover_nights(ny(2026, 1, 12, 23), ny(2026, 1, 12, 12)) == 0


def test_unfinished_trade_reports_state_without_final():
    r = run(plan(), [(100.5, 100.6, 99.9, 100.2), (101, 102.3, 101, 102)])
    assert (
        r.status == "tp1"
        and not r.final
        and r.lots_open == pytest.approx(0.06)
        and r.pnl == pytest.approx(8.0)
    )


# ---------------- MAE / MFE ----------------
def test_mfe_mae_are_tracked_while_open_and_stop_bar_favorable_is_not_counted():
    # BUY limit 100, SL 98. spread 0.2 -> bid = prezzo - 0.1
    bars = [
        (
            100.5,
            100.6,
            99.9,
            100.2,
        ),  # ingresso: MAE = 100 - 99.8 = 0.2; MFE (solo fino alla chiusura) = 100.2-0.1-100 = 0.1
        (101, 101.8, 100.4, 101.5),  # MFE = bid_h 101.7 - 100 = 1.7
        (101, 101.2, 99.0, 99.5),  # MAE = 100 - 98.9 = 1.1
        (
            99,
            101.9,
            97.5,
            97.8,
        ),  # stop toccato: MAE fino a 97.4 -> 2.6; il massimo di questa barra (101.9) NON conta (stop per primo)
    ]
    r = run(plan(), bars)
    assert r.status == "closed_sl" and r.risk_dist == pytest.approx(2.0)
    assert r.mfe == pytest.approx(1.7) and r.mae == pytest.approx(2.6)


def test_mfe_mae_for_sell_are_mirrored_and_absent_when_not_filled():
    p = plan("bear", entry=100.0, sl=102.0, tps=(98.0, 96.0, 94.0))
    r = run(p, [(99.5, 100.1, 99.4, 99.8), (99.0, 99.2, 97.8, 98.5)])  # ask = prezzo + 0.1
    # barra 1 (ingresso a 100.0: bid_h 100.0 tocca): MAE = ask_h 100.2 - 100 = 0.2; MFE a chiusura = 100 - (99.8+0.1) = 0.1
    # barra 2: MFE = 100 - ask_l (97.9) = 2.1 ; il TP1 (98) è toccato
    assert r.filled and r.mae == pytest.approx(0.2) and r.mfe == pytest.approx(2.1)
    nf = run(plan(), [(101.5, 101.8, 101.2, 101.5)] * 3)
    assert (
        not nf.filled and nf.mfe is None and nf.mae is None
    )  # nessuna operazione, nessuna escursione


# ---------------- break-even netto e divisione dei lotti ----------------
COMM = SimParams(spread=0.2, commission_per_lot=5.0)
FILL_TP1_BACK = [
    (100.5, 100.6, 99.9, 100.2),  # ingresso a 100
    (101, 102.3, 101, 102),  # TP1 (102): il resto passa a pareggio
    (101.5, 101.6, 99.5, 100),  # torna a pareggio
]


def test_net_break_even_covers_commissions_so_the_remainder_is_really_flat():
    r = run(plan(), FILL_TP1_BACK, sim=COMM)
    # offset = 2 x commissione per lotto / (oz per lotto) = 10/100 = 0.10: stop a 100.10, uscita 100.10 - slip 0.10 = 100.00
    assert r.mgmt["be_price"] == pytest.approx(100.1) and r.mgmt["be_offset"] == pytest.approx(0.1)
    assert "commissioni impostate" in r.mgmt["be_basis"]
    # TP1: +8 ; resto (0.06 lotti) esce a 100.00 = 0 ; commissioni: 0.5 (ingresso) + 0.2 (TP1) + 0.3 (uscita) = 1.0
    assert r.status == "closed_be" and r.pnl == pytest.approx(8.0 - 1.0)


def test_simple_break_even_when_net_option_off_or_no_commission_configured():
    off = run(plan(), FILL_TP1_BACK, sim=COMM, rp=RiskParams(breakeven_net=False))
    assert off.mgmt["be_price"] == pytest.approx(100.0) and off.mgmt["be_offset"] == 0.0
    assert off.pnl == pytest.approx(
        8.0 - 0.6 - 1.0
    )  # il resto esce 0.10 sotto l'ingresso (slippage) e paga le commissioni
    none = run(plan(), FILL_TP1_BACK)
    assert (
        none.mgmt["be_offset"] == 0.0 and none.mgmt["be_basis"] == "nessuna commissione configurata"
    )


def test_net_be_gains_what_simple_be_loses():
    net = run(plan(), FILL_TP1_BACK, sim=COMM)
    simple = run(plan(), FILL_TP1_BACK, sim=COMM, rp=RiskParams(breakeven_net=False))
    assert net.pnl - simple.pnl == pytest.approx(0.6)  # 0.06 lotti x 100 oz x 0.10


def test_tp_split_default_is_40_40_20_and_configurable():
    assert RiskParams().tp_split == (0.4, 0.4, 0.2)
    bars = [
        (100.5, 100.6, 99.9, 100.2),
        (101, 102.3, 101, 102),
        (102, 104.3, 101.5, 104),
        (104, 106.3, 103, 106),
    ]
    r = run(plan(), bars, rp=RiskParams(tp_split=(0.5, 0.3, 0.2)))
    assert r.pnl == pytest.approx(0.05 * 200 + 0.03 * 400 + 0.02 * 600)  # 10 + 12 + 12
    assert [e.lots for e in r.events if e.type.startswith("tp")] == pytest.approx(
        [0.05, 0.03, 0.02]
    )
