"""Time-Decay dei segnali in attesa. Barre M1 SINTETICHE di test (non sono prezzi di mercato).

Convenzione: la validità si conta in candele COMPLETE del timeframe del segnale (M15), a partire dalla
chiusura della barra del segnale; il mercato chiuso non produce candele; mai toccate le operazioni già eseguite.
"""

from dataclasses import replace
from datetime import timedelta

from davicash.trading.paper import simulate
from davicash.trading.params import DecayParams, InstrumentSpec, RiskParams, SimParams
from trhelp import T0, fbar, plan

RP, INST, SIM = RiskParams(), InstrumentSpec(), SimParams(spread=0.2)
FAR = T0 + timedelta(days=30)  # orologio: irrilevante quando la validità è a candele


def bars_at(minutes, o, h, lo, c):
    return [fbar(m, o, h, lo, c, tf="M1", t0=T0) for m in minutes]


def run(pl, bars, max_bars=4, decay=None):
    return simulate(
        pl,
        bars,
        T0,
        FAR,
        RP,
        INST,
        SIM,
        tf_minutes=15,
        max_bars=max_bars,
        decay=decay or DecayParams(),
    )


FLAT = (101.5, 101.8, 101.2, 101.5)  # sopra l'ingresso (100): il limite BUY non viene raggiunto


# ---------------- CASO 1: limit non eseguito ----------------
def test_limit_never_reached_counts_candles_and_expires_after_n():
    # candela 1 = minuti 0-14, 2 = 15-29, 3 = 30-44, 4 = 45-59; limite = 4 candele
    r = run(plan(), bars_at(range(15), *FLAT))
    assert r.status == "pending" and r.decay["elapsed_bars"] == 0 and r.decay["remaining_bars"] == 4
    r = run(plan(), bars_at(range(30), *FLAT))
    assert r.decay["elapsed_bars"] == 1 and r.decay["remaining_bars"] == 3  # candela 2 in corso
    r = run(plan(), bars_at(range(45), *FLAT))
    assert r.status == "pending" and r.decay["elapsed_bars"] == 2 and r.decay["remaining_bars"] == 2
    r = run(plan(), bars_at(range(60), *FLAT))
    assert r.status == "pending" and r.decay["elapsed_bars"] == 3 and r.decay["remaining_bars"] == 1
    r = run(plan(), bars_at(range(61), *FLAT))  # la quarta candela è completa
    assert r.status == "expired" and r.final and not r.filled and r.pnl == 0.0
    assert r.decay["reason_code"] == "limit_expired" and "4 candele M15" in r.decay["reason"]
    assert r.events[-1].type == "expired" and r.exit_ts is not None


def test_limit_filled_before_expiry_is_never_expired():
    # riempimento nella candela 3: nessuna scadenza
    r = run(plan(), bars_at(range(35), *FLAT) + bars_at([35], 100.5, 100.6, 99.9, 100.2))
    assert r.filled and r.status == "open"


def test_limit_is_configurable_number_of_candles():
    assert run(plan(), bars_at(range(31), *FLAT), max_bars=2).status == "expired"
    assert run(plan(), bars_at(range(31), *FLAT), max_bars=3).status == "pending"


def test_closed_market_produces_no_candles_so_signal_does_not_expire_over_the_weekend():
    # candela 1 (minuti 0-14), poi 10 ore senza barre (mercato chiuso), poi due minuti di candela 41
    bars = bars_at(range(15), *FLAT) + bars_at([600, 601], *FLAT)
    r = run(plan(), bars)
    assert r.status == "pending"  # è passata UNA sola candela con dati: l'orologio non conta
    assert r.decay["elapsed_bars"] == 1 and r.decay["remaining_bars"] == 3


def test_count_is_deterministic_so_a_page_refresh_or_restart_does_not_reset_it():
    all_bars = bars_at(range(50), *FLAT)
    full = run(plan(), all_bars)
    again = run(plan(), all_bars)  # stesso input = stesso conteggio (nessuno stato in memoria)
    assert full.decay == again.decay and full.decay["elapsed_bars"] == 3
    # ricalcolo a due riprese (come il ciclo di vita ogni minuto): il risultato finale coincide
    early = run(plan(), all_bars[:20])
    assert early.decay["elapsed_bars"] == 1
    assert run(plan(), all_bars).decay["elapsed_bars"] == 3


# ---------------- CASO 2: TP1 raggiunto prima dell'ingresso ----------------
def test_tp1_reached_before_entry_invalidates_and_blocks_late_entry():
    bars = bars_at([0, 1], *FLAT) + bars_at(
        [2], 101.5, 102.4, 101.3, 102.2
    )  # TP1=102 senza ingresso
    r = run(
        plan(), bars + bars_at([3], 100.5, 100.6, 99.8, 100.1)
    )  # il ritorno all'ingresso arriva tardi
    assert r.status == "invalidated" and not r.filled and r.pnl == 0.0
    assert r.decay["reason_code"] == "tp1_before_entry" and "TP1" in r.decay["reason"]
    assert [e.type for e in r.events] == ["created", "invalidated"]  # nessun ingresso tardivo


