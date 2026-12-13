# Implementierungsplan – Trading Signal Intelligence & Kraken Execution Platform

Stand: 13.12.2026 · Phase 0 (Audit & Architektur) · Status: **Entwurf, wartet auf Freigabe**

> **Antworten von Daniel (13.12.2026):** E1 = Spot **und** Futures · E7 = Supabase vorhanden, noch kein VPS · E12 = neues Repo darf angelegt werden. E2: Discord-Zugriff voraussichtlich **nicht** offiziell erlaubt → Eingangsweg offen, siehe E2.

> In Phase 0 wurde **kein Code geschrieben, keine Börsenorder gesendet und kein produktives System verändert.**
> Annahmen sind mit **[A]** markiert, offene Entscheidungen mit **[E]**.

---

## 1. Ergebnis des Repository-Audits

| Prüfpunkt | Ergebnis |
|---|---|
| Mit dem Projekt verknüpftes Repository | **Keines.** Das Projekt „Trading Bot“ hat kein Repo als Quelle. |
| Repos im GitHub-Account (`floimayrdaniel-web`) | `afai`, `SAP_Document_Automation`, `Projekt-0000`, `Personglize-Live`, `Webseite-Audio`, `personglize-Live-GO`, `personglize_new`, `personglize`, `nextjs-boilerplate`. Keines davon deutet dem Namen nach auf Trading, Discord oder Kraken hin; sie wurden **nicht** geöffnet, da sie nicht zum Projekt gehören. |
| Verbundene lokale Ordner auf dem Mac | Keine. |
| Vorhandener VPS / Docker / PostgreSQL / Supabase / Redis / Dashboard | Laut Daniel: **Supabase vorhanden**, **kein VPS**, kein Redis/Dashboard. |

**Konsequenz:** Wir planen **Greenfield** als neues, privates Repository (Vorschlag: `kraken-signal-bot`, privat).
Falls doch vorhandene Infrastruktur (VPS, Supabase-Projekt, Next.js-Boilerplate) wiederverwendet werden soll, wird der Plan an den markierten Stellen angepasst.

---

## 2. Verifizierte externe Rahmenbedingungen (offizielle Doku, Stand Dez. 2026)

Diese Punkte wurden gegen die offizielle Dokumentation geprüft, nicht aus dem Gedächtnis übernommen. Sie werden in Phase 6 zusätzlich durch Integrationstests bestätigt.

### 2.1 Discord – `MESSAGE_CONTENT`-Intent

