import pytest

from davicash.analysis.smc.params import SMCParams
from davicash.analysis.smc.structure import smc_structure
from davicash.analysis.smc.swings import find_swings
from davicash.analysis.types import Bar
from tahelp import from_closes, path

P = SMCParams()


def run(bars, atr=1.0):
    a = [atr] * len(bars)
    ev, br, snap = smc_structure(bars, a, find_swings(bars, 2), "M15", P)
    idx = {b.ts: i for i, b in enumerate(bars)}
    return [(idx[e.ts], e.kind, e.direction) for e in ev], ev, br, snap


def test_swings_strict_and_confirmed_n_bars_later():
    bars = from_closes(path([100, 105, 102, 108, 104]))
    sw = find_swings(bars, 2)
    assert [(s.idx, s.kind, s.confirmed_at) for s in sw] == [
        (5, "high", 7),
        (8, "low", 10),
        (14, "high", 16),
    ]
    flat = from_closes([100, 100, 105, 100, 100, 105, 105, 100, 100])
    # il picco isolato a idx 2 è swing; i due 105 adiacenti (idx 5, 6) hanno high uguale: nessuno è swing stretto
    assert [s.idx for s in find_swings(flat, 2) if s.kind == "high"] == [2]


def test_initial_bos_bull_confirmed_by_close():
    got, ev, br, _snap = run(from_closes(path([100, 105, 102, 108, 104, 100, 96])))
    assert (12, "bos_bull", "bull") in got
    bos = next(e for e in ev if e.kind == "bos_bull")
    assert bos.details["level"] == pytest.approx(105.1) and bos.details["initial"] is True
    assert bos.price == 106.0  # prima chiusura oltre 105.1 (105.0 non basta)
    assert br[0]["idx"] == 12 and br[0]["kind"] == "bos"


def test_choch_bear_is_break_of_last_swing_low_against_trend():
    got, ev, *_ = run(from_closes(path([100, 105, 102, 108, 104, 100, 96])))
    assert (21, "choch_bear", "bear") in got
    ch = next(e for e in ev if e.kind == "choch_bear")
    assert ch.details["level"] == pytest.approx(101.9) and ch.price == 101.0


def test_choch_confirmed_by_following_bos_in_new_direction():
    got, _ev, _br, snap = run(from_closes(path([100, 105, 102, 108, 104, 100, 96, 100, 92])))
    assert (35, "bos_bear", "bear") in got and (35, "choch_confirmed_bear", "bear") in got
    assert snap["trend"] == "bear" and snap["choch_pending"] is None
    # prima della conferma il CHoCH è "in attesa"
    _, _, _, snap2 = run(from_closes(path([100, 105, 102, 108, 104, 100, 96])))
    assert snap2["trend"] == "bear" and snap2["choch_pending"]["dir"] == "bear"


def test_unconfirmed_bos_wick_only_then_confirmed():
    bars = from_closes(path([100, 105, 102, 106]))
    x = bars[11]
    bars[11] = Bar(x.ts, x.o, 105.5, x.l, x.c)  # ombra oltre 105.1, chiusura 105.0
    got, ev, *_ = run(bars)
    assert (11, "bos_unconfirmed_bull", "bull") in got and (12, "bos_bull", "bull") in got
    assert next(e for e in ev if e.kind == "bos_bull").details["bars_since_first_attempt"] == 1
    assert [k for _, k, _ in got].count("bos_unconfirmed_bull") == 1  # una volta per livello


def test_wick_only_never_confirms():
    bars = from_closes(path([100, 105, 102, 104]))
    x = bars[-1]
    bars[-1] = Bar(x.ts, x.o, 106.0, x.l, x.c)
    got, *_ = run(bars)
    assert all(k != "bos_bull" for _, k, _ in got) and any(
        k == "bos_unconfirmed_bull" for _, k, _ in got
    )


def test_false_bos_reverts_trend():
    closes = path([100, 105, 102, 106])[:13] + [104.5, 104.4]
    got, _ev, _br, snap = run(from_closes(closes))
    assert (12, "bos_bull", "bull") in got and (13, "false_bos_bull", "bear") in got
    assert snap["trend"] is None  # ripristinato lo stato precedente al BOS falso


def test_return_inside_buffer_is_not_false_break():
    closes = path([100, 105, 102, 106])[:13] + [105.05, 106.5]  # 105.05 > 105.1-0.1
    got, *_ = run(from_closes(closes))
    assert not any(k.startswith("false_") for _, k, _ in got)


def test_false_choch_restores_bull_trend():
    closes = path([100, 105, 102, 108, 104, 100, 96])[:21] + [101.0, 102.5, 103.0]
    got, _ev, _br, snap = run(from_closes(closes))
    assert (21, "choch_bear", "bear") in got and (22, "false_choch_bear", "bull") in got
    assert snap["trend"] == "bull"


def test_break_outside_fail_window_stays_true():
    closes = path([100, 105, 102, 106])[:13] + [106.5, 107, 107.2, 107.3, 104.0]
    got, *_ = run(from_closes(closes))
    assert not any(k.startswith("false_") for _, k, _ in got)


def test_each_level_consumed_once():
    _got, ev, *_ = run(from_closes(path([100, 105, 102, 108, 104, 112, 116])))
    bos = [e for e in ev if e.kind == "bos_bull"]
    assert len(bos) == 2 and [round(e.details["level"], 1) for e in bos] == [
        105.1,
        108.1,
    ]  # ogni livello una volta
