"""SQLAlchemy ORM models.

Conventions (see docs/DATABASE.md):

* Tables live in the schema configured by ``DB_SCHEMA`` (default ``trading``); models are
  schema-less and the schema is selected via ``search_path``.
* Prices, quantities and money use ``NUMERIC(38, 18)``, never floats.
* Timestamps are ``TIMESTAMPTZ`` and stored in UTC.
* Status/enum columns are ``TEXT`` with ``CHECK`` constraints so new values need a migration.
* ``audit_logs``, ``signal_updates``, ``execution_state_transitions`` and
  ``source_message_versions`` are append-only (enforced by DB triggers in the migration).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

Money = Numeric(38, 18)

SOURCE_TYPES = ("discord_bot", "manual_input")
MARKET_TYPES = ("spot", "futures")
DIRECTIONS = ("long", "short")
TRADING_MODES = ("observe", "confirm", "auto")
ENVIRONMENTS = ("paper", "demo", "live")
PROCESSING_STATUSES = ("received", "processing", "processed", "ignored", "failed")
PARSE_STATUSES = ("parsed", "partial", "ambiguous", "not_a_signal", "failed")
VALIDATION_STATUSES = ("pending", "valid", "rejected", "needs_approval")
UPDATE_TYPES = (
    "ENTRY_CHANGED",
    "STOP_LOSS_CHANGED",
    "TAKE_PROFIT_CHANGED",
    "PARTIAL_TAKE_PROFIT",
    "CLOSE_POSITION",
    "CANCEL_SIGNAL",
    "LEVERAGE_CHANGED",
    "UNKNOWN_UPDATE",
)
APPROVAL_STATUSES = ("pending", "approved", "rejected", "not_required", "expired")
EXECUTION_STATUSES = (
    "RECEIVED",
    "PARSED",
    "VALIDATED",
    "WAITING_FOR_APPROVAL",
    "SUBMITTING",
    "ENTRY_OPEN",
    "PARTIALLY_FILLED",
    "FILLED",
    "PROTECTION_PENDING",
    "PROTECTED",
    "OPEN",
    "PARTIALLY_CLOSED",
    "CLOSED",
    "REJECTED",
    "EXPIRED",
    "CANCELLED",
    "EXECUTION_UNKNOWN",
    "PROTECTION_FAILED",
    "RECONCILIATION_REQUIRED",
)
ORDER_ROLES = ("entry", "stop_loss", "take_profit", "close")
POSITION_STATUSES = ("open", "partially_closed", "closed")
SEVERITIES = ("info", "warning", "error", "critical")
ACTOR_TYPES = ("system", "user", "parser", "ai")
USER_ROLES = ("admin", "viewer")


def _in(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{v}'" for v in values)
    return f"{column} IN ({quoted})"


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map: dict[Any, Any] = {  # noqa: RUF012 - SQLAlchemy convention
        datetime: DateTime(timezone=True),
        Decimal: Money,
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
    }


# --------------------------------------------------------------------------------------------
# Signal sources
# --------------------------------------------------------------------------------------------


class Provider(Base):
    __tablename__ = "providers"
    __table_args__ = (
        UniqueConstraint("source_type", "external_author_id"),
        CheckConstraint(_in("source_type", SOURCE_TYPES), name="source_type"),
    )

    id: Mapped[uuid.UUID] = _pk()
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    external_author_id: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str | None] = mapped_column(Text)
    is_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class SourceMessage(Base):
    """Raw inbound message (Discord or manual dashboard input), stored unchanged."""

    __tablename__ = "source_messages"
    __table_args__ = (
        UniqueConstraint("source_type", "external_message_id"),
        CheckConstraint(_in("source_type", SOURCE_TYPES), name="source_type"),
        CheckConstraint(_in("processing_status", PROCESSING_STATUSES), name="processing_status"),
        Index(None, "channel_id", "message_timestamp"),
        Index(None, "processing_status"),
    )

    id: Mapped[uuid.UUID] = _pk()
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    external_message_id: Mapped[str] = mapped_column(Text, nullable=False)
    provider_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("providers.id"))
    guild_id: Mapped[str | None] = mapped_column(Text)
    channel_id: Mapped[str | None] = mapped_column(Text)
    channel_name: Mapped[str | None] = mapped_column(Text)
    author_id: Mapped[str | None] = mapped_column(Text)
    author_name: Mapped[str | None] = mapped_column(Text)
    message_timestamp: Mapped[datetime] = mapped_column(nullable=False)
    content: Mapped[str | None] = mapped_column(Text)
    embeds_json: Mapped[list[Any]] = mapped_column(nullable=False, server_default=text("'[]'"))
    attachments_json: Mapped[list[Any]] = mapped_column(nullable=False, server_default=text("'[]'"))
    referenced_external_message_id: Mapped[str | None] = mapped_column(Text)
    edited_at: Mapped[datetime | None]
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    raw_payload_json: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = _created_at()
    processed_at: Mapped[datetime | None]
    processing_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'received'")
    )


class SourceMessageVersion(Base):
    """Every edit of a source message as an immutable version."""

    __tablename__ = "source_message_versions"
    __table_args__ = (UniqueConstraint("source_message_id", "version"),)

    id: Mapped[uuid.UUID] = _pk()
    source_message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_messages.id"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str | None] = mapped_column(Text)
    embeds_json: Mapped[list[Any]] = mapped_column(nullable=False, server_default=text("'[]'"))
    raw_payload_json: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    edited_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created_at()


class Attachment(Base):
    __tablename__ = "attachments"
    __table_args__ = (
        CheckConstraint("size_bytes >= 0", name="size_non_negative"),
        Index(None, "sha256"),
    )

    id: Mapped[uuid.UUID] = _pk()
    source_message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_messages.id"), nullable=False
    )
    external_attachment_id: Mapped[str | None] = mapped_column(Text)
    original_filename: Mapped[str | None] = mapped_column(Text)
    mime_type: Mapped[str | None] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64))
    storage_path: Mapped[str | None] = mapped_column(Text)
    retention_until: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created_at()


class ParseResult(Base):
    """One parser run over a source message (rules, AI or vision)."""

    __tablename__ = "parse_results"
    __table_args__ = (CheckConstraint(_in("parse_status", PARSE_STATUSES), name="parse_status"),)

    id: Mapped[uuid.UUID] = _pk()
    source_message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_messages.id"), nullable=False, index=True
    )
    source_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    parser_type: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str | None] = mapped_column(Text)
    parse_status: Mapped[str] = mapped_column(Text, nullable=False)
    fields_json: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    field_confidence_json: Mapped[dict[str, Any]] = mapped_column(
        nullable=False, server_default=text("'{}'")
    )
    warnings_json: Mapped[list[Any]] = mapped_column(nullable=False, server_default=text("'[]'"))
    errors_json: Mapped[list[Any]] = mapped_column(nullable=False, server_default=text("'[]'"))
    created_at: Mapped[datetime] = _created_at()


# --------------------------------------------------------------------------------------------
# Signals
# --------------------------------------------------------------------------------------------


class TradingSignal(Base):
    __tablename__ = "trading_signals"
    __table_args__ = (
        CheckConstraint(_in("market_type", MARKET_TYPES), name="market_type"),
        CheckConstraint(_in("direction", DIRECTIONS), name="direction"),
        CheckConstraint(_in("parse_status", PARSE_STATUSES), name="parse_status"),
        CheckConstraint(_in("validation_status", VALIDATION_STATUSES), name="validation_status"),
        CheckConstraint(
            "entry_min IS NULL OR entry_max IS NULL OR entry_min <= entry_max", name="entry_range"
        ),
        CheckConstraint("leverage IS NULL OR leverage >= 1", name="leverage_min"),
        CheckConstraint(
            "parser_confidence IS NULL OR (parser_confidence >= 0 AND parser_confidence <= 1)",
            name="confidence_range",
        ),
        Index(None, "provider_id", "symbol", "created_at"),
    )

    id: Mapped[uuid.UUID] = _pk()
    source_message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_messages.id"), nullable=False, unique=True
    )
    parse_result_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("parse_results.id"))
    provider_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("providers.id"))
    signal_code: Mapped[str | None] = mapped_column(Text)
    source_kind: Mapped[str | None] = mapped_column(Text)
    market_type: Mapped[str | None] = mapped_column(Text)
    exchange: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'kraken'"))
    symbol: Mapped[str | None] = mapped_column(Text)
    direction: Mapped[str | None] = mapped_column(Text)
    order_type: Mapped[str | None] = mapped_column(Text)
    entry_min: Mapped[Decimal | None]
    entry_max: Mapped[Decimal | None]
    stop_loss: Mapped[Decimal | None]
    take_profit_json: Mapped[list[Any]] = mapped_column(nullable=False, server_default=text("'[]'"))
    leverage: Mapped[Decimal | None]
    timeframe: Mapped[str | None] = mapped_column(Text)
    parser_type: Mapped[str] = mapped_column(Text, nullable=False)
    parser_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    parse_status: Mapped[str] = mapped_column(Text, nullable=False)
    validation_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    expires_at: Mapped[datetime | None]
    raw_signal_json: Mapped[dict[str, Any]] = mapped_column(nullable=False)


class SignalUpdate(Base):
    """Immutable history of changes to a signal. Current state is derived from it."""

    __tablename__ = "signal_updates"
    __table_args__ = (
        CheckConstraint(_in("update_type", UPDATE_TYPES), name="update_type"),
        CheckConstraint(_in("approval_status", APPROVAL_STATUSES), name="approval_status"),
    )

    id: Mapped[uuid.UUID] = _pk()
    signal_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("trading_signals.id"), index=True
    )
    source_message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_messages.id"), nullable=False
    )
    update_type: Mapped[str] = mapped_column(Text, nullable=False)
    correlation_method: Mapped[str | None] = mapped_column(Text)
    old_values_json: Mapped[dict[str, Any]] = mapped_column(
        nullable=False, server_default=text("'{}'")
    )
    new_values_json: Mapped[dict[str, Any]] = mapped_column(
        nullable=False, server_default=text("'{}'")
    )
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    approval_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    created_at: Mapped[datetime] = _created_at()


# --------------------------------------------------------------------------------------------
# Users, approvals, settings
# --------------------------------------------------------------------------------------------


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint(_in("role", USER_ROLES), name="role"),)

    id: Mapped[uuid.UUID] = _pk()
    username: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    totp_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'viewer'"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = _created_at()


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (CheckConstraint("decision IN ('approved', 'rejected')", name="decision"),)

    id: Mapped[uuid.UUID] = _pk()
    signal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("trading_signals.id"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    decision: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    checks_snapshot_json: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = _created_at()


class AppSetting(Base):
    """Persistent runtime flags (kill switch, mode). Changes are audited."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value_json: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    updated_by: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = _created_at()


