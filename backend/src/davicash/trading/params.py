"""Parametri della strategia, del rischio e della simulazione. Tutto configurabile e versionato.

STRATEGY_VERSION identifica il set di regole: ogni segnale salva la versione e uno snapshot dei parametri.
Le soglie e i pesi sono PUNTI DI PARTENZA ragionati, NON validati: vanno verificati con il backtest.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from typing import Any

STRATEGY_VERSION = (
    "strategy-2"  # 2: Time-Decay (scadenza a candele, TP1 pre-ingresso, liquidità consumata)
)

# Pesi per FAMIGLIA di conferma (somma 100). Ogni famiglia conta al massimo una volta.
DEFAULT_WEIGHTS: dict[str, float] = {
    "ema": 12,  # prezzo oltre EMA21 / breakout confermato (stessa famiglia: un solo evento conta)
    "pattern": 10,  # engulfing (10), star (8), hammer/shooting star (6): conta il migliore
    "structure": 15,  # CHoCH confermato (15), CHoCH (13), BOS (12): conta il migliore (stessa rottura)
    "fvg": 10,  # FVG nella direzione, aperto/parziale, con prezzo dentro (10) o vicino (7)
    "ob": 5,  # Order Block nella direzione, SOLO se non nato dalla stessa rottura già contata
    "sweep": 12,  # sweep di liquidità con rientro (12), senza rientro (6)
    "volume": 8,  # pressione con volume tick (8); senza volume solo da range/ATR (4)
    "htf": 16,  # contesto dei timeframe superiori (trend SMC + lato EMA21)
    "space": 12,  # spazio verso il primo ostacolo, in multipli del rischio (>=2R: 12; >=1.5R: 9; >=1.2R: 6)
}


@dataclass(frozen=True)
class StrategyParams:
    signal_tfs: tuple[str, ...] = ("M15",)
    weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    threshold_watch: float = 50.0  # 50-69 opportunità da monitorare
    threshold_interesting: float = 70.0  # 70-84 segnale interessante
    threshold_high: float = 85.0  # 85-100 alta convergenza
    min_signal_score: float = 70.0  # sotto questa soglia nessun segnale operativo
    lookback_bars: int = 8  # un evento è "recente" se nelle ultime N barre del TF del segnale
    htf_map: dict[str, tuple[str, ...]] = field(
        default_factory=lambda: {
            "M1": ("M5", "M15"),
            "M5": ("M15", "H1"),
            "M15": ("H1", "H4"),
            "H1": ("H4", "D1"),
            "H4": ("D1",),
            "D1": (),
        }
    )
    require_htf_data: bool = (
        True  # veto se manca lo storico sufficiente di un TF superiore configurato
    )
    veto_htf_opposed: bool = True  # veto se TUTTI i TF superiori disponibili sono contrari
    zone_near_atr: float = 1.5  # una zona è "vicina" entro 1.5 ATR dal prezzo
    max_extension_atr: float = (
        2.5  # prezzo già esteso oltre 2.5 ATR dalla EMA21: niente inseguimento
    )
    chase_break_atr: float = 2.0  # prezzo oltre 2 ATR dal livello rotto: niente inseguimento
    contradiction_margin: float = 15.0  # due direzioni entrambe >= watch e vicine: nessun segnale
    min_bars: int = 60
    validity_bars: int = 8  # un ordine limite non eseguito scade dopo N barre
    approach_atr: float = 0.5  # "segnale in avvicinamento" entro 0.5 ATR dall'ingresso
    profile_bars: int = 200  # barre per il volume profile usato dai target

    def validate(self) -> None:
        if abs(sum(self.weights.values()) - 100) > 1e-9:
            raise ValueError(f"i pesi devono sommare 100 (somma={sum(self.weights.values())})")
        if not (
            0 <= self.threshold_watch <= self.threshold_interesting <= self.threshold_high <= 100
        ):
            raise ValueError("soglie non ordinate")

    def level(self, score: float) -> str:
        if score >= self.threshold_high:
            return "high_convergence"
        if score >= self.threshold_interesting:
            return "interesting"
        if score >= self.threshold_watch:
            return "watch"
        return "none"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def with_weights(self, **w: float) -> StrategyParams:
        return replace(self, weights={**self.weights, **w})


@dataclass(frozen=True)
class RiskParams:
    capital: float = 10_000.0
    risk_per_trade_pct: float = 0.5
    daily_loss_limit_pct: float = 2.0
    max_concurrent: int = 3
    max_aggregate_risk_pct: float = 2.0  # rischio aperto totale + nuovo
    min_signal_distance_atr: float = 0.75  # segnali stessa direzione troppo vicini
    assumed_spread: float = 0.30  # prezzo (USD/oz) quando lo spread reale non è disponibile
    spread_warn_mult: float = 2.0
    spread_block_mult: float = 3.0
    slippage_min: float = 0.10
    slippage_atr: float = 0.05  # slippage assunto = max(min, 5% ATR)
    sl_buffer_atr: float = 0.25  # margine oltre il livello di invalidazione
    min_sl_atr: float = 0.8  # lo stop non può essere più stretto di 0.8 ATR
    max_sl_atr: float = 4.0  # oltre 4 ATR il segnale è scartato (rischio non gestibile)
    max_entry_distance_atr: float = 1.5  # ordine limite sulla zona solo entro 1.5 ATR
    min_space_r: float = 1.2  # spazio minimo verso il primo ostacolo (multipli di R)
    tp_min_r: tuple[float, float, float] = (1.0, 1.8, 2.8)
    target_buffer_atr: float = 0.10  # TP posti poco PRIMA del livello
    tp_split: tuple[float, float, float] = (
        0.4,
        0.4,
        0.2,
    )  # quote dei lotti a TP1/TP2/TP3 (somma 1)
    breakeven_after_tp1: bool = True
    breakeven_net: bool = True  # il pareggio dopo TP1 copre le commissioni (pareggio NETTO); senza commissioni = pareggio semplice
    cluster_atr: float = 0.2  # target entro 0.2 ATR vengono fusi

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DecayParams:
    """Time-Decay dei segnali IN ATTESA (mai delle operazioni già eseguite).

    Il numero di candele di validità è `StrategyParams.validity_bars` (candele del timeframe del segnale).
    Qui sono gli interruttori delle altre due regole."""

    tp1_before_entry: bool = (
        True  # annulla se il prezzo raggiunge TP1 senza aver mai eseguito l'ingresso
    )
    liquidity_check: bool = (
        True  # annulla se la liquidità-obiettivo viene raggiunta prima dell'ingresso
    )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RadarParams:
    """Radar: filtri e correzioni del punteggio che il motore decisionale applica a OGNI segnale.

    Penalità e soglie sono PUNTI DI PARTENZA ragionati, NON validati: vanno verificati con il backtest.
    Regola d'oro: un'informazione già contata da una famiglia di conferme (es. contesto HTF) non viene contata due volte:
    qui agisce solo come penalità/blocco, mai come bonus."""

    enabled: bool = True  # master: se False il motore ignora il Radar (restano le sue letture)
    # --- A: sessioni e Killzone ---
    session_filter: bool = (
        False  # se True: nuovi segnali solo con almeno una sessione abilitata attiva
    )
    sess_tokyo: bool = True
    sess_london: bool = True
    sess_newyork: bool = True
    post_kz_minutes: int = (
        180  # «dopo una Killzone» = entro N minuti dalla fine dell'ultima Killzone abilitata
    )
    post_kz_penalty: float = 5.0  # punti sottratti dal punteggio
    # --- C: bias multi-timeframe e liquidità HTF ---
    bias_tfs: tuple[str, ...] = ("M15", "H1", "H4")
    bias_min_alignment: float = 0.34  # sotto questa quota di TF concordi con il segnale: penalità
    bias_penalty: float = 8.0
    levels_consumed_penalty: float = 6.0  # la liquidità HTF dal lato del target è già stata presa
    # --- D: regime di volatilità ---
    vol_window_bars: int = 1000  # finestra storica del percentile (barre M15)
    vol_low_pct: float = 20.0
    vol_high_pct: float = 80.0
    vol_extreme_pct: float = 95.0
    vol_low_penalty: float = 5.0
    vol_extreme_penalty: float = 10.0
    vol_extreme_block: bool = False  # se True: volatilità estrema blocca il segnale
    # --- E: macro (DXY / US10Y) ---
    macro_enabled: bool = True
    corr_windows: tuple[int, int, int] = (16, 96, 480)  # barre M15: 4 ore, 1 giorno, 5 giorni
    corr_min_abs: float = 0.3  # sotto: correlazione non significativa
    macro_div_penalty: float = 5.0
    # --- E: slippage ---
    slippage_warn_atr: float = 0.15  # slippage medio osservato oltre il 15% dell'ATR: avviso

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class InstrumentSpec:
    """Specifica contratto. I broker differiscono: verificare SEMPRE con il proprio broker."""

    name: str = "generic_cfd_100oz"
    contract_size: float = 100.0  # once per 1.0 lotto
    lot_step: float = 0.01
    min_lot: float = 0.01
    max_lot: float = 100.0
    quote_ccy: str = "USD"
    account_ccy: str = "USD"
    usd_to_account: float = (
        1.0  # 1 USD = x valuta del conto (da impostare a mano se il conto non è in USD)
    )

    def validate(self) -> None:
        if self.account_ccy != "USD" and self.usd_to_account == 1.0:
            raise ValueError(
                "conto non in USD: imposta usd_to_account (nessun feed FX disponibile)"
            )
        if self.lot_step <= 0 or self.min_lot <= 0 or self.contract_size <= 0:
            raise ValueError("specifiche strumento non valide")


INSTRUMENT_PRESETS: dict[str, InstrumentSpec] = {
    "generic_cfd_100oz": InstrumentSpec(),  # MT4/MT5 tipico: 1 lotto = 100 oz
    "cfd_1oz_micro": InstrumentSpec("cfd_1oz_micro", 1.0, 0.01, 0.01, 1000.0),
    "oanda_units": InstrumentSpec("oanda_units", 1.0, 1.0, 1.0, 100_000.0),  # OANDA: 1 unità = 1 oz
}


@dataclass(frozen=True)
class SimParams:
    spread: float = 0.30
    commission_per_lot: float = 0.0  # per lotto e per lato (valuta del conto)
    swap_long_per_lot_night: float = 0.0  # valuta del conto; negativo = costo
    swap_short_per_lot_night: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
