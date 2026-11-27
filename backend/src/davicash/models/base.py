from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

PRICE = Numeric(14, 5)


class Base(DeclarativeBase):
    pass


class Candle(Base):
    """Candela OHLC reale ricevuta dal provider. Scritta con upsert idempotente."""

    __tablename__ = "candles"
    __table_args__ = (PrimaryKeyConstraint("symbol", "timeframe", "ts_open"),)

    symbol: Mapped[str] = mapped_column(String(16))
    timeframe: Mapped[str] = mapped_column(String(4))
    ts_open: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    open: Mapped[Decimal] = mapped_column(PRICE)
    high: Mapped[Decimal] = mapped_column(PRICE)
    low: Mapped[Decimal] = mapped_column(PRICE)
    close: Mapped[Decimal] = mapped_column(PRICE)
    volume: Mapped[int] = mapped_column(default=0)
    source: Mapped[str] = mapped_column(String(32))
    # Qualità: M1 = 1/1; timeframe superiori = n. M1 trovate / attese (mercato aperto).
    n_source: Mapped[int] = mapped_column(Integer, server_default="1")
    n_expected: Mapped[int] = mapped_column(Integer, server_default="1")
    complete: Mapped[bool] = mapped_column(Boolean, server_default="true")
    inserted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SystemHeartbeat(Base):
    """Una riga per componente (engine, api, feed): stato e ultimo segno di vita."""

    __tablename__ = "system_heartbeat"

    component: Mapped[str] = mapped_column(String(32), primary_key=True)
    status: Mapped[str] = mapped_column(String(16))
    detail: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict[str, object]] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DataGap(Base):
    """Buco nelle candele M1 con mercato aperto. status: open | filled | unfillable."""

    __tablename__ = "data_gaps"
    __table_args__ = (UniqueConstraint("symbol", "timeframe", "gap_start"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    timeframe: Mapped[str] = mapped_column(String(4), default="M1")
    gap_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    gap_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # esclusivo
    status: Mapped[str] = mapped_column(String(12), default="open")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AnalysisEvent(Base):
    """Evento di analisi tecnica (EMA / candele / struttura) generato a chiusura di una candela."""

    __tablename__ = "analysis_events"
    __table_args__ = (UniqueConstraint("symbol", "timeframe", "ts", "kind"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    timeframe: Mapped[str] = mapped_column(String(4))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # apertura della candela
    category: Mapped[str] = mapped_column(String(12))
    kind: Mapped[str] = mapped_column(String(32))
    direction: Mapped[str] = mapped_column(String(8))
    price: Mapped[Decimal] = mapped_column(PRICE)
    details: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    params_version: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AnalysisSnapshot(Base):
    """Ultimo stato di analisi per timeframe (EMA, distanza, trend, swing)."""

    __tablename__ = "analysis_snapshots"
    __table_args__ = (PrimaryKeyConstraint("symbol", "timeframe"),)

    symbol: Mapped[str] = mapped_column(String(16))
    timeframe: Mapped[str] = mapped_column(String(4))
    last_bar_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20))
    data: Mapped[dict[str, object]] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SMCZone(Base):
    """Zona SMC (FVG, Order Block) o livello di liquidità (EQH/EQL) con stato corrente."""

    __tablename__ = "smc_zones"
    __table_args__ = (UniqueConstraint("symbol", "timeframe", "kind", "direction", "anchor_ts"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    timeframe: Mapped[str] = mapped_column(String(4))
    kind: Mapped[str] = mapped_column(String(4))  # fvg | ob | eqh | eql
    direction: Mapped[str] = mapped_column(String(8))
    top: Mapped[Decimal] = mapped_column(PRICE)
    bottom: Mapped[Decimal] = mapped_column(PRICE)
    anchor_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    formed_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    state: Mapped[str] = mapped_column(String(12))
    fill_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    retest_count: Mapped[int] = mapped_column(Integer, default=0)
    first_touch_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    details: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    params_version: Mapped[str] = mapped_column(String(16))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CotReport(Base):
    """Report COT settimanale (CFTC, Disaggregated Futures Only, oro COMEX). Dato osservato settimanale."""

    __tablename__ = "cot_reports"
    __table_args__ = (PrimaryKeyConstraint("market_code", "report_date"),)

    market_code: Mapped[str] = mapped_column(String(8))
    report_date: Mapped[date] = mapped_column(Date)
    open_interest: Mapped[int] = mapped_column(BigInteger)
    change_open_interest: Mapped[int] = mapped_column(BigInteger)
    categories: Mapped[dict[str, object]] = mapped_column(JSONB)
    totals: Mapped[dict[str, object]] = mapped_column(JSONB)
    source: Mapped[str] = mapped_column(String(32), default="cftc:72hh-3qpy")
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Signal(Base):
    """Segnale operativo (simulato) con piano, spiegazione, esito e collegamento al ciclo di vita."""

    __tablename__ = "signals"
    __table_args__ = (UniqueConstraint("fingerprint"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    timeframe: Mapped[str] = mapped_column(String(4))
    direction: Mapped[str] = mapped_column(String(4))  # BUY | SELL
    status: Mapped[str] = mapped_column(
        String(20)
    )  # pending open tp1 tp2 closed_tp3 closed_sl closed_be cancelled expired invalidated liquidity_consumed
    score: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    level: Mapped[str] = mapped_column(String(20))
    bar_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # apertura barra del segnale
    created_ts: Mapped[datetime] = mapped_column(
        DateTime(timezone=True)
    )  # chiusura barra = istante del segnale
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    entry: Mapped[Decimal] = mapped_column(PRICE)
    entry_type: Mapped[str] = mapped_column(String(8))
    sl: Mapped[Decimal] = mapped_column(PRICE)
    tp1: Mapped[Decimal] = mapped_column(PRICE)
    tp2: Mapped[Decimal] = mapped_column(PRICE)
    tp3: Mapped[Decimal] = mapped_column(PRICE)
    lots: Mapped[Decimal] = mapped_column(Numeric(12, 4))
    risk_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    risk_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    mode: Mapped[str] = mapped_column(String(10))
    strategy_version: Mapped[str] = mapped_column(String(24))
    fingerprint: Mapped[str] = mapped_column(String(40))
    explanation: Mapped[list[str]] = mapped_column(JSONB)
    families: Mapped[list[str]] = mapped_column(JSONB)
    confs: Mapped[dict[str, object]] = mapped_column(JSONB)
    plan: Mapped[dict[str, object]] = mapped_column(JSONB)
    decision: Mapped[dict[str, object]] = mapped_column(JSONB)
    result: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    params_snapshot: Mapped[dict[str, object]] = mapped_column(JSONB)
    filled: Mapped[bool] = mapped_column(Boolean, default=False)
    opened_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pnl: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    r_multiple: Mapped[Decimal | None] = mapped_column(Numeric(8, 3), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SignalEvent(Base):
    __tablename__ = "signal_events"
    __table_args__ = (UniqueConstraint("signal_id", "ts", "type"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    signal_id: Mapped[int] = mapped_column(BigInteger)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    type: Mapped[str] = mapped_column(String(24))
    price: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    lots: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=0)
    note: Mapped[str] = mapped_column(String(200), default="")


class Notification(Base):
    """Coda di notifiche (outbox): sopravvive ai riavvii; dedupe_key impedisce duplicati."""

    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("dedupe_key"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    dedupe_key: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(24))
    signal_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    text: Mapped[str] = mapped_column(String(4000))
    status: Mapped[str] = mapped_column(
        String(12), default="pending"
    )  # pending sent failed skipped
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    external_id: Mapped[str | None] = mapped_column(String(40), nullable=True)


class NewsEventRow(Base):
    __tablename__ = "news_events"

    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    currency: Mapped[str] = mapped_column(String(8))
    impact: Mapped[str] = mapped_column(String(8))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    forecast: Mapped[str | None] = mapped_column(String(40), nullable=True)
    previous: Mapped[str | None] = mapped_column(String(40), nullable=True)
    actual: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(12))  # confirmed | unconfirmed
    category: Mapped[str] = mapped_column(String(20))
    key_event: Mapped[bool] = mapped_column(Boolean, default=False)
    tz_original: Mapped[str | None] = mapped_column(String(12), nullable=True)
    url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    reaction: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BacktestRun(Base):
    __tablename__ = "backtest_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    status: Mapped[str] = mapped_column(String(10))  # running done failed
    tf: Mapped[str] = mapped_column(String(4))
    start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    label: Mapped[str] = mapped_column(String(80), default="")
    strategy_version_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    params: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    report: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    coverage: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    decisions: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    assumptions: Mapped[list[str]] = mapped_column(JSONB, default=list)
    trades: Mapped[list[dict[str, object]]] = mapped_column(JSONB, default=list)
    error: Mapped[str | None] = mapped_column(String(400), nullable=True)


class StrategyVersion(Base):
    """Versione delle regole. Le proposte NON diventano attive senza approvazione esplicita."""

    __tablename__ = "strategy_versions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(60))
    params: Mapped[dict[str, object]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(
        String(12)
    )  # active proposed backtested approved rejected retired
    parent_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    rationale: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    results: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(60), nullable=True)


class AccessLog(Base):
    __tablename__ = "access_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ip: Mapped[str] = mapped_column(String(64))
    event: Mapped[str] = mapped_column(String(24))
    path: Mapped[str] = mapped_column(String(120), default="")
    user_agent: Mapped[str] = mapped_column(String(200), default="")


class SpreadStat(Base):
    """Spread osservato (ask-bid) aggregato per minuto. Solo quotazioni bid/ask reali del provider."""

    __tablename__ = "spread_stats"
    __table_args__ = (PrimaryKeyConstraint("symbol", "minute"),)

    symbol: Mapped[str] = mapped_column(String(16))
    minute: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(32))
    n: Mapped[int] = mapped_column(Integer)
    avg: Mapped[Decimal] = mapped_column(PRICE)
    min: Mapped[Decimal] = mapped_column(PRICE)
    max: Mapped[Decimal] = mapped_column(PRICE)
    last_bid: Mapped[Decimal] = mapped_column(PRICE)
    last_ask: Mapped[Decimal] = mapped_column(PRICE)


class RadarSnapshot(Base):
    """Snapshot deterministico di una decisione (stessi input = stesso id = sha1 del contenuto canonico)."""

    __tablename__ = "radar_snapshots"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # istante della decisione
    kind: Mapped[str] = mapped_column(String(16))  # signal | blocked
    signal_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MacroBar(Base):
    """Barre di strumenti macro (DXY, US10Y) dal provider macro. Nessun dato inventato: vuota se non collegato."""

    __tablename__ = "macro_bars"
    __table_args__ = (PrimaryKeyConstraint("symbol", "timeframe", "ts_open"),)

    symbol: Mapped[str] = mapped_column(String(16))
    timeframe: Mapped[str] = mapped_column(String(4))
    ts_open: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    open: Mapped[Decimal] = mapped_column(PRICE)
    high: Mapped[Decimal] = mapped_column(PRICE)
    low: Mapped[Decimal] = mapped_column(PRICE)
    close: Mapped[Decimal] = mapped_column(PRICE)
    source: Mapped[str] = mapped_column(String(32))


class SystemEvent(Base):
    """Registro eventi di sistema (es. CIRCUIT BREAKER ATTIVATO). `key` unica = idempotenza."""

    __tablename__ = "system_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    kind: Mapped[str] = mapped_column(String(32))
    key: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True)
    detail: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
