from davicash.analysis.structure import structure_events
from tahelp import from_closes, path


def run(closes, n=2):
    return structure_events(from_closes(closes), "M15", n)


def labels(ev):
    return [e.kind for e in ev if e.kind in ("HH", "HL", "LH", "LL", "EH", "EL")]


def test_uptrend_hh_hl():
    ev, snap = run(path([100, 105, 102, 108, 104, 111, 107, 114, 110]))
    assert labels(ev) == ["HL", "HH", "HL", "HH", "HL", "HH"] or set(labels(ev)) == {"HH", "HL"}
    assert snap["trend"] == "uptrend"
    assert [s["label"] for s in snap["swing_highs"]][-2:] == ["HH", "HH"]
    assert [s["label"] for s in snap["swing_lows"]][-2:] == ["HL", "HL"]


def test_downtrend_lh_ll():
    ev, snap = run(path([112, 100, 109, 97, 106, 94, 103, 91, 99]))
    assert set(labels(ev)) == {"LH", "LL"} and snap["trend"] == "downtrend"


def test_expanding_range_is_consolidation():
    ev, snap = run(path([100, 105, 102, 108, 99, 110, 97, 112, 95]))
    assert snap["trend"] == "consolidation"
    assert {"HH", "LL"} <= set(labels(ev))


def test_equal_highs_are_labeled_eh_not_hh():
    ev, _ = run(path([100, 105, 101, 105, 100]))
    assert "EH" in labels(ev) and "HH" not in labels(ev)


def test_swing_confirmed_only_n_bars_later():
    closes = path([100, 105, 101])  # picco a 105 (indice 5), poi 4 barre di discesa
    bars_ev = structure_events(from_closes(closes), "M15", 2)[0]
    # nessuno swing finché non ci sono 2 barre dopo il picco: serve almeno un secondo swing per l'etichetta
    assert bars_ev == []


def test_reversal_from_downtrend_on_close_break_of_last_lower_high():
    closes = path([112, 100, 109, 97, 106, 94, 108])
    ev, _ = run(closes)
    rev = [e for e in ev if e.kind == "reversal"]
    assert len(rev) == 1 and rev[0].direction == "bull" and rev[0].details["broken_level"] == 106.1
    assert rev[0].price == 107.0  # prima chiusura sopra 106.1
    assert not [e for e in ev if e.kind == "bos" and e.direction == "bull"]
    assert any(e.kind == "trend_change" and e.details["to"] == "reversal_bull" for e in ev)


def test_wick_through_level_without_close_is_not_a_break():
    closes = path([112, 100, 109, 97, 106, 94, 105])  # non chiude sopra 106.1
    bars = from_closes(closes)
    last = bars[-1]
    bars[-1] = type(last)(last.ts, last.o, 108.0, last.l, last.c)  # ombra sopra il livello
    ev, _ = structure_events(bars, "M15", 2)
    assert not [
        e for e in ev if e.kind == "reversal" or (e.kind == "bos" and e.direction == "bull")
    ]


def test_bos_in_uptrend_is_not_reversal():
    ev, _ = run(path([100, 105, 102, 108, 104, 111, 108, 113]))
    bos = [e for e in ev if e.kind == "bos"]
    assert bos and bos[-1].direction == "bull" and not [e for e in ev if e.kind == "reversal"]


def test_bearish_reversal_from_uptrend():
    ev, _ = run(path([100, 105, 102, 108, 104, 111, 107, 114, 110, 105, 101]))
    rev = [e for e in ev if e.kind == "reversal"]
    assert rev and rev[0].direction == "bear"


def test_each_level_broken_once():
    ev, _ = run(path([112, 100, 109, 97, 106, 94, 112]))
    assert len([e for e in ev if e.kind == "reversal"]) == 1
