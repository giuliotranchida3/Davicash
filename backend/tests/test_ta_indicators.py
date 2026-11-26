import random

import pytest

from davicash.analysis.indicators import atr, ema, ema_distance
from tahelp import bar


def test_ema_hand_computed_arithmetic_sequence():
    # seme = SMA(1..21) = 11; su una successione 1,2,3... l'EMA(21) avanza esattamente di 1 per barra
    out = ema([float(x) for x in range(1, 31)], 21)
    assert all(v is None for v in out[:20])
    assert out[20] == pytest.approx(11.0)
    assert out[21] == pytest.approx(12.0)  # 22*(2/22) + 11*(20/22)
    assert out[22] == pytest.approx(13.0)
    assert out[29] == pytest.approx(20.0)


def test_ema_too_short():
    assert ema([1.0, 2.0], 21) == [None, None]


def test_ema_matches_pandas_after_convergence():
    pd = pytest.importorskip("pandas")
    rng = random.Random(42)
    x, vals = 2000.0, []
    for _ in range(1000):
        x += rng.gauss(0, 2)
        vals.append(x)
    ours = ema(vals, 21)
    ref = pd.Series(vals).ewm(span=21, adjust=False).mean().tolist()
    # i semi differiscono (SMA vs primo valore) ma l'effetto decade come 0.909^n
    for i in range(700, 1000):
        assert ours[i] == pytest.approx(ref[i], abs=1e-9)


def test_atr_wilder_hand_computed():
    bars = [
        bar(0, 9, 10, 8, 9),
        bar(1, 9, 11, 9, 10),
        bar(2, 10, 13, 10, 12),
        bar(3, 12, 12, 9, 11),
    ]
    out = atr(bars, 3)
    # TR = 2, 2, 3, 3 ; seme = 7/3 ; poi (7/3*2 + 3)/3 = 23/9
    assert out[:2] == [None, None]
    assert out[2] == pytest.approx(7 / 3)
    assert out[3] == pytest.approx(23 / 9)


def test_atr_uses_gaps_in_true_range():
    bars = [
        bar(0, 10, 11, 9, 10),
        bar(1, 15, 16, 15, 15.5),
    ]  # gap: TR = max(1, |16-10|, |15-10|) = 6
    assert atr(bars, 2)[1] == pytest.approx((2 + 6) / 2)


def test_ema_distance():
    d = ema_distance(102.0, 100.0, 4.0)
    assert d == {"abs": 2.0, "pct": pytest.approx(2.0), "atr": pytest.approx(0.5)}
    assert ema_distance(98.0, 100.0, None)["atr"] is None
