"""Eventi sull'EMA 21 basati SOLO su chiusure (mai sul semplice attraversamento intrabar).

Definizioni (barra i, close c, ema e, buffer = break_buffer_atr * ATR):
- close_above_ema / close_below_ema: la chiusura passa dal lato opposto (o sulla media) al lato sopra/sotto.
- ema_break_bull: c > e + buffer E le ultime `pre_bars` chiusure erano <= EMA.
  ema_break_bear: speculare.
- false_breakout_*: entro `false_break_bars` barre dal breakout la chiusura rientra oltre l'EMA di
  almeno il buffer dal lato opposto. Un breakout che sopravvive è "confermato".
- retest_bull: dopo un breakout rialzista confermato, una barra con low <= EMA + tolleranza che
  CHIUDE sopra l'EMA (una volta per breakout, entro `retest_lookback` barre). retest_bear speculare.
Gli eventi alla barra i dipendono solo dalle barre <= i (nessun lookahead, nessun repaint).
"""

from __future__ import annotations

from typing import Any

from davicash.analysis.indicators import ema_distance
from davicash.analysis.params import EmaParams
from davicash.analysis.types import Bar, TAEvent


def _side(c: float, e: float) -> int:
    return 1 if c > e else -1 if c < e else 0


def ema_events(
    bars: list[Bar],
    ema_v: list[float | None],
    atr_v: list[float | None],
    tf: str,
    p: EmaParams,
) -> list[TAEvent]:
    events: list[TAEvent] = []
    pend: tuple[int, int] | None = None  # (direzione, indice breakout) in attesa di conferma
    active: dict[str, Any] | None = None  # breakout confermato, retest ancora possibile

    def emit(i: int, kind: str, direction: str, **extra: Any) -> None:
        e, a, c = ema_v[i], atr_v[i], bars[i].c
        assert e is not None
        events.append(
            TAEvent(
                tf,
                bars[i].ts,
                "ema",
                kind,
                direction,
                c,
                {"ema": e, "atr": a, "distance": ema_distance(c, e, a), **extra},
            )
        )

    for i in range(len(bars)):
        e, a = ema_v[i], atr_v[i]
        if e is None or a is None or i < p.pre_bars + 1:
            continue
        if any(ema_v[i - k] is None for k in range(1, p.pre_bars + 1)):
            continue  # servono EMA valide anche sulle barre di confronto
        c = bars[i].c
        buf, tol = p.break_buffer_atr * a, p.retest_tolerance_atr * a
        s, ps = _side(c, e), _side(bars[i - 1].c, ema_v[i - 1])  # type: ignore[arg-type]

        if s == 1 and ps <= 0:
            emit(i, "close_above_ema", "bull")
        elif s == -1 and ps >= 0:
            emit(i, "close_below_ema", "bear")

        # 1) esito del breakout in attesa
        if pend is not None:
            d, idx = pend
            if d == 1 and c < e - buf:
                emit(
                    i,
                    "false_breakout_bull",
                    "bear",
                    break_ts=bars[idx].ts.isoformat(),
                    bars_to_fail=i - idx,
                )
                pend = None
            elif d == -1 and c > e + buf:
                emit(
                    i,
                    "false_breakout_bear",
                    "bull",
                    break_ts=bars[idx].ts.isoformat(),
                    bars_to_fail=i - idx,
                )
                pend = None
            elif i - idx >= p.false_break_bars:
                active = {"dir": d, "idx": idx, "retested": False}
                pend = None

        # 2) nuovo breakout (solo a chiusura, oltre il buffer, partendo dal lato opposto)
        prev_sides = [_side(bars[i - k].c, ema_v[i - k]) for k in range(1, p.pre_bars + 1)]  # type: ignore[arg-type]
        if c > e + buf and all(x <= 0 for x in prev_sides):
            emit(i, "ema_break_bull", "bull", momentum_atr=(c - e) / a)
            pend, active = (1, i), None
        elif c < e - buf and all(x >= 0 for x in prev_sides):
            emit(i, "ema_break_bear", "bear", momentum_atr=(e - c) / a)
            pend, active = (-1, i), None

        # 3) retest
        if active is not None:
            d = active["dir"]
            if (
                i - active["idx"] > p.retest_lookback
                or (d == 1 and c < e - buf)
                or (d == -1 and c > e + buf)
            ):
                active = None
            elif not active["retested"] and i > active["idx"]:
                if d == 1 and bars[i].l <= e + tol and c > e:
                    emit(i, "retest_bull", "bull", break_ts=bars[active["idx"]].ts.isoformat())
                    active["retested"] = True
                elif d == -1 and bars[i].h >= e - tol and c < e:
                    emit(i, "retest_bear", "bear", break_ts=bars[active["idx"]].ts.isoformat())
                    active["retested"] = True
    return events
