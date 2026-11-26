"""Parametri SMC. SMC_VERSION viene salvata su ogni evento/zona."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

SMC_VERSION = "smc-1"


@dataclass(frozen=True)
class SMCParams:
    # barre per lato per confermare uno swing (fractal, disuguaglianze strette)
    swing_n: dict[str, int] = field(
        default_factory=lambda: {"M1": 3, "M5": 3, "M15": 2, "H1": 2, "H4": 2, "D1": 2}
    )
    atr_period: int = 14
    confirm_buffer_atr: float = (
        0.0  # BOS/CHoCH confermato se close oltre il livello di > questo buffer
    )
    false_break_buffer_atr: float = (
        0.10  # rientro oltre il livello di almeno 0.10 ATR = rottura falsa
    )
    fail_bars: int = 3  # finestra (barre) per dichiarare falsa una rottura confermata
    fvg_min_atr: float = 0.10  # ampiezza minima FVG
    eq_tol_atr: float = 0.10  # due swing sono "uguali" se |delta| <= 0.10 ATR
    eq_min_gap: int = 3  # barre minime tra i due swing uguali
    eq_lookback: int = 120  # barre massime tra i due swing uguali
    reclaim_bars: int = 3  # barre entro cui il prezzo deve rientrare dopo uno sweep
    max_pools: int = 40
    ob_lookback: int = 30  # barre indietro dal break per trovare l'origine dell'impulso
    ob_search_back: int = 3  # candele a ritroso dall'estremo per trovare l'ultima opposta
    ob_min_impulse_atr: float = 1.0  # impulso minimo (close del break - estremo OB) in ATR
    min_bars: int = 60

    def to_dict(self) -> dict[str, object]:
        return asdict(self)
