# Car Passport — Project Conventions

## What this project is
A FastAPI + PostgreSQL app that centralizes a vehicle's full service history (records,
receipts, garages) so owners have one source of truth instead of scattered paper
receipts. Learning-focused: prioritize clean, understandable architecture over clever
abstraction.

## Stack
- FastAPI (async)
- PostgreSQL + SQLAlchemy 2.0 (async engine/session — never mix sync and async DB calls)
- Alembic for migrations
- Pydantic v2 for schemas
- Docker Compose for local dev (Postgres + API + worker + Redis + MinIO + Mailpit)
- Redis: shared rate-limit counters, and the queue for background jobs (arq)
- MinIO locally / S3-compatible storage in prod for receipt files
- JWT auth (access + refresh tokens)

## Architecture: vertical slice modules, grouped by product area
This project is organized by **domain**, not by technical layer. Each business domain
lives in its own folder under `app/modules/<area>/<domain>/` and is self-contained:

```
app/modules/<area>/<domain>/
  models.py      # SQLAlchemy ORM models for this domain only
  schemas.py     # Pydantic request/response models (Create, Update, Read variants)
  repository.py  # ALL direct DB access (queries, commits) for this domain lives here
  service.py     # Business logic. Calls repository. Routers never call repository directly.
  router.py      # FastAPI route definitions only. Thin — calls service, returns response.
  jobs.py        # (optional) background jobs. Thin like router.py — builds the service, calls it.
```

Rules:
- `router.py` must never import `repository.py` directly. Always go through `service.py`.
- `service.py` must never build raw SQLAlchemy queries. That belongs in `repository.py`.
- `service.py` must never touch `repository.db`. To persist changes to a loaded entity,
  mutate it and call `repository.save(entity)`.
- Cross-domain logic (e.g. dashboard aggregating vehicles + service_records) goes in its
  own module, not bolted onto an existing domain.
- Shared code used by 2+ modules (base repository class, custom exceptions, pagination
  helpers) goes in `app/shared/`, not duplicated per module.

### Product areas
Domains are grouped by which product they belong to:

| Area | Domains | What it is |
|---|---|---|
| `accounts` | users, billing, ai_usage | Who you are, what you pay. Every app uses it. |
| `catalog` | makes, vehicle_models | Reference data. |
| `history` | vehicles, ownerships, service_records, receipts, mileage_logs, garages | The passport itself — the core every app shares. |
| `owner` | documents, reminders, dashboard, notifications, shares, receipt_scans, privacy | Consumer-app features. |
| `business` | *(next: the garage app)* | Garage-app features. |

**Areas only import downward:** `owner` / `business` → `history` → `catalog` → `accounts`.
`accounts` is the floor, so any area (the catalog included) can use `CurrentUser` /
`AdminUser` from `accounts/users/dependencies.py`.
Areas on the same level never import each other (`owner` ↛ `business`). `app/shared`,
`app/core` and `app/db` never import a module. These rules are enforced by
`lint-imports` (config in `.importlinter`) in CI — a PR that breaks them fails.

If a lower area seems to need something from a higher one, the code is in the wrong
area, or the higher area should call down instead. Don't add an exception to the
contract.

### API surfaces
`app/api/routers.py` decides which app serves which routes: `common_router` (auth,
account, billing, catalog), `owner_router`, `public_router` (no login) and
`business_router` (`/api/v1/business/...`). `main.py` mounts only these. A new module's
router is added to its audience's router there, never directly to `main.py`.

### Background jobs
Work no request triggers (purging expired tokens, sending reminder emails, cleaning
up storage) is a function in its module's `jobs.py` that takes a DB session.
`app/worker.py` schedules it (`scheduled(job, hour=..., minute=...)`) and runs in the
`worker` service (arq). Jobs must be safe to run twice: a crash mid-run means the
next run redoes it. Modules never import `app/worker.py` or `app/api/` (lint-imports).

### The 404 pattern
`service.get(id)` fetches **or raises** `NotFoundException`. Routers call it and return —
they never re-check for `None`. This is why routers are 3 lines each.

