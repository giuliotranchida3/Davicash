"""Parametri dell'analisi tecnica. Ogni evento salvato riporta PARAMS_VERSION."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

PARAMS_VERSION = "ta-1"


@dataclass(frozen=True)
class EmaParams:
    period: int = 21
    atr_period: int = 14
    break_buffer_atr: float = 0.10  # la chiusura deve superare l'EMA di almeno 0.10 ATR
    pre_bars: int = 2  # barre precedenti che devono stare sul lato opposto
    false_break_bars: int = 3  # entro quante barre un breakout che rientra è "falso"
    retest_tolerance_atr: float = 0.25
    retest_lookback: int = 30


@dataclass(frozen=True)
class PatternParams:
    context_bars: int = 3  # barre per misurare il trend precedente
    context_min_atr: float = 0.5  # movimento minimo precedente (in ATR) per qualificare il contesto
    min_range_atr: float = 0.5  # range minimo della candela (filtra il rumore)
    doji_body_ratio: float = 0.10  # corpo <= 10% del range
    doji_min_range_atr: float = 0.3
    shadow_body_mult: float = 2.0  # ombra lunga >= 2 x corpo (hammer / shooting star)
    opposite_shadow_max: float = 0.10  # ombra opposta <= 10% del range
    min_body_range: float = 0.05  # il corpo deve essere >= 5% del range (altrimenti è un doji)
    engulf_min_body_atr: float = 0.30
    star_first_body_range: float = 0.60
    star_first_body_atr: float = 0.50
    star_middle_body_max: float = 0.30  # corpo centrale <= 30% del primo
    star_last_body_atr: float = 0.40


@dataclass(frozen=True)
class StructureParams:
    # barre per lato per confermare uno swing (fractal)
    swing_n: dict[str, int] = field(
        default_factory=lambda: {"M1": 3, "M5": 3, "M15": 2, "H1": 2, "H4": 2, "D1": 2}
    )


@dataclass(frozen=True)
class TAParams:
    ema: EmaParams = field(default_factory=EmaParams)
    patterns: PatternParams = field(default_factory=PatternParams)
    structure: StructureParams = field(default_factory=StructureParams)
    min_bars: int = 60  # sotto questa soglia: "insufficient_data", nessun evento
    window_bars: int = 600  # barre caricate per ogni analisi (convergenza EMA)
    persist_tail: int = 20  # in modalità live si salvano gli eventi delle ultime N barre

    def to_dict(self) -> dict[str, object]:
        return asdict(self)
