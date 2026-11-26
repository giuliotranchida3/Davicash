"""Parametri del motore di flusso. FLOW_VERSION viene salvata su ogni evento."""

from __future__ import annotations

from dataclasses import asdict, dataclass

FLOW_VERSION = "flow-1"


@dataclass(frozen=True)
class FlowParams:
    atr_period: int = 14
    vol_window: int = 50  # barre PRECEDENTI usate per mediana/MAD del volume
    spike_z: float = 3.0  # volume_spike: z robusto >= 3
    pressure_buy_pct: float = (
        70.0  # pressione compratrice: posizione della chiusura nel range >= 70%
    )
    pressure_sell_pct: float = 30.0  # ... venditrice: <= 30%
    pressure_vol_ratio: float = 1.5  # attività: volume >= 1.5 x mediana (se il volume esiste)
    pressure_range_atr: float = 1.2  # attività senza volume: range >= 1.2 ATR
    range_expansion_atr: float = 2.0
    accum_window: int = 20
    accum_progress_atr: float = 1.0  # |close finale - close iniziale| <= 1 ATR
    accum_range_atr: float = 3.0  # range della finestra <= 3 ATR (consolidamento)
    accum_ratio: float = 0.15  # flusso netto stimato >= +15% (acc.) / <= -15% (distr.)
    min_bars: int = 60
    profile_bins: int = 48
    value_area: float = 0.70
    hvn_sigma: float = 0.5  # HVN: massimo locale >= media + 0.5 sigma
    lvn_ratio: float = 0.6  # LVN: minimo tra due HVN <= 0.6 x il piu' basso dei due HVN

    def to_dict(self) -> dict[str, object]:
        return asdict(self)