### What lives in `app/shared/`
| File | Purpose |
|---|---|
| `exceptions.py` | `AppException` + `NotFound` / `Conflict` / `Unauthorized` / `Forbidden` / `Validation` / `BadRequest` / `TooManyRequests` / `PaymentRequired` / `ServiceUnavailable` / `Ai` / `PaymentProvider` / `Storage` |
| `handlers.py` | The one global exception handler. Registered in `main.py`. |
| `repository.py` | `BaseRepository[T]` — `create` / `save` / `get_by_id` / `list` / `count` / `find_one` / `delete` |
| `payments.py` | `PaymentProvider` ABC + `StripePaymentProvider`. All Stripe calls go through `get_payment_provider()`; nothing else imports `stripe`. |
| `pagination.py` | `PageParams`, `Page[T]`, `get_page_params` dependency |
| `security.py` | Password hashing (bcrypt) + JWT encode/decode. Model-free by design. |
| `storage.py` | `Storage` ABC + `S3Storage`. All uploads go through `get_storage()`; `ensure_upload_allowed()` checks type and size. |
| `slug.py` | `generate_slug()` |
| `email.py` | `EmailSender` ABC + `SmtpEmailSender`. All email goes through `get_email_sender()`. |
| `ai.py` | `ReceiptReader` / `DocumentReader` / `HistorySummarizer` ABCs. Their Claude versions share `ClaudeBase._parse()` (schema output, errors, tokens); file readers add `ClaudeFileReader._extract()`. Everything goes through a `get_*()` dependency; tests override them with fakes. Readers return `AiResult(output, usage)`: a feature calls `AiAllowanceService.ensure_available()` before the AI and `record()` after, so every call is counted and costed. |
| `due.py` | `due_status()` → `overdue` / `due_soon` / `ok`. Used by documents, reminders, dashboard. |
| `i18n.py` | `CountryCode` / `CurrencyCode` / `Locale` / `Timezone` schema types, `DistanceUnit`, `format_distance()`, `Money` + `totals_by_currency()`. Codes stored, never names; distances always km. |
| `rate_limit.py` | `rate_limit(scope, max, window)` dependency → `TooManyRequestsException` (429). Counts in Redis when `REDIS_URL` is set, in memory otherwise; fails open if Redis is down. |
| `redis.py` | `get_redis()` — the API's one Redis pool. |
| `file_cleanup.py` | `DeletedFile` queue + `delete_file_with_row(table)`: a trigger queues a row's file key when the row is deleted (cascades too); the `purge_deleted_files` job deletes the file. |

### Error response shape
Every error, from any endpoint, comes back as:
```json
{"error": {"code": "not_found", "message": "Make not found"}}
```
Validation errors add `"details": [{"field": "year", "message": "..."}]`.

## Naming conventions
- Python idiomatic: `snake_case` for functions/variables/files, `PascalCase` for classes.
  (Note: this differs from the camelCase convention used in the PHP/Laravel codebase —
  intentional, since mixing conventions across languages causes more confusion than it
  saves.)
- SQLAlchemy models: singular PascalCase (`ServiceRecord`, not `ServiceRecords`).
- Primary keys are UUIDv7: `id: Mapped[UUID] = mapped_column(primary_key=True, default=new_id)`
  (`new_id` from `app/db/base.py`). Foreign keys are `Mapped[UUID]`, and so are ids in
  schemas, path params and service signatures. Never integer ids.
- Pydantic schemas: `<Entity>Create`, `<Entity>Update`, `<Entity>Response`.
- **Module folder names are plural and snake_case**: `makes/`, `vehicle_models/`,
  `vehicles/`, `service_records/`. The folder holding `VehicleModel` is `vehicle_models/`,
  not `models/`, so `models.py` inside it stays unambiguous.
- **Route paths use kebab-case**: `/service-records`, `/mileage-logs`. Decided once, here.
- Every module's ORM classes must be re-exported from `app/db/models.py`, or Alembic
  autogenerate will silently skip its tables.

## Error handling
- Use custom exceptions from `app/shared/exceptions.py` (e.g. `NotFoundException`,
  `UnauthorizedException`) raised from `service.py`.
- Exception → HTTP status mapping is handled by a single global exception handler
  registered in `main.py`. Routers should not contain try/except blocks for domain errors.

## Testing
- Every new module gets at least a happy-path test under `tests/<area>/<domain>/`.
- Use pytest + httpx `AsyncClient` against the FastAPI app with a test database.
- When generating a new module, always generate its test alongside it — don't leave this
  for later.

## What NOT to do
- Don't store uploaded files in Postgres — always through the storage abstraction in
  `app/shared/storage.py`.
- Don't call `storage.delete()` when deleting a row. A new table holding a file key
  calls `delete_file_with_row(Model.__table__)` and its migration creates the same
  trigger; the worker deletes the file once the row is really gone.
- Don't add business logic to `router.py` "just this once."
- Don't skip Alembic migrations by hand-editing the DB schema.
- Don't auto-accept large multi-file generations without showing a plan first — this is a
  learning project; the human reviews architecture-level decisions, the agent handles
  boilerplate.  