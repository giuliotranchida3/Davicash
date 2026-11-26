from davicash.analysis.candlesticks import patterns_at
from davicash.analysis.params import PatternParams
from tahelp import bar, from_closes

P = PatternParams()
DOWN = from_closes([104, 103, 102, 101])  # contesto ribassista (-3 ATR)
UP = from_closes([101, 102, 103, 104])
FLAT = from_closes([100, 100, 100, 100])


def detect(prefix, *new, atr=1.0):
    bars = list(prefix) + [bar(len(prefix) + k, *b) for k, b in enumerate(new)]
    return [e.kind for e in patterns_at(bars, len(bars) - 1, atr, "M15", P)]


# bar tuple = (o, h, l, c)
def test_hammer_and_its_boundaries():
    assert "hammer" in detect(DOWN, (99.95, 100.1, 99.0, 100.05))
    assert "hammer" not in detect(
        DOWN, (99.95, 100.3, 99.0, 100.05)
    )  # ombra superiore 0.25 > 10% range
    assert "hammer" not in detect(DOWN, (99.95, 100.1, 99.8, 100.05))  # range 0.3 < 0.5 ATR
    assert "hammer" not in detect(
        DOWN, (99.6, 100.1, 99.0, 100.05)
    )  # ombra inf. 0.6 < 2 x corpo 0.45
    assert "hammer" not in detect(
        FLAT, (99.95, 100.1, 99.0, 100.05)
    )  # senza trend ribassista precedente
    assert "hammer" not in detect(UP, (99.95, 100.1, 99.0, 100.05))


def test_shooting_star_and_its_boundaries():
    assert "shooting_star" in detect(UP, (104.0, 105.1, 103.95, 104.1))
    assert "shooting_star" not in detect(
        UP, (104.0, 105.1, 103.7, 104.1)
    )  # ombra inferiore troppo lunga
    assert "shooting_star" not in detect(DOWN, (104.0, 105.1, 103.95, 104.1))
    assert "shooting_star" not in detect(FLAT, (104.0, 105.1, 103.95, 104.1))


def test_doji():
    assert "doji" in detect(FLAT, (100.0, 100.6, 99.5, 100.05))
    assert "doji" not in detect(FLAT, (100.0, 100.6, 99.5, 100.15))  # corpo 0.15 > 10% di 1.1
    assert "doji" not in detect(FLAT, (100.0, 100.1, 99.9, 100.02))  # range 0.2 < 0.3 ATR
    assert "doji" not in detect(
        FLAT, (100.0, 100.0, 100.0, 100.0)
    )  # range nullo: nessuna divisione per 0


def test_bullish_engulfing_and_boundaries():
    q = (101.0, 101.1, 100.3, 100.4)  # ribassista
    assert "bullish_engulfing" in detect(DOWN, q, (100.3, 101.3, 100.2, 101.2))
    assert "bullish_engulfing" not in detect(
        DOWN, q, (100.5, 101.3, 100.4, 101.2)
    )  # open > close prec.
    assert "bullish_engulfing" not in detect(
        DOWN, q, (100.3, 101.1, 100.2, 100.9)
    )  # close < open prec.
    assert "bullish_engulfing" not in detect(
        DOWN, q, (100.4, 100.9, 100.3, 100.8)
    )  # corpo non maggiore
    assert "bullish_engulfing" not in detect(
        DOWN, (100.4, 101.1, 100.3, 101.0), (100.3, 101.3, 100.2, 101.2)
    )
    assert "bullish_engulfing" not in detect(
        FLAT, q, (100.3, 101.3, 100.2, 101.2)
    )  # niente trend precedente
    assert "bullish_engulfing" not in detect(
        DOWN, q, (100.3, 101.3, 100.2, 101.2), atr=5.0
    )  # corpo < 0.3 ATR


def test_bearish_engulfing():
    q = (103.0, 103.7, 102.9, 103.6)  # rialzista
    assert "bearish_engulfing" in detect(UP, q, (103.7, 103.8, 102.7, 102.8))
    assert "bearish_engulfing" not in detect(
        UP, q, (103.5, 103.8, 102.7, 102.8)
    )  # open < close prec.
    assert "bearish_engulfing" not in detect(DOWN, q, (103.7, 103.8, 102.7, 102.8))


def test_morning_star_and_boundaries():
    f = (101.0, 101.2, 98.9, 99.0)
    m = (98.8, 98.95, 98.7, 98.9)
    assert "morning_star" in detect(DOWN, f, m, (99.0, 100.6, 98.9, 100.5))
    assert "morning_star" not in detect(
        DOWN, f, m, (99.0, 100.1, 98.9, 99.9)
    )  # close sotto il punto medio
    assert "morning_star" not in detect(
        DOWN, f, (98.4, 99.4, 98.3, 99.2), (99.0, 100.6, 98.9, 100.5)
    )  # centrale grande / sopra close B1
    assert "morning_star" not in detect(FLAT, f, m, (99.0, 100.6, 98.9, 100.5))


def test_evening_star_mirror():
    f = (99.0, 101.1, 98.8, 101.0)
    m = (101.2, 101.3, 101.05, 101.1)
    assert "evening_star" in detect(UP, f, m, (101.0, 101.1, 99.4, 99.5))
    assert "evening_star" not in detect(
        UP, f, m, (101.0, 101.1, 99.9, 100.1)
    )  # close sopra il punto medio (100.0)
    assert "evening_star" not in detect(DOWN, f, m, (101.0, 101.1, 99.4, 99.5))


def test_no_atr_no_patterns():
    bars = list(DOWN) + [bar(4, 99.95, 100.1, 99.0, 100.05)]
    assert patterns_at(bars, 4, None, "M15", P) == []
