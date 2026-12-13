"""Application settings with fail-closed validation.

Safety rules enforced at startup (see docs/IMPLEMENTATION_PLAN.md, section 6):

* ``TRADING_MODE`` defaults to ``observe``. ``auto`` is never a default.
* ``EXECUTION_ENVIRONMENT`` defaults to ``paper``. Live adapters are only allowed when it is
  explicitly ``live`` *and* ``APP_ENV=production``.
* ``auto`` additionally requires ``AUTO_MODE_CONFIRMATION`` with an exact phrase.
* Risk limits must be positive and internally consistent.
* Missing or contradictory values raise :class:`ConfigError` so the process refuses to start.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Self

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

AUTO_MODE_CONFIRMATION_PHRASE = "I_UNDERSTAND_LIVE_RISK"


class ConfigError(RuntimeError):
    """Raised when the configuration is unsafe or inconsistent. The process must not start."""


class AppEnv(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class TradingMode(StrEnum):
    OBSERVE = "observe"
    CONFIRM = "confirm"
    AUTO = "auto"


class ExecutionEnvironment(StrEnum):
    PAPER = "paper"
    DEMO = "demo"
    LIVE = "live"


class MarketType(StrEnum):
    SPOT = "spot"
    FUTURES = "futures"


class LogFormat(StrEnum):
    JSON = "json"
    CONSOLE = "console"


def _split_csv(value: object) -> object:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        frozen=True,
    )

    # --- App -------------------------------------------------------------------------------
    app_env: AppEnv = AppEnv.DEVELOPMENT
    app_host: str = "127.0.0.1"
    app_port: int = Field(default=8000, ge=1, le=65535)
    log_level: str = "INFO"
    log_format: LogFormat = LogFormat.JSON
    timezone: str = "Europe/Vienna"

    # --- Database --------------------------------------------------------------------------
    database_url: SecretStr | None = None
    db_schema: str = Field(default="trading", pattern=r"^[a-z_][a-z0-9_]{0,62}$")
    db_pool_size: int = Field(default=5, ge=1, le=50)

    # --- Signal sources --------------------------------------------------------------------
    discord_bot_token: SecretStr | None = None
    discord_guild_id: int | None = None
    discord_allowed_channel_ids: Annotated[list[int], NoDecode] = Field(default_factory=list)
    discord_allowed_author_ids: Annotated[list[int], NoDecode] = Field(default_factory=list)
    discord_message_content_intent: bool = False

    # --- AI parser -------------------------------------------------------------------------
    ai_provider: str | None = None
    ai_api_key: SecretStr | None = None
    ai_model: str | None = None

    # --- Trading ---------------------------------------------------------------------------
    trading_mode: TradingMode = TradingMode.OBSERVE
    execution_environment: ExecutionEnvironment = ExecutionEnvironment.PAPER
    auto_mode_confirmation: SecretStr | None = None
    enabled_markets: Annotated[list[MarketType], NoDecode] = Field(
        default_factory=lambda: [MarketType.SPOT]
    )
    enabled_exchanges: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["kraken"])

    kraken_spot_api_key: SecretStr | None = None
    kraken_spot_api_secret: SecretStr | None = None
    kraken_futures_api_key: SecretStr | None = None
    kraken_futures_api_secret: SecretStr | None = None

    # --- Risk (conservative defaults; must be confirmed before live) -----------------------
    max_risk_per_trade_percent: Decimal = Field(default=Decimal("0.5"), gt=0, le=5)
    max_open_positions: int = Field(default=3, ge=1, le=50)
    max_total_open_risk_percent: Decimal = Field(default=Decimal("1.5"), gt=0, le=20)
    max_daily_loss_percent: Decimal = Field(default=Decimal("2.0"), gt=0, le=20)
    max_leverage: Decimal = Field(default=Decimal("3"), ge=1, le=10)
    min_risk_reward_ratio: Decimal = Field(default=Decimal("1.5"), gt=0)
    require_stop_loss: bool = True
    max_signal_age_minutes: int = Field(default=30, ge=1, le=1440)
    max_entry_deviation_percent: Decimal = Field(default=Decimal("0.5"), gt=0, le=10)

    kill_switch: bool = False

    @field_validator(
        "discord_allowed_channel_ids",
        "discord_allowed_author_ids",
        "enabled_markets",
        "enabled_exchanges",
        mode="before",
    )
    @classmethod
    def _parse_csv(cls, value: object) -> object:
        return _split_csv(value)

    @field_validator("log_level")
    @classmethod
    def _check_log_level(cls, value: str) -> str:
        level = value.upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"invalid LOG_LEVEL {value!r}")
        return level

    @field_validator("enabled_exchanges")
    @classmethod
    def _only_kraken(cls, value: list[str]) -> list[str]:
        unknown = {v.lower() for v in value} - {"kraken"}
        if unknown:
            raise ValueError(f"unsupported exchanges: {sorted(unknown)}")
        return [v.lower() for v in value]

    @model_validator(mode="after")
    def _safety_rules(self) -> Self:
        errors: list[str] = []

        if not self.enabled_markets:
            errors.append("ENABLED_MARKETS must contain at least one of: spot, futures")

        if self.trading_mode is TradingMode.AUTO:
            confirmation = (
                self.auto_mode_confirmation.get_secret_value()
                if self.auto_mode_confirmation
                else None
            )
            if confirmation != AUTO_MODE_CONFIRMATION_PHRASE:
                errors.append(
                    "TRADING_MODE=auto requires AUTO_MODE_CONFIRMATION="
                    f"{AUTO_MODE_CONFIRMATION_PHRASE}"
                )

        if self.execution_environment is ExecutionEnvironment.LIVE:
            if self.app_env is not AppEnv.PRODUCTION:
                errors.append("EXECUTION_ENVIRONMENT=live is only allowed with APP_ENV=production")
            for market in self.enabled_markets:
                key, secret = self._kraken_credentials(market)
                if key is None or secret is None:
                    errors.append(
                        f"EXECUTION_ENVIRONMENT=live with market {market} requires "
                        f"KRAKEN_{market.upper()}_API_KEY and KRAKEN_{market.upper()}_API_SECRET"
                    )
        elif (
            self.execution_environment is ExecutionEnvironment.DEMO
            and MarketType.SPOT in self.enabled_markets
        ):
            errors.append(
                "EXECUTION_ENVIRONMENT=demo is only available for futures "
                "(Kraken offers no self-service spot sandbox)"
            )

        if self.app_env is AppEnv.PRODUCTION and self.database_url is None:
            errors.append("DATABASE_URL is required in production")

        if self.max_total_open_risk_percent < self.max_risk_per_trade_percent:
            errors.append("MAX_TOTAL_OPEN_RISK_PERCENT must be >= MAX_RISK_PER_TRADE_PERCENT")

        if not self.require_stop_loss and self.execution_environment is not (
            ExecutionEnvironment.PAPER
        ):
            errors.append(
                "REQUIRE_STOP_LOSS=false is only allowed with EXECUTION_ENVIRONMENT=paper"
            )

        if self.discord_bot_token is not None and not self.discord_allowed_channel_ids:
            errors.append("DISCORD_BOT_TOKEN set but DISCORD_ALLOWED_CHANNEL_IDS is empty")

        if errors:
            raise ValueError("; ".join(errors))
        return self

    def _kraken_credentials(self, market: MarketType) -> tuple[SecretStr | None, SecretStr | None]:
        if market is MarketType.SPOT:
            return self.kraken_spot_api_key, self.kraken_spot_api_secret
        return self.kraken_futures_api_key, self.kraken_futures_api_secret

    @property
    def orders_allowed(self) -> bool:
        """True only when the configuration would permit sending (paper/demo/live) orders."""
        return self.trading_mode is not TradingMode.OBSERVE and not self.kill_switch

    def safe_summary(self) -> dict[str, object]:
        """Non-secret configuration overview for logs and the health endpoint."""
        return {
            "app_env": self.app_env.value,
            "trading_mode": self.trading_mode.value,
            "execution_environment": self.execution_environment.value,
            "enabled_markets": [m.value for m in self.enabled_markets],
            "kill_switch": self.kill_switch,
            "database_configured": self.database_url is not None,
            "discord_configured": self.discord_bot_token is not None,
            "kraken_spot_credentials_present": self.kraken_spot_api_key is not None,
            "kraken_futures_credentials_present": self.kraken_futures_api_key is not None,
        }


def load_settings(**overrides: object) -> Settings:
    """Load settings or raise :class:`ConfigError` with a readable message (no secret values)."""
    try:
        return Settings(**overrides)  # type: ignore[arg-type]
    except ValidationError as exc:
        problems = [
            f"{'.'.join(str(p) for p in err['loc']) or 'settings'}: {err['msg']}"
            for err in exc.errors(include_input=False)
        ]
        raise ConfigError("Unsafe or invalid configuration: " + " | ".join(problems)) from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
