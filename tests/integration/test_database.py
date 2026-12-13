from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from signalbot.core.db import ping

pytestmark = pytest.mark.integration


async def _insert_message(conn, external_id: str) -> uuid.UUID:  # type: ignore[no-untyped-def]
    result = await conn.execute(
        text(
            "INSERT INTO source_messages (source_type, external_message_id, message_timestamp, "
            "content, raw_payload_json) VALUES ('discord_bot', :mid, now(), 'BTC long', '{}') "
            "RETURNING id"
        ),
        {"mid": external_id},
    )
    return result.scalar_one()


async def _insert_signal(conn, message_id: uuid.UUID) -> uuid.UUID:  # type: ignore[no-untyped-def]
    result = await conn.execute(
        text(
            "INSERT INTO trading_signals (source_message_id, parser_type, parse_status, "
            "raw_signal_json, market_type, direction, symbol, entry_min, entry_max, stop_loss) "
            "VALUES (:m, 'rules', 'parsed', '{}', 'spot', 'long', 'BTC/USD', "
            "95000.123456789012345678, 95500, 93500) RETURNING id"
        ),
        {"m": message_id},
    )
    return result.scalar_one()


async def test_ping(engine: AsyncEngine) -> None:
    assert await ping(engine)


async def test_all_tables_exist_with_rls(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT relname, relrowsecurity FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = current_schema() AND relkind = 'r'"
                )
            )
        ).all()
    tables = {name: rls for name, rls in rows}
    expected = {
        "providers",
        "source_messages",
        "source_message_versions",
        "attachments",
        "parse_results",
        "trading_signals",
        "signal_updates",
        "users",
        "approvals",
        "settings",
        "trade_executions",
        "execution_state_transitions",
        "exchange_orders",
        "fills",
        "positions",
        "risk_events",
        "audit_logs",
    }
    assert expected <= tables.keys()
    assert all(tables[t] for t in expected), "RLS must be enabled on every app table"


async def test_duplicate_source_message_rejected(engine: AsyncEngine) -> None:
    mid = f"dup-{uuid.uuid4()}"
    async with engine.begin() as conn:
        await _insert_message(conn, mid)
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            await _insert_message(conn, mid)


async def test_one_execution_per_signal_and_environment(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        signal_id = await _insert_signal(conn, await _insert_message(conn, str(uuid.uuid4())))

    async def insert_execution() -> None:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO trade_executions (signal_id, execution_id, client_order_id, "
                    "market_type, mode, environment, status, symbol, direction, "
                    "requested_quantity) VALUES (:s, gen_random_uuid(), :c, 'spot', 'confirm', "
                    "'paper', 'SUBMITTING', 'BTC/USD', 'long', 0.01)"
                ),
                {"s": signal_id, "c": uuid.uuid4().hex},
            )

    await insert_execution()
    with pytest.raises(IntegrityError):
        await insert_execution()


async def test_numeric_precision_preserved(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        signal_id = await _insert_signal(conn, await _insert_message(conn, str(uuid.uuid4())))
        value = (
            await conn.execute(
                text("SELECT entry_min FROM trading_signals WHERE id = :i"), {"i": signal_id}
            )
        ).scalar_one()
    assert value == Decimal("95000.123456789012345678")


async def test_check_constraints(engine: AsyncEngine) -> None:
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO source_messages (source_type, external_message_id, "
                    "message_timestamp, raw_payload_json) VALUES ('selfbot', 'x', now(), '{}')"
                )
            )
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            msg = await _insert_message(conn, str(uuid.uuid4()))
            await conn.execute(
                text(
                    "INSERT INTO trading_signals (source_message_id, parser_type, parse_status, "
                    "raw_signal_json, entry_min, entry_max) "
                    "VALUES (:m, 'rules', 'parsed', '{}', 100, 50)"
                ),
                {"m": msg},
            )


@pytest.mark.parametrize(
    "statement", ["UPDATE audit_logs SET action = 'x'", "DELETE FROM audit_logs"]
)
async def test_audit_log_is_append_only(engine: AsyncEngine, statement: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO audit_logs (actor_type, action, entity_type) "
                "VALUES ('system', 'test', 'test')"
            )
        )
    with pytest.raises(DBAPIError, match="append-only"):
        async with engine.begin() as conn:
            await conn.execute(text(statement))


async def test_truncate_blocked_on_append_only(engine: AsyncEngine) -> None:
    with pytest.raises(DBAPIError, match="append-only"):
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE signal_updates"))
