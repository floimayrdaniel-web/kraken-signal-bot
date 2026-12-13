# signalbot – Trading Signal Intelligence & Kraken Execution

Empfängt Trading-Signale (Discord-Bot oder manuelle Eingabe), interpretiert und validiert sie, prüft Risiken und führt – erst nach expliziter Freigabe – Orders über Kraken Spot/Futures aus.

> **Status: Phase 1 (Grundgerüst).** Es gibt noch keinen Signal-Eingang, keinen Parser und **keine Orderausführung**.
> Standardmodus ist `observe`, Standardumgebung `paper`. Siehe [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md).

## Schnellstart (lokal)

Voraussetzungen: Python 3.12, [uv](https://docs.astral.sh/uv/), PostgreSQL 16 (lokal, Docker oder Supabase).

```bash
uv sync                          # Abhängigkeiten installieren
cp .env.example .env             # DATABASE_URL eintragen (Supabase oder lokal)
uv run alembic upgrade head      # Schema "trading" anlegen
uv run python -m signalbot.api   # http://127.0.0.1:8000/health, /health/ready
uv run python -m signalbot.worker
```

Mit Docker Compose:

```bash
docker compose up --build                     # nutzt DATABASE_URL aus .env (z. B. Supabase)
docker compose --profile localdb up --build   # inkl. lokalem Postgres
```

## Qualität

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
TEST_DATABASE_URL=postgresql://postgres@localhost:5432/signalbot_test uv run pytest
```

Integrationstests migrieren in ein temporäres Schema und löschen es danach. Ohne `TEST_DATABASE_URL` werden sie übersprungen.

## Sicherheitsprinzipien (bereits erzwungen)

- `TRADING_MODE` ist standardmäßig `observe`. `auto` startet nur mit `AUTO_MODE_CONFIRMATION=I_UNDERSTAND_LIVE_RISK`.
- `EXECUTION_ENVIRONMENT=live` ist nur mit `APP_ENV=production` und vollständigen Keys erlaubt; `demo` nur für Futures.
- Ungültige oder widersprüchliche Konfiguration ⇒ Startabbruch, ohne Secrets in der Fehlermeldung.
- Logs sind JSON (UTC) und maskieren Keys, Tokens, Passwörter und Verbindungs-URLs.
- Audit- und Historientabellen sind in der Datenbank per Trigger append-only.
- Alle Tabellen haben RLS aktiv und liegen im eigenen Schema `trading` (keine Supabase-Client-Zugriffe).

## Dokumentation

| Datei | Inhalt |
|---|---|
| [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) | Architektur, Phasen, offene Entscheidungen |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Komponenten und Datenfluss |
| [docs/DATABASE.md](docs/DATABASE.md) | Tabellen, Konventionen, Migrationen |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Supabase-Anbindung, Betrieb, Health Checks |