def test_tp1_rule_can_be_disabled_in_advanced_parameters():
    bars = bars_at([0, 1], *FLAT) + bars_at([2], 101.5, 102.4, 101.3, 102.2)
    r = run(plan(), bars, decay=DecayParams(tp1_before_entry=False, liquidity_check=False))
    assert r.status == "pending"


def test_tp1_and_entry_touched_in_the_same_bar_is_a_fill_not_a_cancellation():
    r = run(plan(), bars_at([0], 101.5, 102.5, 99.9, 101.0))  # tocca ingresso 100 e TP1 102
    assert r.filled  # ipotesi prudente: ordine eseguito
    assert r.status != "invalidated"


def test_tp1_before_entry_for_sell_is_symmetric():
    pl = plan("bear", entry=100.0, sl=102.0, tps=(98.0, 96.0, 94.0))
    r = run(
        pl, bars_at([0], 98.6, 98.8, 97.6, 97.8)
    )  # SELL limit 100 mai toccato, TP1 98 raggiunto
    assert r.status == "invalidated" and r.decay["reason_code"] == "tp1_before_entry"


# ---------------- CASO 3: liquidità consumata ----------------
def liq_plan(ref=102.5):
    return replace(plan(), liquidity_ref=ref, liquidity_source="Equal Highs")


def test_liquidity_reached_before_entry_is_consumed_and_takes_precedence_over_tp1():
    # in una sola barra il prezzo tocca TP1 (102) e la liquidità (102.5): vale il motivo specifico
    r = run(liq_plan(), bars_at([0, 1], *FLAT) + bars_at([2], 101.5, 102.7, 101.3, 102.6))
    assert r.status == "liquidity_consumed" and not r.filled
    assert r.decay["reason_code"] == "liquidity_consumed" and "Equal Highs" in r.decay["reason"]
    assert r.events[-1].type == "liquidity_consumed" and r.events[-1].price == 102.5


def test_liquidity_not_yet_reached_leaves_tp1_rule_in_charge():
    r = run(liq_plan(103.0), bars_at([0], 101.5, 102.2, 101.3, 102.1))  # TP1 sì, liquidità 103 no
    assert r.status == "invalidated" and r.decay["reason_code"] == "tp1_before_entry"


def test_liquidity_rule_can_be_disabled():
    r = run(
        liq_plan(),
        bars_at([0], 101.5, 102.7, 101.3, 102.6),
        decay=DecayParams(tp1_before_entry=False, liquidity_check=False),
    )
    assert r.status == "pending"


def test_signal_without_liquidity_reference_is_not_subject_to_the_liquidity_rule():
    r = run(plan(), bars_at([0], 101.5, 101.9, 101.3, 101.8))
    assert r.status == "pending" and plan().liquidity_ref is None


def test_liquidity_for_sell_is_symmetric():
    pl = replace(
        plan("bear", entry=100.0, sl=102.0, tps=(98.0, 96.0, 94.0)),
        liquidity_ref=97.5,
        liquidity_source="Equal Lows",
    )
    r = run(pl, bars_at([0], 98.6, 98.8, 97.3, 97.4))
    assert r.status == "liquidity_consumed"


# ---------------- operazioni già eseguite: nessun Time-Decay ----------------
def test_open_trade_is_never_expired_or_cancelled_by_time_decay():
    fill = bars_at([0], 100.5, 100.6, 99.9, 100.2)  # ingresso a 100
    quiet = bars_at(range(1, 200), 100.6, 100.9, 100.3, 100.7)  # >12 candele M15, né TP né SL
    r = run(plan(), fill + quiet, max_bars=2)
    assert r.filled and r.status == "open" and r.decay.get("reason_code") is None


def test_open_trade_reaching_tp1_is_a_normal_tp1_not_a_pre_entry_invalidation():
    r = run(
        liq_plan(),
        bars_at([0], 100.5, 100.6, 99.9, 100.2) + bars_at([1], 101, 102.7, 101, 102.6),
    )
    assert (
        r.filled and r.status == "tp1"
    )  # TP1 di un'operazione eseguita: non confuso con il caso pre-ingresso
    assert "invalidated" not in [e.type for e in r.events]
    assert "liquidity_consumed" not in [e.type for e in r.events]


def test_market_order_fills_immediately_so_no_decay_applies():
    r = run(plan(entry_type="market"), bars_at([0], 100.5, 100.8, 100.3, 100.6))
    assert r.filled


# ---------------- compatibilità: senza parametri Time-Decay vale l'orologio ----------------
def test_without_candle_parameters_the_clock_deadline_is_used():
    r = simulate(plan(), bars_at(range(12), *FLAT), T0, T0 + timedelta(minutes=5), RP, INST, SIM)
    assert r.status == "expired" and r.decay == {
        "reason_code": "limit_expired",
        "reason": r.decay["reason"],
    }


def test_decay_params_defaults_are_on():
    d = DecayParams()
    assert d.tp1_before_entry and d.liquidity_check
