"""Configurazione applicativa modificabile (tabella `settings`), validata e con default sicuri.

Sezioni: risk, strategy, news, sim, instrument, notify, mode. Nessuna modifica rende possibile il trading reale:
la modalità LIVE è SEMPRE rifiutata (non esiste codice di collegamento ai broker).
"""

from __future__ import annotations

import dataclasses
import typing
from dataclasses import fields, is_dataclass, replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from davicash.data.types import TIMEFRAMES
from davicash.models import Setting
from davicash.news.engine import NewsParams
from davicash.trading.params import (
    INSTRUMENT_PRESETS,
    DecayParams,
    InstrumentSpec,
    RadarParams,
    RiskParams,
    SimParams,
    StrategyParams,
)

NOTIFY_CATEGORIES = [
    "new_signal_buy",
    "new_signal_sell",
    "approaching",
    "entry_hit",
    "tp1",
    "tp2",
    "tp3",
    "sl_hit",
    "cancelled",
    "structure_change",
    "volatility",
    "news",
    "connection",
    "circuit_breaker",
]
MODES = ("analysis", "paper", "live")
DEFAULTS: dict[str, Any] = {
    "risk": RiskParams,
    "strategy": StrategyParams,
    "news": NewsParams,
    "sim": SimParams,
    "decay": DecayParams,
    "radar": RadarParams,
    "instrument": InstrumentSpec,
}


class ConfigError(ValueError):
    pass


def _coerce(tp: Any, v: Any) -> Any:
    origin = typing.get_origin(tp)
    if origin is tuple:
        return tuple(v)
    if origin is dict:
        return {k: (tuple(x) if isinstance(x, list) else x) for k, x in dict(v).items()}
    if tp is float:
        return float(v)
    if tp is int:
        return int(v)
    if tp is bool:
        if not isinstance(v, bool):
            raise ConfigError(f"valore booleano atteso, ricevuto {v!r}")
        return v
    return v


def merge(cls: type, base: Any, patch: dict[str, Any]) -> Any:
    hints = typing.get_type_hints(cls)
    known = {f.name for f in fields(cls)}
    unknown = set(patch) - known
    if unknown:
        raise ConfigError(f"parametri sconosciuti: {sorted(unknown)}")
    vals: dict[str, Any] = {}
    for k, v in patch.items():
        try:
            nv = _coerce(hints[k], v)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"valore non valido per {k}: {v!r}") from exc
        if isinstance(nv, dict) and isinstance(getattr(base, k), dict):
            nv = {
                **getattr(base, k),
                **nv,
            }  # i dizionari (es. pesi) si fondono con quelli esistenti
        vals[k] = nv
    return replace(base, **vals)


def validate(section: str, obj: Any) -> None:
    try:
        _validate(section, obj)
    except ConfigError:
        raise
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc


def _validate(section: str, obj: Any) -> None:
    if section == "risk":
        r: RiskParams = obj
        checks = [
            (r.capital > 0, "capitale > 0"),
            (0 < r.risk_per_trade_pct <= 5, "rischio per operazione tra 0 e 5%"),
            (0 < r.daily_loss_limit_pct <= 20, "limite giornaliero tra 0 e 20%"),
            (1 <= r.max_concurrent <= 20, "operazioni contemporanee 1-20"),
            (
                r.risk_per_trade_pct <= r.daily_loss_limit_pct,
                "il rischio per operazione non può superare il limite giornaliero",
            ),
            (0 < r.max_aggregate_risk_pct <= 20, "rischio aggregato tra 0 e 20%"),
            (r.min_sl_atr > 0 and r.max_sl_atr >= r.min_sl_atr, "limiti SL in ATR non coerenti"),
            (abs(sum(r.tp_split) - 1) < 1e-6, "tp_split deve sommare 1"),
            (r.assumed_spread >= 0 and r.slippage_min >= 0, "spread/slippage non negativi"),
        ]
    elif section == "strategy":
        s: StrategyParams = obj
        s.validate()
        checks = [
            (
                bool(s.signal_tfs) and all(t in TIMEFRAMES for t in s.signal_tfs),
                "timeframe dei segnali non validi",
            ),
            (
                s.min_signal_score >= s.threshold_watch,
                "min_signal_score deve essere >= soglia di monitoraggio",
            ),
            (s.lookback_bars >= 1 and s.validity_bars >= 1, "finestre >= 1"),
            (s.validity_bars <= 200, "candele di validità (Time-Decay) al massimo 200"),
        ]
    elif section == "radar":
        rr: RadarParams = obj
        checks = [
            (
                0 <= rr.post_kz_penalty <= 30 and 0 <= rr.bias_penalty <= 30,
                "penalità tra 0 e 30 punti",
            ),
            (
                0 <= rr.levels_consumed_penalty <= 30 and 0 <= rr.macro_div_penalty <= 30,
                "penalità tra 0 e 30 punti",
            ),
            (
                0 <= rr.vol_low_penalty <= 30 and 0 <= rr.vol_extreme_penalty <= 30,
                "penalità tra 0 e 30 punti",
            ),
            (
                0 < rr.vol_low_pct < rr.vol_high_pct < rr.vol_extreme_pct <= 100,
                "soglie di percentile non ordinate",
            ),
            (rr.vol_window_bars >= 100, "finestra volatilità almeno 100 barre"),
            (0 <= rr.bias_min_alignment <= 1, "allineamento minimo tra 0 e 1"),
            (0 <= rr.post_kz_minutes <= 1440, "finestra post-Killzone tra 0 e 1440 minuti"),
            (
                all(t in ("M15", "H1", "H4") for t in rr.bias_tfs) and len(rr.bias_tfs) >= 2,
                "bias: almeno 2 TF tra M15, H1, H4",
            ),
            (
                len(rr.corr_windows) == 3 and all(w >= 8 for w in rr.corr_windows),
                "finestre di correlazione non valide",
            ),
        ]
    elif section == "news":
        n: NewsParams = obj
        checks = [
            (n.before_min >= 0 and n.after_min >= 0, "finestre non negative"),
            (n.min_impact in ("low", "medium", "high"), "impatto minimo non valido"),
        ]
    elif section == "sim":
        s2: SimParams = obj
        checks = [
            (s2.spread >= 0 and s2.commission_per_lot >= 0, "spread/commissioni non negativi")
        ]
    elif section == "instrument":
        obj.validate()
        checks = [(True, "")]
    else:
        checks = [(True, "")]
    for ok, msg in checks:
        if not ok:
            raise ConfigError(msg)


