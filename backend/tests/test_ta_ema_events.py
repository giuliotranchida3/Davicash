import pytest

from davicash.analysis.ema_signals import ema_events
from davicash.analysis.params import EmaParams
from tahelp import bar, mirror

P = EmaParams()


def run(bars):
    n = len(bars)
    return ema_events(
        bars, [100.0] * n, [1.0] * n, "M15", P
    )  # EMA=100 e ATR=1 fissi: controllo totale


def b(i, c, h=None, l=None):
    return bar(i, c, h if h is not None else c + 0.2, l if l is not None else c - 0.2, c)


def seq(closes, over=None):
    over = over or {}
    return [b(i, c, **over.get(i, {})) for i, c in enumerate(closes)]


def at(events, kind):
    return [e for e in events if e.kind == kind]


def test_real_break_survives_then_retest():
    bars = seq([99.5, 99.4, 99.3, 100.5, 100.6, 100.7, 100.8, 100.9, 100.6], {8: {"l": 100.2}})
    ev = run(bars)
    assert [e.ts for e in at(ev, "ema_break_bull")] == [bars[3].ts]
    assert [e.ts for e in at(ev, "close_above_ema")] == [bars[3].ts]
    assert not at(ev, "false_breakout_bull")
    assert [e.ts for e in at(ev, "retest_bull")] == [bars[8].ts]
    assert at(ev, "ema_break_bull")[0].details["distance"]["atr"] == pytest.approx(0.5)


def test_retest_only_once_per_break():
    bars = seq(
        [99.5, 99.4, 99.3, 100.5, 100.6, 100.7, 100.8, 100.6, 100.6],
        {7: {"l": 100.2}, 8: {"l": 100.2}},
    )
    assert len(at(run(bars), "retest_bull")) == 1


def test_intrabar_pierce_without_close_is_nothing():
    bars = seq([99.5, 99.4, 99.3, 99.5, 99.4], {3: {"h": 101.5}})
    assert run(bars) == []


def test_close_above_inside_buffer_is_not_a_break():
    ev = run(seq([99.5, 99.4, 99.3, 100.05, 100.05]))
    assert [e.kind for e in ev] == ["close_above_ema"]  # 100.05 < 100 + 0.10 ATR


def test_false_breakout():
    bars = seq([99.5, 99.4, 99.3, 100.5, 99.8, 99.7, 99.6, 99.5])
    ev = run(bars)
    fb = at(ev, "false_breakout_bull")
    assert [e.ts for e in fb] == [bars[4].ts] and fb[0].details["bars_to_fail"] == 1
    assert fb[0].direction == "bear" and not at(ev, "retest_bull")


def test_return_inside_buffer_is_not_false_breakout():
    ev = run(seq([99.5, 99.4, 99.3, 100.5, 99.95, 100.6, 100.7, 100.8]))
    assert not at(ev, "false_breakout_bull")


def test_breakout_failing_after_window_is_not_false_breakout():
    ev = run(seq([99.5, 99.4, 99.3, 100.5, 100.6, 100.7, 100.8, 99.0]))
    assert not at(ev, "false_breakout_bull")  # sopravvissuto 3+ barre: confermato


def test_needs_prior_bars_below():
    ev = run(seq([100.5, 100.6, 99.9, 100.5]))  # solo 1 barra sotto prima di risalire
    assert not at(ev, "ema_break_bull")


@pytest.mark.parametrize(
    "closes,over",
    [
        ([99.5, 99.4, 99.3, 100.5, 100.6, 100.7, 100.8, 100.9, 100.6], {8: {"l": 100.2}}),
        ([99.5, 99.4, 99.3, 100.5, 99.8, 99.7, 99.6, 99.5], {}),
    ],
)
def test_bearish_is_exact_mirror(closes, over):
    bars = seq(closes, over)
    up = run(bars)
    down = run(mirror(bars))
    swap = {
        "bull": "bear",
        "bear": "bull",
        "ema_break_bull": "ema_break_bear",
        "close_above_ema": "close_below_ema",
        "false_breakout_bull": "false_breakout_bear",
        "retest_bull": "retest_bear",
    }
    swap |= {v: k for k, v in list(swap.items())}
    assert [(e.ts, swap[e.kind], swap[e.direction]) for e in up] == [
        (e.ts, e.kind, e.direction) for e in down
    ]
