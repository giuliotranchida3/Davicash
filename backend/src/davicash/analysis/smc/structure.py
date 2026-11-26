"""BOS e CHoCH come macchina a stati (solo barre <= i: nessun lookahead).

Livelli: `sh` = ultimo swing high noto, `sl` = ultimo swing low noto; ogni livello si "consuma" alla
prima rottura confermata e viene sostituito dal nuovo swing.
Trend (None | bull | bear). Per una barra i e un livello L non consumato:
- tentativo di rottura rialzista: high[i] > L ; ribassista: low[i] < L
- CONFERMATA se la chiusura è oltre il livello (close > L + b rialzista; close < L - b ribassista, b = confirm_buffer_atr*ATR)
- NON confermata (solo ombra): evento `*_unconfirmed_*`, una sola volta per livello
Classificazione della rottura confermata:
- BOS  (`bos_bull/bear`): rottura nella direzione del trend (o trend ancora None: primo BOS, `initial`=True)
- CHoCH (`choch_bull/bear`): rottura nel verso opposto al trend (rompe l'ultimo swing low in trend bull / swing high in bear);
  è la prima indicazione di inversione. Il trend diventa quello nuovo e il CHoCH resta "in attesa".
- `choch_confirmed_*`: il primo BOS successivo nella direzione del nuovo trend conferma il CHoCH.
- Rottura FALSA (`false_bos_*`, `false_choch_*`): entro `fail_bars` barre dalla rottura confermata una chiusura
  rientra oltre il livello di almeno false_break_buffer_atr*ATR; trend e livello vengono ripristinati.
  (Limite: eventuali `choch_confirmed_*` già emessi non vengono ritirati.)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from davicash.analysis.smc.params import SMCParams
from davicash.analysis.smc.swings import by_confirmation
from davicash.analysis.smc.types import Swing
from davicash.analysis.types import Bar, TAEvent


@dataclass(slots=True)
class _Level:
    price: float
    idx: int
    ts: datetime
    consumed: bool = False
    attempt_idx: int | None = None


def smc_structure(
    bars: list[Bar], atr_v: list[float | None], swings: list[Swing], tf: str, p: SMCParams
) -> tuple[list[TAEvent], list[dict[str, Any]], dict[str, Any]]:
    conf = by_confirmation(swings)
    events: list[TAEvent] = []
    breaks: list[dict[str, Any]] = []
    trend: str | None = None
    pending: dict[str, Any] | None = None
    sh: _Level | None = None
    sl: _Level | None = None
    recent: list[dict[str, Any]] = []

    def emit(i: int, kind: str, direction: str, **d: Any) -> None:
        events.append(TAEvent(tf, bars[i].ts, "smc", kind, direction, bars[i].c, d))

    for i in range(len(bars)):
        for s in conf.get(i, []):
            lv = _Level(s.price, s.idx, s.ts)
            if s.kind == "high":
                sh = lv
            else:
                sl = lv
        a = atr_v[i]
        fbuf = p.false_break_buffer_atr * a if a else 0.0
        cbuf = p.confirm_buffer_atr * a if a else 0.0
        c, h, lo = bars[i].c, bars[i].h, bars[i].l

        for r in list(recent):  # 1) rotture confermate che rientrano = false
            if i - r["idx"] > p.fail_bars:
                recent.remove(r)
                continue
            lvl: _Level = r["level"]
            failed = c < lvl.price - fbuf if r["dir"] == "bull" else c > lvl.price + fbuf
            if failed:
                opp = "bear" if r["dir"] == "bull" else "bull"
                emit(
                    i,
                    f"false_{r['kind']}_{r['dir']}",
                    opp,
                    level=lvl.price,
                    level_ts=lvl.ts.isoformat(),
                    break_ts=bars[r["idx"]].ts.isoformat(),
                    bars_to_fail=i - r["idx"],
                )
                trend, pending = r["prev_trend"], r["prev_pending"]
                lvl.consumed = False
                recent.remove(r)

        for lvl_, d in ((sh, "bull"), (sl, "bear")):  # 2) nuove rotture
            if lvl_ is None or lvl_.consumed:
                continue
            attempt = h > lvl_.price if d == "bull" else lo < lvl_.price
            if not attempt:
                continue
            kind = "bos" if trend in (None, d) else "choch"
            confirmed = c > lvl_.price + cbuf if d == "bull" else c < lvl_.price - cbuf
            if not confirmed:
                if lvl_.attempt_idx is None:
                    lvl_.attempt_idx = i
                    emit(
                        i,
                        f"{kind}_unconfirmed_{d}",
                        d,
                        level=lvl_.price,
                        level_ts=lvl_.ts.isoformat(),
                        extreme=h if d == "bull" else lo,
                    )
                continue
            lvl_.consumed = True
            prev_trend, prev_pending = trend, pending
            emit(
                i,
                f"{kind}_{d}",
                d,
                level=lvl_.price,
                level_ts=lvl_.ts.isoformat(),
                initial=trend is None,
                bars_since_first_attempt=None if lvl_.attempt_idx is None else i - lvl_.attempt_idx,
            )
            breaks.append(
                {"idx": i, "dir": d, "kind": kind, "level": lvl_.price, "level_idx": lvl_.idx}
            )
            trend = d
            if kind == "choch":
                pending = {"dir": d, "idx": i}
            elif pending is not None and pending["dir"] == d:
                emit(
                    i,
                    f"choch_confirmed_{d}",
                    d,
                    choch_ts=bars[pending["idx"]].ts.isoformat(),
                    level=lvl_.price,
                    level_ts=lvl_.ts.isoformat(),
                )
                pending = None
            recent.append(
                {
                    "idx": i,
                    "kind": kind,
                    "dir": d,
                    "level": lvl_,
                    "prev_trend": prev_trend,
                    "prev_pending": prev_pending,
                }
            )

    snap = {
        "trend": trend,
        "choch_pending": None
        if pending is None
        else {"dir": pending["dir"], "ts": bars[pending["idx"]].ts.isoformat()},
        "last_swing_high": None
        if sh is None
        else {"price": sh.price, "ts": sh.ts.isoformat(), "consumed": sh.consumed},
        "last_swing_low": None
        if sl is None
        else {"price": sl.price, "ts": sl.ts.isoformat(), "consumed": sl.consumed},
    }
    return events, breaks, snap
