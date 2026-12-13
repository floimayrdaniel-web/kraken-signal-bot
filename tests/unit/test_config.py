from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from signalbot.core.config import (
    AUTO_MODE_CONFIRMATION_PHRASE,
    ConfigError,
    ExecutionEnvironment,
    MarketType,
    TradingMode,
    load_settings,
)

LIVE_KEYS = {
    "kraken_spot_api_key": "k",
    "kraken_spot_api_secret": "s",
    "database_url": "postgresql://u:p@h/db",
}


def test_defaults_are_safe() -> None:
    s = load_settings()
    assert s.trading_mode is TradingMode.OBSERVE
    assert s.execution_environment is ExecutionEnvironment.PAPER
    assert s.enabled_markets == [MarketType.SPOT]
    assert s.require_stop_loss is True
    assert s.kill_switch is False
    assert s.orders_allowed is False
    assert s.max_risk_per_trade_percent == Decimal("0.5")


def test_empty_trading_mode_is_rejected_not_defaulted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADING_MODE", "")
    with pytest.raises(ConfigError):
        load_settings()  # an empty value is invalid, not silently "auto"


def test_auto_mode_requires_confirmation_phrase() -> None:
    with pytest.raises(ConfigError, match="AUTO_MODE_CONFIRMATION"):
        load_settings(trading_mode="auto")
    with pytest.raises(ConfigError, match="AUTO_MODE_CONFIRMATION"):
        load_settings(trading_mode="auto", auto_mode_confirmation="yes")
    s = load_settings(trading_mode="auto", auto_mode_confirmation=AUTO_MODE_CONFIRMATION_PHRASE)
    assert s.trading_mode is TradingMode.AUTO


def test_unknown_trading_mode_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADING_MODE", "yolo")
    with pytest.raises(ConfigError, match="trading_mode"):
        load_settings()


def test_live_requires_production() -> None:
    with pytest.raises(ConfigError, match="APP_ENV=production"):
        load_settings(execution_environment="live", **LIVE_KEYS)


def test_live_requires_credentials_for_each_market() -> None:
    with pytest.raises(ConfigError, match="KRAKEN_FUTURES_API_KEY"):
        load_settings(
            app_env="production",
            execution_environment="live",
            enabled_markets="spot,futures",
            **LIVE_KEYS,
        )
    s = load_settings(app_env="production", execution_environment="live", **LIVE_KEYS)
    assert s.execution_environment is ExecutionEnvironment.LIVE


def test_demo_is_futures_only() -> None:
    with pytest.raises(ConfigError, match="futures"):
        load_settings(execution_environment="demo", enabled_markets="spot")
    s = load_settings(execution_environment="demo", enabled_markets="futures")
    assert s.enabled_markets == [MarketType.FUTURES]


def test_csv_parsing_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENABLED_MARKETS", "spot, futures")
    monkeypatch.setenv("DISCORD_ALLOWED_CHANNEL_IDS", "123,456")
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "x")
    s = load_settings()
    assert s.enabled_markets == [MarketType.SPOT, MarketType.FUTURES]
    assert s.discord_allowed_channel_ids == [123, 456]


def test_discord_token_requires_channel_allowlist() -> None:
    with pytest.raises(ConfigError, match="DISCORD_ALLOWED_CHANNEL_IDS"):
        load_settings(discord_bot_token="x")


def test_only_kraken_supported() -> None:
    with pytest.raises(ConfigError, match="unsupported exchanges"):
        load_settings(enabled_exchanges="kraken,binance")


def test_stop_loss_may_only_be_disabled_in_paper() -> None:
    assert load_settings(require_stop_loss=False).require_stop_loss is False
    with pytest.raises(ConfigError, match="REQUIRE_STOP_LOSS"):
        load_settings(
            require_stop_loss=False, execution_environment="demo", enabled_markets="futures"
        )


def test_total_risk_must_cover_single_trade_risk() -> None:
    with pytest.raises(ConfigError, match="MAX_TOTAL_OPEN_RISK_PERCENT"):
        load_settings(max_risk_per_trade_percent="1.0", max_total_open_risk_percent="0.5")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_risk_per_trade_percent", "0"),
        ("max_risk_per_trade_percent", "-1"),
        ("max_risk_per_trade_percent", "10"),
        ("max_leverage", "0.5"),
        ("max_leverage", "50"),
        ("max_open_positions", "0"),
        ("max_daily_loss_percent", "0"),
    ],
)
def test_risk_limits_bounded(field: str, value: str) -> None:
    with pytest.raises(ConfigError, match=field):
        load_settings(**{field: value})


def test_production_requires_database() -> None:
    with pytest.raises(ConfigError, match="DATABASE_URL"):
        load_settings(app_env="production")


def test_kill_switch_blocks_orders() -> None:
    s = load_settings(trading_mode="confirm", kill_switch=True)
    assert s.orders_allowed is False


def test_errors_never_echo_secret_values() -> None:
    secret = "super-secret-value-123"
    with pytest.raises(ConfigError) as exc_info:
        load_settings(
            execution_environment="live",
            kraken_spot_api_key=secret,
            kraken_spot_api_secret=secret,
        )
    assert secret not in str(exc_info.value)


def test_safe_summary_contains_no_secrets() -> None:
    s = load_settings(kraken_spot_api_key="AKEY", kraken_spot_api_secret="ASECRET")
    summary = repr(s.safe_summary())
    assert "AKEY" not in summary
    assert "ASECRET" not in summary
    assert "AKEY" not in repr(s)


@given(st.sampled_from(["observe", "confirm"]), st.sampled_from(["paper", "demo", "live"]))
def test_no_config_reaches_auto_without_phrase(mode: str, env: str) -> None:
    try:
        s = load_settings(
            trading_mode=mode,
            execution_environment=env,
            enabled_markets="futures",
            app_env="production",
            database_url="postgresql://u:p@h/db",
            kraken_futures_api_key="k",
            kraken_futures_api_secret="s",
        )
    except ConfigError:
        return
    assert s.trading_mode is not TradingMode.AUTO