# --------------------------------------------------------------------------------------------
# Execution
# --------------------------------------------------------------------------------------------


class TradeExecution(Base):
    __tablename__ = "trade_executions"
    __table_args__ = (
        CheckConstraint(_in("status", EXECUTION_STATUSES), name="status"),
        CheckConstraint(_in("market_type", MARKET_TYPES), name="market_type"),
        CheckConstraint(_in("mode", TRADING_MODES), name="mode"),
        CheckConstraint(_in("environment", ENVIRONMENTS), name="environment"),
        CheckConstraint("requested_quantity > 0", name="requested_quantity_positive"),
        CheckConstraint(
            "filled_quantity >= 0 AND filled_quantity <= requested_quantity",
            name="filled_quantity_range",
        ),
        # Exactly one entry execution per signal and environment: prevents duplicate orders.
        UniqueConstraint("signal_id", "environment"),
        Index(None, "status"),
    )

    id: Mapped[uuid.UUID] = _pk()
    signal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("trading_signals.id"), nullable=False)
    execution_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, unique=True)
    client_order_id: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    exchange: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'kraken'"))
    market_type: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(Text, nullable=False)
    environment: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    symbol: Mapped[str] = mapped_column(Text, nullable=False)
    direction: Mapped[str] = mapped_column(Text, nullable=False)
    requested_quantity: Mapped[Decimal] = mapped_column(nullable=False)
    filled_quantity: Mapped[Decimal] = mapped_column(nullable=False, server_default=text("0"))
    average_entry_price: Mapped[Decimal | None]
    planned_risk_amount: Mapped[Decimal | None]
    fees: Mapped[Decimal] = mapped_column(nullable=False, server_default=text("0"))
    error_code: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _created_at()


