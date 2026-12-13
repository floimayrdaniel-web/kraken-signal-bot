# Datenbank

PostgreSQL 16 (vorhandenes Supabase-Projekt oder lokal). Alle Tabellen im Schema `DB_SCHEMA` (Default `trading`), Migrationen mit Alembic (`migrations/versions`).

## Konventionen

- Preise, Mengen, Beträge: `NUMERIC(38,18)` – niemals Float.
- Zeit: `TIMESTAMPTZ`, intern UTC.
- Status-/Enum-Spalten: `TEXT` + `CHECK`-Constraint (neue Werte nur per Migration).
- Primärschlüssel: UUID (`gen_random_uuid()`), Audit/Transitions: `BIGINT`-Sequenz.
- **Append-only** per Trigger (UPDATE/DELETE/TRUNCATE ⇒ Fehler): `audit_logs`, `signal_updates`, `execution_state_transitions`, `source_message_versions`, `approvals`, `fills`.
- **RLS** auf allen Tabellen aktiv, ohne Policies ⇒ Supabase-Rollen `anon`/`authenticated` sehen nichts. Zugriff nur serverseitig.

## Tabellen

| Tabelle | Zweck | Schutz gegen Duplikate |
|---|---|---|
| `providers` | Signalgeber + Allowlist | unique (`source_type`, `external_author_id`) |
| `source_messages` | Rohnachricht (Discord oder manuell), unverändert | unique (`source_type`, `external_message_id`) |
| `source_message_versions` | jede Edit-Version | unique (`source_message_id`, `version`) |
| `attachments` | Bild-Metadaten, SHA-256, Retention | – |
| `parse_results` | jeder Parser-Lauf inkl. Modell/Prompt-Version, Feld-Konfidenzen | – |
| `trading_signals` | normalisiertes Signal | unique `source_message_id` |
| `signal_updates` | unveränderliche Update-Historie | – |
| `users`, `approvals` | Dashboard-Benutzer, Freigaben mit Prüf-Snapshot | – |
| `settings` | persistente Laufzeit-Flags (Kill-Switch) | PK `key` |
| `trade_executions` | eine Ausführung je Signal und Umgebung | unique `execution_id`, `client_order_id`, (`signal_id`, `environment`) |
| `execution_state_transitions` | lückenlose Zustandshistorie | – |
| `exchange_orders` | einzelne Börsenorders (Entry/SL/TP/Close) | unique `client_order_id`, (`exchange`, `environment`, `exchange_order_id`) |
| `fills` | reale Fills inkl. Gebühren | unique (`exchange`, `environment`, `exchange_trade_id`) |
| `positions` | offene/geschlossene Positionen | unique `execution_id` |
| `risk_events`, `audit_logs` | Risiko-Ereignisse, Audit-Trail | – |

Gegenüber der Spezifikation heißt `discord_messages` jetzt `source_messages` (Feld `source_type`), weil der Signaleingang auch manuell erfolgen kann (Entscheidung E2).

## Migrationen

```bash
uv run alembic upgrade head        # anwenden
uv run alembic revision --autogenerate -m "..."   # neue Migration aus Modelländerung
uv run alembic check               # Drift zwischen Modellen und DB (läuft in CI)
```

## Retention (geplant, Phase 2)

Bilder 180 Tage, Rohpayloads 365 Tage, Audit/Fills/Executions unbegrenzt.
