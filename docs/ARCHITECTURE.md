# Architektur

Modularer Monolith (Python 3.12), zwei Prozesse aus demselben Code:

| Prozess | Start | Aufgabe |
|---|---|---|
| `api` | `python -m signalbot.api` | FastAPI: Health Checks, später Dashboard-API |
| `worker` | `python -m signalbot.worker` | später: Signal-Eingang, Parser, Risk, Execution, Reconciliation |

Ein Neustart des Dashboards unterbricht so nie die Order-Logik.

## Pakete (Stand Phase 1)

```
src/signalbot/
├── core/
│   ├── config.py    Pydantic-Settings, Fail-closed-Validierung, safe_summary()
│   ├── logging.py   structlog JSON, UTC, Secret-Maskierung
│   └── db.py        async Engine (asyncpg), search_path=DB_SCHEMA, session_scope, ping
├── db/models.py     SQLAlchemy-Modelle aller Tabellen
├── api/             FastAPI-App (/health, /health/ready)
└── worker/          Worker-Grundgerüst (Config + DB-Check, idle)
migrations/          Alembic (async, schema-aware)
```

Geplante Pakete ab Phase 2: `intake` (SignalSource: `discord_bot`, `manual_input`), `parsing`, `correlation`, `validation`, `risk`, `execution`, `exchanges` (`Paper`, `KrakenSpot`, `KrakenFutures`), `notify`, `analytics`. Details und Datenfluss: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), Abschnitte 3 und 4.