class ExecutionStateTransition(Base):
    __tablename__ = "execution_state_transitions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    execution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("trade_executions.execution_id"), nullable=False, index=True
    )
    from_status: Mapped[str | None] = mapped_column(Text)
    to_status: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    actor_type: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class ExchangeOrder(Base):
    """Every individual exchange order (entry, SL, TP, close) linked to an execution."""

    __tablename__ = "exchange_orders"
    __table_args__ = (
        CheckConstraint(_in("role", ORDER_ROLES), name="role"),
        CheckConstraint(_in("environment", ENVIRONMENTS), name="environment"),
        UniqueConstraint("exchange", "environment", "exchange_order_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    execution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("trade_executions.execution_id"), nullable=False, index=True
    )
    exchange: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'kraken'"))
    environment: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    client_order_id: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    exchange_order_id: Mapped[str | None] = mapped_column(Text)
    order_type: Mapped[str] = mapped_column(Text, nullable=False)
    side: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(nullable=False)
    limit_price: Mapped[Decimal | None]
    trigger_price: Mapped[Decimal | None]
    reduce_only: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(Text, nullable=False)
    filled_quantity: Mapped[Decimal] = mapped_column(nullable=False, server_default=text("0"))
    raw_response_json: Mapped[dict[str, Any] | None]
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _created_at()


class Fill(Base):
    __tablename__ = "fills"
    __table_args__ = (
        UniqueConstraint("exchange", "environment", "exchange_trade_id"),
        CheckConstraint(_in("environment", ENVIRONMENTS), name="environment"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
    )

    id: Mapped[uuid.UUID] = _pk()
    exchange_order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("exchange_orders.id"), nullable=False, index=True
    )
    exchange: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'kraken'"))
    environment: Mapped[str] = mapped_column(Text, nullable=False)
    exchange_trade_id: Mapped[str] = mapped_column(Text, nullable=False)
    price: Mapped[Decimal] = mapped_column(nullable=False)
    quantity: Mapped[Decimal] = mapped_column(nullable=False)
    fee: Mapped[Decimal] = mapped_column(nullable=False, server_default=text("0"))
    fee_currency: Mapped[str | None] = mapped_column(Text)
    filled_at: Mapped[datetime] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = _created_at()


class Position(Base):
    __tablename__ = "positions"
    __table_args__ = (
        CheckConstraint(_in("status", POSITION_STATUSES), name="status"),
        CheckConstraint(_in("market_type", MARKET_TYPES), name="market_type"),
        CheckConstraint(_in("direction", DIRECTIONS), name="direction"),
        Index(None, "status"),
    )

    id: Mapped[uuid.UUID] = _pk()
    execution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("trade_executions.execution_id"), nullable=False, unique=True
    )
    exchange: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'kraken'"))
    market_type: Mapped[str] = mapped_column(Text, nullable=False)
    symbol: Mapped[str] = mapped_column(Text, nullable=False)
    direction: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(nullable=False)
    average_entry_price: Mapped[Decimal] = mapped_column(nullable=False)
    current_stop_loss: Mapped[Decimal | None]
    current_take_profit_json: Mapped[list[Any]] = mapped_column(
        nullable=False, server_default=text("'[]'")
    )
    unrealized_pnl: Mapped[Decimal | None]
    realized_pnl: Mapped[Decimal] = mapped_column(nullable=False, server_default=text("0"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'open'"))
    opened_at: Mapped[datetime] = mapped_column(nullable=False)
    closed_at: Mapped[datetime | None]


# --------------------------------------------------------------------------------------------
# Risk & audit
# --------------------------------------------------------------------------------------------


class RiskEvent(Base):
    __tablename__ = "risk_events"
    __table_args__ = (
        CheckConstraint(_in("severity", SEVERITIES), name="severity"),
        Index(None, "severity", "created_at"),
    )

    id: Mapped[uuid.UUID] = _pk()
    signal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("trading_signals.id"))
    execution_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("trade_executions.execution_id")
    )
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(
        nullable=False, server_default=text("'{}'")
    )
    acknowledged_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created_at()


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        CheckConstraint(_in("actor_type", ACTOR_TYPES), name="actor_type"),
        Index(None, "entity_type", "entity_id"),
        Index(None, "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    actor_type: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[str | None] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[str | None] = mapped_column(Text)
    before_json: Mapped[dict[str, Any] | None]
    after_json: Mapped[dict[str, Any] | None]
    created_at: Mapped[datetime] = _created_at()


APPEND_ONLY_TABLES = (
    "audit_logs",
    "signal_updates",
    "execution_state_transitions",
    "source_message_versions",
    "approvals",
    "fills",
)
