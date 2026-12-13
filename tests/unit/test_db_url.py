from __future__ import annotations

import pytest

from signalbot.core.config import ConfigError
from signalbot.core.db import to_async_url


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://u:p@h:5432/db",
        "postgres://u:p@h:5432/db",
        "postgresql+psycopg2://u:p@h:5432/db",
        "postgresql+asyncpg://u:p@h:5432/db",
    ],
)
def test_normalises_to_asyncpg(url: str) -> None:
    assert to_async_url(url) == "postgresql+asyncpg://u:p@h:5432/db"


def test_rejects_non_postgres() -> None:
    with pytest.raises(ConfigError):
        to_async_url("sqlite:///x.db")
