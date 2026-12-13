# Betrieb

## Supabase anbinden

1. Supabase-Dashboard ▸ **Connect** ▸ Connection string (URI) kopieren.
   - Für den dauerhaft laufenden Worker: **Session pooler** (Port 5432) oder Direct connection.
   - Der Transaction pooler (Port 6543) funktioniert ebenfalls (Prepared Statements sind deaktiviert).
2. In `.env` als `DATABASE_URL` eintragen (`postgresql://…` wird automatisch auf asyncpg umgestellt).
3. `uv run alembic upgrade head` legt das Schema `trading` an. Andere Schemas (z. B. `public`) werden nicht verändert.
4. Das Schema **nicht** in Supabase unter „Exposed schemas“ (API) freigeben.

Empfehlung: In Supabase eine eigene DB-Rolle für die App anlegen, statt des `postgres`-Superusers (folgt in Phase 8 mit dem Härtungs-Check).

## Health Checks

| Endpoint | Bedeutung |
|---|---|
| `GET /health` | Prozess lebt (keine externen Abhängigkeiten) |
| `GET /health/ready` | DB erreichbar; 503 sonst. Liefert die nicht geheime Konfiguration (Modus, Umgebung, Kill-Switch) |

## Deployment (ab Phase 2, VPS)

- Docker Compose (`api`, `worker`, einmaliges `migrate`), Container read-only, ohne Root, Log-Rotation.
- API nur an `127.0.0.1` gebunden; Zugriff über Tailscale/WireGuard oder TLS-Proxy.
- Prozessstart löst niemals Orders aus.
