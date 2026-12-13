"""Worker process: ``python -m signalbot.worker``.

Phase 1 skeleton: validates configuration, checks the database and idles until stopped.
Signal intake (Phase 2), parsing (3), risk (4) and execution (5+) are added here later.
This process never sends orders on startup; it will always reconcile first.
"""

from __future__ import annotations

import asyncio
import signal

from signalbot import __version__
from signalbot.core.config import ConfigError, get_settings
from signalbot.core.db import create_engine, ping
from signalbot.core.logging import configure_logging, get_logger

log = get_logger(__name__)


async def run(stop: asyncio.Event) -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format.value)
    log.info("worker.startup", version=__version__, **settings.safe_summary())
    if settings.orders_allowed:
        log.warning("worker.orders_not_implemented", detail="order execution arrives in Phase 5")

    engine = create_engine(settings)
    try:
        await ping(engine)
        log.info("worker.database_ok")
        await stop.wait()
    finally:
        await engine.dispose()
        log.info("worker.shutdown")


def main() -> None:
    try:
        get_settings()
    except ConfigError as exc:
        configure_logging()
        log.critical("worker.config_invalid", error=str(exc))
        raise SystemExit(2) from None

    async def _main() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        await run(stop)

    asyncio.run(_main())


if __name__ == "__main__":
    main()