def to_plain(obj: Any) -> dict[str, Any]:
    if is_dataclass(obj) and not isinstance(obj, type):
        return dataclasses.asdict(obj)
    return dict(obj)


async def _stored(session: AsyncSession, key: str) -> dict[str, Any]:
    row = (await session.execute(select(Setting).where(Setting.key == key))).scalar_one_or_none()
    return dict(row.value) if row else {}


async def load(session: AsyncSession, section: str) -> Any:
    """Parametri effettivi = default + override salvati. Override non più validi vengono ignorati."""
    cls = DEFAULTS[section]
    base = cls()
    stored = await _stored(session, section)
    if section == "instrument" and "preset" in stored:
        base = INSTRUMENT_PRESETS.get(stored["preset"], base)
        stored = {k: v for k, v in stored.items() if k != "preset"}
    try:
        obj = merge(cls, base, stored)
        validate(section, obj)
        return obj
    except (ConfigError, ValueError):
        return base


async def save(session: AsyncSession, section: str, patch: dict[str, Any]) -> dict[str, Any]:
    if section not in DEFAULTS:
        raise ConfigError(f"sezione sconosciuta: {section}")
    cls = DEFAULTS[section]
    cur = await load(session, section)
    stored = await _stored(session, section)
    preset = patch.pop("preset", None) if section == "instrument" else None
    if preset is not None:
        if preset not in INSTRUMENT_PRESETS:
            raise ConfigError(f"preset sconosciuto: {preset}")
        cur = INSTRUMENT_PRESETS[preset]
    new = merge(cls, cur, patch)
    validate(section, new)
    value = {**stored, **patch}
    if preset is not None:
        value["preset"] = preset
    await _put(session, section, value)
    return to_plain(new)


async def _put(session: AsyncSession, key: str, value: dict[str, Any]) -> None:
    stmt = insert(Setting).values(key=key, value=value)
    await session.execute(
        stmt.on_conflict_do_update(index_elements=["key"], set_={"value": stmt.excluded.value})
    )


async def get_notify(session: AsyncSession) -> dict[str, bool]:
    stored = await _stored(session, "notify")
    return {c: bool(stored.get(c, True)) for c in NOTIFY_CATEGORIES}


async def save_notify(session: AsyncSession, patch: dict[str, Any]) -> dict[str, bool]:
    bad = set(patch) - set(NOTIFY_CATEGORIES)
    if bad:
        raise ConfigError(f"categorie sconosciute: {sorted(bad)}")
    if not all(isinstance(v, bool) for v in patch.values()):
        raise ConfigError("i valori devono essere true/false")
    cur = await get_notify(session)
    cur.update(patch)
    await _put(session, "notify", cur)
    return cur


async def get_mode(session: AsyncSession, default: str = "paper") -> str:
    m = (await _stored(session, "mode")).get("mode", default)
    return m if m in ("analysis", "paper") else default  # 'live' non è mai effettivo


async def set_mode(session: AsyncSession, mode: str) -> str:
    if mode == "live":
        raise ConfigError(
            "LIVE TRADING non è abilitato: nessun collegamento a broker è implementato in questa versione"
        )
    if mode not in MODES:
        raise ConfigError(f"modalità sconosciuta: {mode}")
    await _put(session, "mode", {"mode": mode})
    return mode
