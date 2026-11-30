from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["development", "production"] = "development"
    # Unico valore ammesso in v1: nessuna esecuzione reale di ordini.
    execution_mode: Literal["paper"] = "paper"
    log_level: str = "INFO"
    database_url: str = "postgresql+asyncpg://davicash:davicash@localhost:5432/davicash"

    data_provider: Literal["twelvedata", "oanda"] = "twelvedata"
    twelvedata_api_key: str = ""
    # Dati macro per il Radar (DXY, US10Y): "none" = non collegati (il Radar lo dichiara, nessun effetto sul punteggio)
    macro_provider: Literal["none", "twelvedata"] = "none"
    macro_dxy_symbol: str = "DXY"
    macro_us10y_symbol: str = "US10Y"
    macro_poll_interval_s: float = 900.0
    # Intervalli di polling. Piano gratuito Twelve Data: ~800 richieste/giorno => >=120 s.
    candle_poll_interval_s: float = 120.0
    quote_poll_interval_s: float = 2.0  # usato solo se il provider offre bid/ask
    market_closed_poll_interval_s: float = 300.0
    candle_fetch_count: int = 10
    # Oltre questa età (mercato aperto) i dati sono "in ritardo" e non si emettono segnali.
    fresh_max_age_s: float = 240.0
    backfill_days: int = 90  # D1 richiede ~60+ giorni per avere EMA21 affidabile
    dashboard_token: str = ""  # (legacy) token statico opzionale per REST e WebSocket
    auth_enabled: bool | None = None  # None => attivo in produzione, spento in sviluppo
    admin_password_hash: str = ""  # argon2 (python -m davicash.core.hashpw)
    jwt_secret: str = ""  # >= 32 caratteri
    jwt_ttl_hours: int = 12
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    operation_mode: str = "paper"  # analysis | paper  (live NON esiste)
    trading_eval_interval_s: float = 30.0
    backup_dir: str = "/backups"

    oanda_api_token: str = ""
    oanda_account_id: str = ""
    oanda_environment: Literal["practice", "live"] = "practice"
    symbol: str = "XAU_USD"

    heartbeat_interval_s: int = 30

    @field_validator("oanda_environment")
    @classmethod
    def _no_live(cls, v: str) -> str:
        if v == "live":
            raise ValueError("OANDA 'live' non è ammesso: DAVICASH opera solo in simulazione")
        return v

    @property
    def auth_required(self) -> bool:
        return (
            self.auth_enabled if self.auth_enabled is not None else self.environment == "production"
        )

    @property
    def asyncpg_dsn(self) -> str:
        return self.database_url.replace("+asyncpg", "")

    @property
    def sync_database_url(self) -> str:
        return self.database_url.replace("+asyncpg", "+psycopg2")


@lru_cache
def get_settings() -> Settings:
    return Settings()