- Ohne den privilegierten Intent liefert `MESSAGE_CREATE` ein **leeres `content`**; ebenso fehlen `embeds`, `attachments`, `components` und `poll`. Für unseren Anwendungsfall (Signale aus Text/Embeds/Bildern lesen) ist der Intent daher **zwingend erforderlich**.
- **Neue Regel seit 10.06.2026:** Die Schwelle ist nutzerbasiert, nicht mehr serverbasiert. Apps mit **unter 10.000 eindeutigen Nutzern** können den Intent im Developer Portal (Bot-Seite) selbst aktivieren; ab 10.000 Nutzern ist ein Review-Antrag nötig. Ein privater Bot in einem einzelnen Server liegt klar darunter.
- Unabhängig vom Intent gilt: Der Bot muss vom **Server-Admin eingeladen** werden und Lese-Rechte (`View Channel`, `Read Message History`) auf den Signalkanälen haben. Self-Bots/User-Tokens verstoßen gegen die Discord-ToS und sind ausgeschlossen.
- Quellen: [Privileged Intent Review](https://docs.discord.com/developers/gateway/getting-started-with-privileged-intent-review), [What are Privileged Intents](https://support-dev.discord.com/hc/en-us/articles/6207308062871-What-are-Privileged-Intents)

### 2.2 Kraken Spot (REST `AddOrder` / WebSocket v2 `add_order`)

| Funktion | Stand laut Doku | Konsequenz für uns |
|---|---|---|
| Ordertypen | `market`, `limit`, `iceberg`, `stop-loss`, `stop-loss-limit`, `take-profit`, `take-profit-limit`, `trailing-stop`, `trailing-stop-limit`, `settle-position` | SL/TP börsenseitig möglich |
| Trigger-Referenz | `last` (Default) oder `index` | Konfigurierbar, Default `last` |
| Conditional Close | **OTO** („one-triggers-other“): jeder Fill der Primärorder erzeugt eine Gegenorder in Fill-Größe. **Nur eine** Close-Order pro Primärorder. | Entry + SL als OTO möglich, TP muss separat platziert werden |
| **OCO** | **Nicht dokumentiert/unterstützt** | SL↔TP-Kopplung muss **die App** überwachen und die Gegenorder stornieren |
| Client-Order-ID | `cl_ord_id`: UUID (mit/ohne Bindestriche) oder Freitext ≤ 18 Zeichen; eindeutig **nur über offene Orders**; alternativ `userref` (int32, nicht eindeutig), beide schließen sich aus | Wir nutzen UUID-`cl_ord_id` = interne Execution-ID; Duplikat-Schutz nach Order-Schluss liegt bei **uns** (DB-Unique) |
| `validate=true` | Order wird nur validiert, nicht gehandelt | Nützlich für Live-„Dry-Run“-Tests |
| `deadline` | RFC3339, now+2 s … now+60 s; Matching-Engine verwirft danach | Schutz gegen verspätete Ausführung nach Timeouts |
| `reduce_only` / `margin` | Nur bei Margin-Positionen relevant (bis 5x je Paar) | v1 Spot **ohne Margin** → Shorts auf Spot nicht möglich |
| Testumgebung | **Kein Self-Service-Sandbox.** Spot UAT nur „auf Anfrage über Account Manager“ | Spot-Tests: Mock-Server + `validate=true` + Kleinstorders erst in Phase 8 |
| API-Key-Rechte | Query Funds, Query Open Orders & Trades, Create & Modify Orders; IP-Allowlist empfohlen; Nonce streng steigend | Keine Withdraw-Rechte, IP-Allowlist auf VPS-IP |

Quellen: [Add Order (REST)](https://docs.kraken.com/api-reference/trading/add-order), [add_order (WS v2)](https://docs.kraken.com/api/docs/websocket-v2/add_order/), [Client Order ID Guide](https://docs.kraken.com/exchange/guides/general/clordid.md), [Quickstart](https://docs.kraken.com/home/guides/quickstart)

### 2.3 Kraken Futures (Derivatives API v3 `sendorder`)

| Funktion | Stand laut Doku | Konsequenz |
|---|---|---|
| Ordertypen | `lmt`, `post`, `ioc`, `fok`, `mkt` (IOC mit 1 % Preisschutz), `stp`, `take_profit`, `trailing_stop` | SL (`stp`) und TP (`take_profit`) börsenseitig |
| Trigger | `triggerSignal`: `mark`, `index`, `last` | Default **`mark`** (robuster gegen Wicks) [A] |
| `reduceOnly` | Unterstützt; erhöhende Orders werden abgelehnt | SL/TP **immer** `reduceOnly=true` |
| `cliOrdId` | Optional, **global eindeutig**, max. 100 Zeichen; Fehler `clientOrderIdAlreadyExist` | Echte Idempotenz möglich |
| OCO / Bracket | **Nicht vorhanden** | Gleiche App-seitige OCO-Logik wie Spot (reduceOnly begrenzt aber den Schaden verwaister Orders) |
| Demo | **Self-Service:** `https://demo-futures.kraken.com/derivatives/api/v3/`, WS `wss://demo-futures.kraken.com/ws/v1`; komplett getrennt von Produktion, gleiche Struktur | Phase 6 Futures vollständig im Demo testbar |
| EU-Verfügbarkeit | Für EWR-Kunden über Payward Europe Digital Solutions (CY), CySEC-reguliert; Angemessenheitstest + Steuer-ID erforderlich, Produkte je nach Kundenklassifizierung | **[E1]** Zugang auf deinem Konto vorab prüfen |

Quellen: [Send Order (Futures)](https://docs.kraken.com/api-reference/order-management/send-order), [Futures Introduction](https://docs.kraken.com/exchange/guides/futures/introduction.md), [Derivatives für EWR-Kunden](https://support.kraken.com/gb/articles/derivatives-offerings-for-eea-clients)

**Kernaussage:** Weder Spot noch Futures bieten OCO. Die Plattform braucht daher in beiden Adaptern einen **Protection Manager**, der SL/TP-Paare überwacht, bei Fill der einen Seite die andere storniert und nach jeder Änderung die offene Menge mit der Börse abgleicht.

---

## 3. Architekturübersicht

**Modularer Monolith** in Python 3.12, ein Deployable, klar getrennte Pakete. Zwei Prozesse aus demselben Code: `api` (FastAPI + Dashboard-Backend) und `worker` (Discord-Receiver, Pipeline, Execution, Reconciliation). So kann ein Dashboard-Neustart nie die Orderlogik unterbrechen.

```
                 ┌──────────────────────── worker ────────────────────────┐
Discord Gateway ─► receiver ─► normalizer ─► parser ─► correlator ─► validation ─► risk ─┐
                 │                │ (rules/AI/vision)                                  │
                 │                └► attachment store                                  ▼
                 │                                          approval (confirm) ◄── decision
                 │                                                   │
                 │                                    execution (state machine)
                 │                                     ├─ PaperAdapter
                 │                                     ├─ KrakenSpotAdapter
                 │                                     └─ KrakenFuturesAdapter
                 │                                                   │
                 │                     protection manager + reconciler (Loop)
                 └───────────────────────────────────────────────────┼────────┘
                                                                     ▼
                                     PostgreSQL (Single Source of Truth, Audit)
                                                                     ▲
                       api (FastAPI) ◄── Dashboard (Next.js, Auth, Rollen)
```

### 3.1 Pakete und Verantwortlichkeiten

| Paket | Verantwortung | Darf **nicht** |
|---|---|---|
| `core/config` | Pydantic-Settings, Startvalidierung, sicherer Abbruch | `auto` als Default haben |
| `core/db` | SQLAlchemy 2 (async), Alembic-Migrationen | – |
| `core/audit` | Append-only Audit-Log, Risk-Events | Einträge ändern/löschen |
| `discord_rx` | Gateway-Verbindung, Rohdaten speichern, Dedup, Edits | Nachrichten senden, parsen |
| `ingest` | Normalisierung, sichere Attachment-Speicherung (Größe, MIME, kein SSRF: nur `cdn.discordapp.com`/`media.discordapp.net`) | Fremd-URLs abrufen |
| `parsing` | Regel-Parser, KI-Parser, Vision-Parser, Schema- und Plausibilitätsprüfung | Werte erfinden |
| `correlation` | Updates mit Signalen verknüpfen (Reply → Code → Heuristik → manuell) | Bei Mehrdeutigkeit automatisch ändern |
| `validation` | Marktdaten-, Alters-, Abweichungs-, SL/TP-Prüfungen | – |
| `risk` | Positionsgröße, Limits, Kill-Switch, Tagesverlust | durch Parser/KI umgangen werden |
| `execution` | Zustandsmaschine, Idempotenz, Protection Manager, Reconciliation | Nach Timeout blind neu senden |
| `exchanges` | `ExchangeAdapter`-Interface, `Paper`, `KrakenSpot`, `KrakenFutures` | Withdrawals/Transfers (Methoden existieren gar nicht) |
| `notify` | Notification-Interface (Dashboard, später Discord-DM/E-Mail/Push) | – |
| `api` | REST für Dashboard, Auth, Rollen, CSRF | Secrets an Browser liefern |
| `analytics` | Provider-Statistiken aus realen Fills | Providerbehauptungen als Fakten werten |

---

## 4. Datenfluss (ein Signal von Discord bis zum Schließen)

1. **Empfang:** `on_message` / `on_message_edit` / `on_raw_message_edit` → Rohpayload in `discord_messages` (Unique auf `discord_message_id`; Edits als neue Zeile in `discord_message_versions`). Nur erlaubte Guild-/Channel-IDs, optional Author-Allowlist.
2. **Normalisierung:** Text, Embeds (Titel/Beschreibung/Felder), Attachments (Download mit Limits, SHA-256, sicherer Dateiname), Reply-Referenz.
3. **Parsing:** Regel-Parser zuerst. Wenn kein Treffer → KI-Parser (strukturierte Ausgabe mit Feldwert, Quelle, Konfidenz je Feld). Bilder nur über Vision-Modul. Ergebnis: `ParsedSignal` oder `ParsedUpdate` mit `parse_status ∈ {parsed, partial, ambiguous, not_a_signal, failed}`.
4. **Korrelation (Updates):** Reply-Referenz → Signal-Code → (Autor, Symbol, Richtung, Zeitfenster) → sonst `needs_manual_mapping`. Jede Änderung als unveränderlicher `signal_updates`-Eintrag.
5. **Validierung:** Symbol-Mapping, Marktart erlaubt, Alter, Entry-Abweichung, Spread, SL-Seite, TP-Plausibilität, R/R, Duplikat, Konflikt mit offenen Positionen, frische Marktdaten.
6. **Risiko:** Kontostand frisch (< N s), Positionsgröße, Limits, Kill-Switch, Tagesverlust. Ergebnis: `ALLOW` / `REJECT(reason)` / `REQUIRE_APPROVAL(reason)`.
7. **Entscheidung nach Modus:** `observe` → nur speichern; `confirm` → Approval Queue; `auto` → direkt (nur wenn zusätzlich Quelle nicht „nur Bild“ und alle Konfidenzen über Schwelle).
8. **Ausführung:** Execution-ID (UUID) erzeugen und **vor** dem Senden in DB committen → Order mit `cl_ord_id`/`cliOrdId` = Execution-ID → Status `SUBMITTING`. Timeout → `EXECUTION_UNKNOWN` → Abfrage per Client-ID/offene Orders, **kein** Resend.
9. **Schutz:** Nach (Teil-)Fill: SL (und TP) auf **tatsächlich gefüllte** Menge, Futures `reduceOnly`. Scheitert SL → `PROTECTION_FAILED`, Alarm, konfigurierter Notfallprozess (Default: Alarm + Kill-Switch für neue Orders; Schließen nur, wenn explizit aktiviert).
10. **Überwachung:** WebSocket-Fills + REST-Reconciliation alle 30 s [A] und nach jedem Neustart. Fill einer Schutzorder → Gegenorder stornieren (App-OCO), Menge prüfen.
11. **Abschluss:** Position `CLOSED`, PnL aus realen Fills und Gebühren, Analytics-Update, Audit-Kette vollständig.

### 4.1 Zustandsmaschine `trade_executions.status`

`RECEIVED → PARSED → VALIDATED → [WAITING_FOR_APPROVAL] → SUBMITTING → ENTRY_OPEN → PARTIALLY_FILLED → FILLED → PROTECTION_PENDING → PROTECTED → OPEN → PARTIALLY_CLOSED → CLOSED`
Fehler: `REJECTED`, `EXPIRED`, `CANCELLED`, `EXECUTION_UNKNOWN`, `PROTECTION_FAILED`, `RECONCILIATION_REQUIRED`.

Übergänge sind in einer expliziten Tabelle definiert; jeder Übergang schreibt `execution_state_transitions` (alt, neu, Grund, Actor) in derselben DB-Transaktion. Unerlaubte Übergänge werfen eine Exception und erzeugen ein Risk-Event. Solange irgendeine Execution in `EXECUTION_UNKNOWN` oder `RECONCILIATION_REQUIRED` steht, blockiert Risk **alle** neuen Orders.

---

## 5. Datenbankschema (PostgreSQL 16)

Alle Preise/Mengen/Beträge `NUMERIC(38,18)`, alle Zeitstempel `TIMESTAMPTZ` (UTC), Primärschlüssel UUID (außer wo anders vermerkt). Migrationen mit Alembic, versioniert.

| Tabelle | Zweck | Wichtige Constraints |
|---|---|---|
| `providers` | Signalgeber (Discord-Author/Channel) inkl. Allowlist-Flag | unique (`guild_id`, `author_id`) |
| `discord_messages` | Felder wie Spec §9.1 | **unique `discord_message_id`**; Index (`channel_id`, `message_timestamp`) |
| `discord_message_versions` | **neu:** jede Edit-Version unverändert | unique (`discord_message_id`, `version`) |
| `attachments` | **neu:** Metadaten, SHA-256, MIME, Größe, Speicherpfad, Retention | FK → discord_messages |
| `parse_results` | **neu:** jeder Parser-Lauf (Methode, Modell, Prompt-Version, Feld-Konfidenzen, Warnungen) | FK → discord_messages |
| `trading_signals` | Felder wie Spec §9.2 + `signal_code`, `source_kind` (text/embed/image/mixed) | unique `source_message_id`; Index (`provider_id`, `symbol`, `created_at`) |
| `signal_updates` | Append-only Update-Historie (Spec §9.3) | FK → trading_signals; kein UPDATE/DELETE (DB-Rechte) |
| `approvals` | **neu:** Freigabe/Ablehnung mit User, Zeit, Snapshot der Prüfwerte | FK → trading_signals |
| `trade_executions` | Felder wie Spec §9.4 + `client_order_id`, `environment` (paper/demo/live) | **unique `execution_id`**, **unique `signal_id` je Entry** (verhindert Doppelorders) |
| `exchange_orders` | **neu:** jede einzelne Börsenorder (Entry/SL/TP), Rolle, Kraken-ID, Client-ID, Status | unique (`exchange`, `exchange_order_id`), unique `client_order_id` |
| `fills` | **neu:** reale Fills inkl. Gebühren | unique (`exchange`, `trade_id`) |
| `execution_state_transitions` | **neu:** lückenlose Zustandshistorie | append-only |
| `positions` | Felder wie Spec §9.5 | FK → trade_executions |
| `risk_events` | Spec §9.6 | Index (`severity`, `created_at`) |
| `audit_logs` | Spec §9.7 | append-only (App-Rolle ohne UPDATE/DELETE) |
| `settings` | **neu:** Laufzeit-Flags (Kill-Switch persistent, Modus) mit Versionierung | Kill-Switch-Reset nur mit Audit-Eintrag |
| `users` / `sessions` | **neu:** Dashboard-Auth, Rollen `admin`/`viewer` | – |

**Retention [A]:** Bilder 180 Tage, Rohpayloads 365 Tage, Audit/Fills/Executions unbegrenzt. Wird in `docs/DATABASE.md` dokumentiert.

---

## 6. Sicherheitskonzept

**Secrets:** nur via Umgebungsvariablen/Docker-Secrets auf dem VPS; `.env.example` ohne Werte; Pydantic `SecretStr`, Log-Filter maskiert alles, was wie Key/Token aussieht. Secrets werden nie an KI-Modelle, Dashboard oder Browser übertragen.

**Kraken-Keys:** separate Keys je Umgebung (Paper braucht keine, Demo-Futures eigene, Live eigene). Rechte nur „Query Funds“, „Query Open Orders & Trades“, „Create & Modify Orders“ (+ „Cancel/Close“). **Kein Withdraw.** IP-Allowlist auf VPS-IP. Beim Start prüft die App die Key-Rechte soweit per API möglich und bricht ab, wenn Live-Keys in `APP_ENV != production` gesetzt sind.

**Modus-Sicherheit:**
- `TRADING_MODE` fehlt → `observe`.
- `auto` erfordert **zusätzlich** `AUTO_MODE_CONFIRMATION=I_UNDERSTAND_LIVE_RISK` und `EXECUTION_ENVIRONMENT=live`; sonst Startabbruch.
- `EXECUTION_ENVIRONMENT ∈ {paper, demo, live}`, Default `paper`. Live-Adapter werden nur instanziiert, wenn `live` explizit gesetzt ist.
- Prozessstart/Deployment löst nie Orders aus: der Worker startet im Zustand „Reconcile first“, neue Orders erst nach erfolgreicher Reconciliation.

**Dashboard:** nur hinter HTTPS (Caddy/Traefik), Login mit Passwort + TOTP [A], Session-Cookies `HttpOnly`/`Secure`/`SameSite=strict`, CSRF-Token, Rollen `admin`/`viewer`, Freigaben nur `admin`. Idealerweise zusätzlich nur über Tailscale/WireGuard erreichbar [E8].

**Eingaben:** SSRF-Schutz (Host-Allowlist Discord-CDN, keine Redirects auf fremde Hosts), Dateigröße ≤ 10 MB, MIME per Magic Bytes, nur PNG/JPEG/WebP/GIF, randomisierte Dateinamen. SQL nur via ORM/Parameter.

**KI:** Nur Nachrichtentext/Bild geht an die KI, keine Konto- oder Positionsdaten. Strukturierte Ausgabe, danach harte Schema- und Plausibilitätsprüfung. KI-Ergebnisse haben keine Entscheidungsbefugnis, sondern sind nur Input für Validation/Risk.

**Rechtliches [A]:** Signale werden nur über erlaubte Wege eingelesen (siehe **[E2]**); bei manueller Weiterleitung sind die Nutzungsbedingungen des Signalgebers zu beachten. Die Plattform ist für die private Nutzung mit eigenem Konto gedacht, nicht als Dienst für Dritte (sonst wären Lizenz- und Aufsichtsfragen zu klären).

---

## 7. Risikoformeln (Kurzfassung, Details in `docs/RISK_MANAGEMENT.md`)

- `risk_budget = equity × MAX_RISK_PER_TRADE_PERCENT / 100`
- **Spot (linear):** `qty = risk_budget / (|entry − sl| + fee_rate × (entry + sl) + slippage_est)`; danach auf `lot_decimals` abrunden, gegen `ordermin`/`costmin` und verfügbares Quote-Guthaben prüfen.
- **Futures linear (z. B. PF_ Multi-Collateral, USD-quotiert) [A]:** wie Spot × Contract Size; **Futures invers (PI_/FI_)**: `PnL = contracts × contract_value × (1/entry − 1/exit)` → eigene Formel, keine Spot-Formel. Kontraktspezifikation aus `/instruments`.
- Hebel bestimmt nur die Margin, **nie** die Positionsgröße. Zusätzliche Prüfungen: `required_margin ≤ available_margin × 0,5` [A], geschätzter Liquidationspreis liegt jenseits des SL mit Puffer.
- Gesamtrisiko = Summe (|entry − aktueller SL| × qty) aller offenen Positionen. Tagesverlust = realisiert + unrealisiert seit 00:00 UTC [A].

---

## 8. Implementierungsphasen

| Phase | Inhalt | Abnahme |
|---|---|---|
| **0** | Audit, dieser Plan | **Freigabe durch Daniel** ⏳ |
| **1** | Repo, Projektstruktur (`uv`, ruff, mypy strict, pytest), Settings + Startvalidierung, strukturierte Logs (structlog, JSON, Secret-Masking), DB + Alembic + alle Tabellen, `/health`, Docker Compose (api, worker, postgres), CI (GitHub Actions) | `docker compose up` startet reproduzierbar, Health + DB-Test grün |
| **2** | Discord-Receiver: Allowlist, Rohdaten, Edits/Versionen, Replies, Attachments sicher, Dedup, Reconnect/Backfill über `channel.history` seit letzter gespeicherter ID | Aufgezeichnete Events ohne Duplikate gespeichert |
| **3** | Parser: Regeln (DE/EN, Komma/Punkt), KI-Parser austauschbar, Vision optional, Pydantic-Schema, Update-Erkennung, Korrelation; anonymisierter Testsatz (≥ 50 echte Nachrichten [A]) | Testsatz korrekt, Mehrdeutiges zurückgestellt |
| **4** | Symbol-Mapping (Kraken `AssetPairs` / Futures `instruments`), Marktdaten-Interface, Validation, Risk, Kill-Switch | Alle Risikoregeln getestet (inkl. Property-Tests mit Hypothesis) |
| **5** | `ExchangeAdapter`, `PaperAdapter` (Fills, Teilfills, Gebühren, Slippage), Zustandsmaschine, Protection Manager (App-OCO), Reconciliation, Neustart-Recovery | E2E-Paper-Trade vollständig im Audit nachvollziehbar |
| **6** | Kraken-Adapter: **Futures gegen `demo-futures`**, Spot gegen Mock-Server + `validate=true` (kein Self-Service-Sandbox); Rate Limits, Backoff, Circuit Breaker, WS-Heartbeat | Integrationstests der aktivierten Marktart grün |
| **7** | Dashboard: Übersicht, Signal Inbox, Approval Queue, Positionen, Risk Events, Audit, Provider Analytics, Auth | Signal prüfen/freigeben/ablehnen, jeder Schritt sichtbar |
| **8** | Live: `confirm`, Mini-Risiko, Monitoring, Notfallabläufe; `auto` erst nach separater Freigabe | Live-Checkliste aus Spec §12.4 dokumentiert abgehakt |

Jede Phase endet mit Tests, Lint, Typecheck, aktualisierter Doku und einer kurzen Zusammenfassung; die nächste Phase startet erst nach deiner Freigabe.

---

## 9. Technologie-Entscheidungen

| Bereich | Wahl | Begründung |
|---|---|---|
| Sprache/Runtime | Python 3.12, `uv` | Spec-Vorgabe, schnelle reproduzierbare Envs |
| Web | FastAPI + Uvicorn | async, Pydantic-nativ |
| Discord | `discord.py` 2.x | gepflegt, Gateway-Reconnect eingebaut |
| DB | **Supabase-Postgres** (vorhanden), Zugriff nur serverseitig über direkte Postgres-Verbindung (eigene DB-Rolle, kein `anon`-Zugriff, RLS auf allen Tabellen aktiv ohne Policies für `anon`/`authenticated`) + SQLAlchemy 2 async + asyncpg + Alembic. Lokal/CI: Postgres im Docker-Container | NUMERIC, Transaktionen, Constraints; Supabase wird wiederverwendet |
| Kraken | **eigene schlanke Clients** auf `httpx`/`websockets` (Signatur nach offizieller Doku) [A] | volle Kontrolle über Retries (kein Auto-Retry bei Orders), Timeouts und Logging; offizielles `python-kraken-sdk` wird in Phase 6 geprüft und nur übernommen, wenn es Retry-Verhalten steuerbar macht |
| Hintergrund | asyncio-Tasks im Worker, kein Redis in v1 | weniger bewegliche Teile |
| Frontend | Next.js (App Router) + Tailwind, nur gegen eigene API | du kennst Next.js (vorhandenes Boilerplate) |
| Tests | pytest, pytest-asyncio, Hypothesis, respx (HTTP-Mocks), Testcontainers-Postgres | |
| Deploy | Docker Compose auf VPS, Caddy für TLS | |

---

## 10. Annahmen [A] (Sammlung)

1. Greenfield, neues privates Repo.
2. Ein einzelner Discord-Server, wenige Kanäle, ein bis wenige Signalgeber.
3. Signale sind überwiegend Text/Embeds; Bilder sind Zusatz.
4. Kontowährung USD/EUR; Risikobasis = Gesamt-Equity des jeweiligen Kontos (Spot und Futures getrennt).
5. Futures: zunächst nur lineare USD-Perpetuals (`PF_…`), Isolated-ähnliche Risikobegrenzung über App-Limits; inverse Kontrakte deaktiviert.
6. Spot v1: **Long-only, ohne Margin** (Short-Signale auf Spot werden abgelehnt bzw. nur protokolliert).
7. Reconciliation-Intervall 30 s, Marktdaten gelten nach 10 s als veraltet, Kontodaten nach 60 s.
8. Tagesgrenze 00:00 UTC; Anzeige in Europe/Vienna.
9. Zeitzone/Uhr des VPS per NTP synchronisiert (Kraken-Nonce!).
10. Nutzung ausschließlich privat, eigenes Kapital.

---

## 11. Offene Entscheidungen [E] mit empfohlenem sicheren Default

| # | Frage | Empfehlung (sicherer Default) |
|---|---|---|
| **E1** ✅ beide | Kraken **Spot, Futures oder beide**? | **Architektur für beide, aktiviert zuerst nur `paper`.** Erster echter Adapter: **Futures auf Demo**, weil nur dort eine vollwertige Testumgebung existiert und `reduceOnly` + eindeutige `cliOrdId` Schutzorders sicherer machen. Live zuerst **Spot Long-only** mit kleinem Risiko (kein Hebel, kein Liquidationsrisiko). Futures live erst, wenn dein Konto die EU-Derivate-Freischaltung (Angemessenheitstest) hat. |
| **E2** ⚠️ offen | Darf der Bot dem Discord-Server hinzugefügt werden? | Daniel geht davon aus, dass der Bot **offiziell nicht zugreifen darf**. Self-Bots/User-Tokens bleiben ausgeschlossen. Erlaubte Wege: (a) Admin des Signal-Servers fragen; (b) Signale manuell in einen **eigenen Discord-Server** weiterleiten, in dem unser Bot liest; (c) Signale per **manueller Eingabe im Dashboard** (Text/Screenshot einfügen). **Konsequenz für die Architektur:** Die Pipeline bekommt ein quellenunabhängiges `SignalSource`-Interface (`discord_bot`, `manual_input`); `discord_messages` wird zu `source_messages` mit Feld `source_type`. Phase 1 hängt davon nicht ab. Phase 2 wird je nach Entscheidung als Discord-Receiver (eigener Server) oder zuerst als manueller Eingang umgesetzt. |
| **E3** | Modus erst `observe`, dann `confirm`? | **Ja:** `observe` bis Parser-Trefferquote auf echten Nachrichten belegt ist, dann `confirm` (Paper → Demo → Live), `auto` frühestens nach mehreren Wochen stabiler Live-`confirm`-Phase und separater Freigabe. |
| **E4** | Welche Kanäle, welcher Signalgeber? | Bitte Guild-ID, Channel-IDs und Autor(en) nennen, plus **20–50 Beispielnachrichten** (Screenshots/Text, anonymisiert) inkl. Updates. Default: strikte Allowlist auf Channel **und** Autor. |
| **E5** | Welche KI-/Vision-API? | **Anthropic Claude** (Structured Outputs + Vision in einem Modell); konkretes Modell wird in Phase 3 gegen die aktuelle Modellliste festgelegt. KI nur als Fallback hinter dem Regel-Parser; „nur aus Bild“ ⇒ immer manuelle Freigabe. Alternativ OpenAI/Gemini über dasselbe Interface. |
| **E6** | Frontend vorhanden/gewünscht? | Kein vorhandenes gefunden → **Next.js + Tailwind**, schlicht. Bis Phase 7 reichen API + minimaler Admin-Zugang. |
| **E7** ✅ Supabase ja, VPS nein | Vorhandener VPS / Supabase / Docker? | Empfehlung: **eigener kleiner VPS in der EU** (z. B. Hetzner, 2 vCPU/4 GB) mit Docker Compose und lokalem Postgres + täglichem verschlüsseltem Backup. **Entscheidung:** vorhandenes Supabase-Projekt als Datenbank (eigenes Schema `trading`, Backups über Supabase + zusätzlicher `pg_dump`); VPS wird erst für Phase 2 (Discord-Bot im Dauerbetrieb) benötigt. Bis dahin läuft alles lokal. Feste IP für Kraken-IP-Allowlist. |
| **E8** | Dashboard öffentlich (Domain) oder nur privat (Tailscale/VPN)? | **Nur über Tailscale/WireGuard**, zusätzlich Login + TOTP. |
| **E9** | Kontoeigenkapital / Startrisiko für Live? | Spec-Werte übernehmen, für Live-Start zusätzlich halbieren: **0,25 % je Trade, max. 2 offene Positionen, Tagesverlust 1 %, Hebel ≤ 2**. |
| **E10** | Alarmkanal außerhalb des Dashboards? | Empfehlung Telegram- oder Pushover-Push (einfach, zuverlässig). Bis dahin nur Dashboard. |
| **E11** | Notfallprozess bei fehlgeschlagenem SL? | Default: 3 Wiederholungen mit Statusprüfung, dann Alarm + Kill-Switch für neue Orders. Automatisches Schließen der Position nur, wenn du es explizit aktivierst. |
| **E12** ✅ ja | Wo soll das Repo liegen? | Neues **privates** GitHub-Repo `floimayrdaniel-web/kraken-signal-bot`, das ich in Phase 1 anlege und mit diesem Projekt verknüpfe. |

---

## 12. Wichtigste Risiken

1. **Kein OCO bei Kraken** → App-seitige Kopplung von SL/TP; Ausfall des Workers kann eine verwaiste Gegenorder hinterlassen. Mitigation: Futures-Schutzorders `reduceOnly`, Reconciliation beim Start, Alarm bei Mengenabweichung.
2. **Spot ohne Sandbox** → Spot-Adapter kann vor Live nur gegen Mocks und `validate=true` getestet werden. Mitigation: erste Live-Trades mit Mindestgröße im `confirm`-Modus.
3. **Parser-Fehler** (falsche Richtung/SL) → Mitigation: harte Plausibilitätsprüfung, Konfidenzschwellen, `confirm`-Modus, Bild-only nie automatisch.
4. **Discord-Zugang** ist voraussichtlich nicht offiziell möglich (E2). Mitigation: quellenunabhängiger Eingang, manuelle Weiterleitung/Eingabe. Das bedeutet auch mehr Latenz, was die Grenzen für Signalalter und Entry-Abweichung wichtiger macht.
5. **Regulatorik EU-Futures** → Freischaltung auf dem Kraken-Konto vorab klären (E1).
6. **Latenz Signal → Order** → max. Signalalter und Entry-Abweichung sind harte Grenzen; verpasste Signale werden bewusst ausgelassen.

---

## 13. Was als Nächstes passiert

Nach deiner Freigabe (E1, E7, E12 sind beantwortet; E2 wird erst für Phase 2 benötigt) starte ich **Phase 1**: Repo anlegen, Grundgerüst, Konfiguration mit Startvalidierung, Logging, DB-Migrationen, Health Check, Docker Compose, Test- und CI-Grundgerüst. Auch dort werden keine Börsenorders gesendet.
