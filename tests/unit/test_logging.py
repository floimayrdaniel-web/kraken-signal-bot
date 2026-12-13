from __future__ import annotations

import json
import logging

import pytest
from pydantic import SecretStr

from signalbot.core.logging import REDACTED, configure_logging, get_logger, mask_secrets


def _mask(**kwargs: object) -> dict[str, object]:
    return dict(mask_secrets(None, "info", {"event": "e", **kwargs}))


def test_sensitive_keys_redacted() -> None:
    out = _mask(api_key="abc", kraken_api_secret="def", password="x", authorization="Bearer y")
    assert out["api_key"] == REDACTED
    assert out["kraken_api_secret"] == REDACTED
    assert out["password"] == REDACTED
    assert out["authorization"] == REDACTED


def test_nested_structures_redacted() -> None:
    out = _mask(payload={"headers": {"API-Key": "abc"}, "items": [{"token": "t"}]})
    assert out["payload"] == {"headers": {"API-Key": REDACTED}, "items": [{"token": REDACTED}]}


def test_secretstr_redacted() -> None:
    assert _mask(value=SecretStr("hidden"))["value"] == REDACTED


def test_connection_url_password_redacted() -> None:
    out = _mask(detail="connect postgresql://user:hunter2@db.example.com:5432/x failed")
    assert "hunter2" not in str(out["detail"])
    assert "user:" in str(out["detail"])


def test_token_shapes_in_free_text_redacted() -> None:
    # Built at runtime so secret scanners do not flag this obviously fake fixture.
    discord_like = ".".join(["A" * 24, "B" * 6, "c" * 38])
    out = _mask(
        detail=f"bot token {discord_like}",
        other="Authorization: Bearer abcdefghijklmnopqrstuvwxyz",
        key="sk-ant-abcdefghijklmnopqrstuvwx",
    )
    assert discord_like not in str(out["detail"])
    assert "abcdefghijklmnopqrstuvwxyz" not in str(out["other"])
    assert "sk-ant" not in str(out["key"])


def test_harmless_values_untouched() -> None:
    out = _mask(symbol="BTC/USD", price="95000.5", channel_id="123456789012345678")
    assert out["symbol"] == "BTC/USD"
    assert out["price"] == "95000.5"
    assert out["channel_id"] == "123456789012345678"


def test_end_to_end_json_log_is_masked(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", "json")
    get_logger("t").info("order.sent", api_secret="SHOULD-NOT-APPEAR", symbol="XBTUSD")
    line = capsys.readouterr().out.strip().splitlines()[-1]
    record = json.loads(line)
    assert record["api_secret"] == REDACTED
    assert record["symbol"] == "XBTUSD"
    assert record["timestamp"].endswith("Z")
    assert "SHOULD-NOT-APPEAR" not in line
    logging.getLogger().handlers.clear()
