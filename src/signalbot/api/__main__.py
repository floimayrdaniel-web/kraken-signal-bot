"""Run the API: ``python -m signalbot.api``."""

import uvicorn

from signalbot.api.app import create_app
from signalbot.core.config import get_settings


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        create_app(settings),
        host=settings.app_host,
        port=settings.app_port,
        log_config=None,
        proxy_headers=True,
    )


if __name__ == "__main__":
    main()
