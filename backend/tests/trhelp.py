"""Helper per i test del motore operativo. Dati SINTETICI e dichiarati tali."""

from datetime import UTC, datetime, timedelta

from davicash.analysis.flow.types import FBar
from davicash.analysis.smc.types import Swing, Zone
from davicash.analysis.types import TAEvent
from davicash.data.timeframes import TF_MINUTES
from davicash.trading.context import TFState
from davicash.trading.risk import Target, TradePlan

T0 = datetime(2026, 1, 12, 0, 0, tzinfo=UTC)  # lunedì


def fbar(i, o, h, lo, c, v=0.0, tf="M15", t0=T0):
    return FBar(t0 + timedelta(minutes=TF_MINUTES[tf] * i), o, h, lo, c, v)


def mk_state(
    tf="M15",
    n=200,
    close=100.0,
    atr=1.0,
    ema=None,
    zones=(),
    swings=(),
    events=(),
    trend=None,
    volume=0.0,
):
    """TFState costruito a mano: ATR/EMA costanti, zone/swing/eventi forniti dal test."""
    bars = [fbar(i, close, close + 0.5, close - 0.5, close, volume, tf) for i in range(n)]
    st = TFState(tf=tf, bars=bars, status="ok")
    st.idx = {b.ts: i for i, b in enumerate(bars)}
    dur = timedelta(minutes=TF_MINUTES[tf])
    st.close_ts = [b.ts + dur for b in bars]
    st.ema = [close if ema is None else ema] * n
    st.atr = [atr] * n
    st.events = sorted(events, key=lambda e: e.ts)
    for e in st.events:
        st.by_idx.setdefault(st.idx[e.ts], []).append(e)
    st.zones = list(zones)
    groups = {}
    for z in st.zones:
        groups.setdefault((z.kind, z.direction), []).append(z)
    for k, zs in groups.items():
        zs.sort(key=lambda z: st.idx[z.formed_ts])
        st.zone_idx[k] = ([st.idx[z.formed_ts] for z in zs], zs)
    st.swings = sorted(swings, key=lambda s: (s.confirmed_at, s.idx))
    st.swing_conf = [s.confirmed_at for s in st.swings]
    st.trend_arr = [trend] * n
    st.has_volume = volume > 0
    return st


def zone(st_or_tf, kind, direction, top, bottom, formed, state_closed=None, touched=None, tf="M15"):
    t = lambda k: None if k is None else T0 + timedelta(minutes=TF_MINUTES[tf] * k)
    return Zone(
        tf,
        kind,
        direction,
        top,
        bottom,
        t(formed - 1 if formed else 0),
        t(formed),
        "active",
        closed_ts=t(state_closed),
        first_touch_ts=t(touched),
    )


def swing(idx, kind, price, n=2, tf="M15"):
    return Swing(idx, kind, price, T0 + timedelta(minutes=TF_MINUTES[tf] * idx), idx + n)


def event(i, kind, direction, category="smc", tf="M15", price=100.0, **details):
    return TAEvent(
        tf, T0 + timedelta(minutes=TF_MINUTES[tf] * i), category, kind, direction, price, details
    )


def plan(
    direction="bull",
    entry=100.0,
    sl=98.0,
    tps=(102.0, 104.0, 106.0),
    lots=0.1,
    entry_type="limit",
    slip=0.1,
    risk_amount=50.0,
):
    sgn = 1 if direction == "bull" else -1
    risk = abs(entry - sl)
    tg = [Target(x, "test", sgn * (x - entry) / risk) for x in tps]
    return TradePlan(
        direction,
        "M15",
        entry,
        entry_type,
        sl,
        tg,
        lots,
        risk_amount,
        0.5,
        500.0,
        0.2,
        slip,
        "assumed",
        sl,
        "test",
        1.0,
        None,
    )
