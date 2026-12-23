# Car Passport

A FastAPI + PostgreSQL API that centralizes a vehicle's full service history —
records, receipts, garages — so an owner has one source of truth instead of a
shoebox of paper receipts.

This is a learning-focused project: the codebase prioritizes clean,
understandable architecture over clever abstraction. See
[`CLAUDE.md`](./CLAUDE.md) for the full set of conventions this repo follows.

## Stack

- **FastAPI** (async) + **Pydantic v2** for request/response schemas
- **PostgreSQL** + **SQLAlchemy 2.0** (async engine/session throughout)
- **Alembic** for migrations
- **JWT** auth (access + refresh tokens), **bcrypt** password hashing
- **MinIO** locally / **S3-compatible** storage in prod, for receipt files
- **Redis** + **arq** for shared rate limits and background jobs
- **Docker Compose** for local dev (API + worker + Postgres + Redis + MinIO + Mailpit)
- **pytest** + **httpx** for tests, run against a real Postgres + MinIO — no mocking

## Architecture

The app is organized by **domain**, not by technical layer. Each business
domain is a self-contained "vertical slice" under `app/modules/<area>/<domain>/`:

```
app/modules/<area>/<domain>/
  models.py      # SQLAlchemy ORM models for this domain only
  schemas.py     # Pydantic Create / Update / Response variants
  repository.py  # ALL direct DB access for this domain
  service.py     # Business logic — routers never call repository directly
  router.py      # FastAPI routes only. Thin — calls service, returns response.
```

Domains are grouped into **product areas**, and an area may only import the
areas below it — checked in CI by `lint-imports` (rules in `.importlinter`):

```
owner  │ business        consumer-app features │ garage-app features (next)
───────┴─────────
history                  the passport: vehicles, ownership, records, receipts, mileage, garages
─────────────────
catalog                  makes & models
─────────────────
accounts                 users & billing — anything may need to know who's signed in
```

That's what lets new apps (garages, fleets, insurers) share the vehicle
history without getting tangled up in each other. `app/api/routers.py`
decides which audience gets which routes; `main.py` only mounts those.

Shared infrastructure used by more than one domain lives in `app/shared/`
instead of being duplicated:

| File | Purpose |
|---|---|
| `exceptions.py` / `handlers.py` | Domain exceptions + the one global handler that turns them into HTTP responses |
| `repository.py` | `BaseRepository[T]` — create / save / get_by_id / list / count / find_one / delete |
| `pagination.py` | `PageParams`, `Page[T]` for endpoints that can grow unbounded |
| `security.py` | Password hashing + JWT encode/decode — model-free by design |
| `storage.py` | `Storage` ABC + `S3Storage` — every file upload goes through this |
| `slug.py` | `generate_slug()` |

Every error, from any endpoint, comes back the same shape:

```json
{"error": {"code": "not_found", "message": "Vehicle not found"}}
```

## Project structure

```
app/
  worker.py                  # background-job schedule (the `worker` service)
  core/config.py            # Settings (env-driven)
  db/                        # engine/session, declarative Base, the model registry
  api/routers.py             # which routes each app (audience) gets
  modules/
    accounts/
      users/                 # accounts, preferences + JWT auth
      billing/               # Stripe plans, checkout, webhooks
      ai_usage/              # AI call ledger + monthly allowance
    catalog/
      makes/                 # vehicle manufacturers (Toyota, Honda, ...)
      vehicle_models/        # models under a make (Corolla, Civic, ...)
    history/
      vehicles/              # a vehicle, identified by its VIN
      ownerships/            # who owns it, who owned it, transfers
      service_records/       # the history entries against a vehicle
      receipts/              # files attached to a service record
      mileage_logs/          # odometer history
      garages/               # shared directory of service garages
    owner/
      documents/             # insurance, registration, ... with expiry
      reminders/             # due by date and/or mileage
      dashboard/             # what's due, spend, each car at a glance
      notifications/         # emails about what's coming due
      shares/                # public history link + PDF, buyer checks, AI summary
      privacy/               # data export + account deletion
      receipt_scans/         # AI receipt reading (Pro)
  shared/                    # cross-domain infrastructure (see above)
alembic/versions/             # migrations
tests/<area>/<domain>/         # mirrors app/modules
scripts/seed.py                # demo data generator (see below)
scripts/make_admin.py          # grant/revoke admin rights (no API for it)
scripts/find_orphaned_files.py # stored files no row uses (report, or --queue to delete)
scripts/ai_usage_report.py     # AI calls, tokens (and cost) per month
scripts/eval_receipts.py       # receipt-reading accuracy (calls the real model)
evals/receipts/                # eval cases (git-ignored) + how to add them
```

## Getting started

```bash
cp .env.example .env          # adjust secrets if you care; local defaults work as-is
docker compose up -d          # Postgres + Redis + MinIO + Mailpit + API + worker
docker compose exec api alembic upgrade head
```

The API is now at `http://localhost:8000`, interactive docs at
`http://localhost:8000/docs`, MinIO console at `http://localhost:9001`
(`minioadmin` / `minioadmin`).

> **Had MinIO running before December 2026?** The old `minio/minio` image ran
> as root; the Chainguard image runs as user 65532 and can't write to the old
> volume. Hand it over once:
>
> ```bash
> docker compose stop minio
> docker run --rm --user 0 --entrypoint chown -v car-passport_minio_data:/data \
>   cgr.dev/chainguard/minio:latest -R 65532:65532 /data
> docker compose up -d
> ```

### Seed some demo data

```bash
docker compose exec api python -m scripts.seed
```

Creates 5 makes with real models, 5 garages, an admin, two demo users, and a
batch of vehicles/service records/receipts spread across them. Prints the demo
logins when it finishes:

```
admin@example.com / password123   (admin: can edit the catalog)
alice@example.com / password123
bob@example.com   / password123
```

Demo users start unverified. To try transfers, call
`POST /auth/resend-verification` and open the link from the email in
**Mailpit** at <http://localhost:8025> — every email the API sends lands
there, nothing leaves your machine.

Log in via `POST /api/v1/auth/login` in `/docs`, copy the `access_token`,
click **Authorize**, and every protected endpoint has real data behind it.
Re-running the script is safe — makes, models, garages and the demo users are
reused; vehicles/records/receipts get a fresh batch added each time.

### Admins

Admins look after the data everyone shares: they're the only ones who can
change the make/model catalog or edit and remove garages (🛡️ in the table
below). There's deliberately no API to become one:

```bash
docker compose exec api python -m scripts.make_admin someone@example.com
docker compose exec api python -m scripts.make_admin someone@example.com --revoke
```

### Background jobs

The `worker` service runs scheduled housekeeping (`app/worker.py`, using
[arq](https://arq-docs.helpmanual.io/) on Redis). It reloads on code
changes, like the API.

| Job | When | What |
|---|---|---|
| `send_due_emails` | hourly | emails users for whom it's 8am about reminders/documents newly due |
| `purge_deleted_files` | every 5 min | deletes stored files whose rows are gone (see below) |
| `purge_expired_tokens` | daily 03:00 UTC | deletes refresh tokens and emailed-link tokens past their expiry |
| `release_unused_scan_files` | daily 03:15 UTC | deletes the photo of a receipt scan never saved as a record after 30 days (the scan row stays: it's the usage log) |

```bash
docker compose logs -f worker
```

**Stored files follow their rows.** Receipts, documents and scans can be
deleted directly or disappear with a vehicle or account (database cascades
the app never sees). A Postgres trigger on each of those tables queues the
file's key in `deleted_files` in the same transaction, and
`purge_deleted_files` deletes it from storage, unless another row still uses
the same key. Files orphaned before this existed:

```bash
docker compose exec api python -m scripts.find_orphaned_files          # report
docker compose exec api python -m scripts.find_orphaned_files --queue  # delete
```

### Run the tests

```bash
docker compose exec api python -m pytest
```

Tests run against a real Postgres (`car_passport_test`, created automatically
on first `docker compose up`) and real MinIO, in a `car-passport-test` bucket
that's emptied after the run — no mocked DB or storage layer.

### Lint

```bash
docker compose exec api ruff check .
```

CI (`.github/workflows/ci.yml`) runs the lint and the full test suite on every
push to `main` and every pull request.

## Deploying

The `Dockerfile` has two targets. Compose uses `dev` (dev tools, your code
mounted, reload). `prod` is what to deploy:

```bash
docker build --target prod -t car-passport .
```

- **Runs as a non-root user**, with runtime dependencies only
  (`requirements.txt`; test and dev tools live in `requirements-dev.txt`),
  `WEB_CONCURRENCY` workers (default 2, roughly one per CPU core), and a
  `HEALTHCHECK` on `/health`.
- **Three processes, one image:** the API (the default command), the worker
  (`arq app.worker.WorkerSettings`) and migrations (`alembic upgrade head`).
  Run migrations as a one-off step on each deploy, before the new API starts,
  never at container start-up: two replicas starting together would race.
- **Behind a load balancer**, set `FORWARDED_ALLOW_IPS` to its address so
  rate limits and logs see the real client IP (uvicorn runs with
  `--proxy-headers`).
- **It won't start with a weak secret:** outside `APP_ENV=local`, a
  `JWT_SECRET_KEY` that's the example value or under 32 characters stops the
  app at start-up. Generate one with `openssl rand -hex 32`.
- **Also needed in production:** Postgres, Redis, S3-compatible storage, an
  SMTP provider, and the `ANTHROPIC_API_KEY` / Stripe settings from
  `.env.example`. CI builds the prod image on every PR and checks it starts.

## Contributing

`main` is protected: every change goes through a branch, a pull request and a
green CI run, then a squash merge. Branch naming, commit style and the full
workflow are in [CONTRIBUTING.md](CONTRIBUTING.md).

## API overview

All routes are prefixed with `/api/v1`. 🛡️ = admins only. 🔒 = requires `Authorization: Bearer
<token>`.

| Domain | Routes |
|---|---|
| **Auth** | `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh` (rotates), `POST /auth/logout`, `POST /auth/verify-email`, 🔒 `POST /auth/resend-verification`, `POST /auth/forgot-password`, `POST /auth/reset-password` |
| **AI** | 🔒 `GET /ai/usage` (this month's allowance, all AI features) |
| **Users** | 🔒 `GET /users/me`, 🔒 `PATCH /users/me` (country, locale, time zone, currency, distance unit, reminder emails) |
| **Privacy** | 🔒 `GET /users/me/export` (all your data as JSON), 🔒 `DELETE /users/me` (body: `{"password": ...}`) |
| **Makes** | `GET /makes`, `GET /makes/{id}`, 🛡️ `POST /makes`, 🛡️ `PUT/DELETE /makes/{id}` — public catalog, admins edit |
| **Vehicle models** | `GET /models?make_id=`, `GET /models/{id}`, 🛡️ `POST /models/make/{make_id}`, 🛡️ `PUT/DELETE /models/{id}` — public catalog, admins edit |
| **Vehicles** | 🔒 `POST/GET /vehicles` (paginated, `?include_past=true` adds cars you sold), 🔒 `GET/PUT/DELETE /vehicles/{id}` |
| **Ownership transfers** | 🔒 `POST /transfers/vehicle/{vehicle_id}`, 🔒 `GET /transfers/incoming`, 🔒 `GET /transfers/outgoing`, 🔒 `POST /transfers/{id}/accept\|decline\|cancel` |
| **Garages** | `GET /garages`, `GET /garages/{id}`, 🔒 `POST /garages`, 🛡️ `PUT/DELETE /garages/{id}` — public directory; anyone signed in adds, admins edit |
| **Service records** | 🔒 `POST/GET /service-records/vehicle/{vehicle_id}` (paginated), 🔒 `GET/PUT/DELETE /service-records/{id}` |
| **Receipts** | 🔒 `POST/GET /receipts/service-record/{id}`, 🔒 `GET /receipts/{id}/download-url`, 🔒 `DELETE /receipts/{id}` |
| **Receipt scans (AI)** | 🔒 `POST /receipt-scans/vehicle/{vehicle_id}` (multipart), 🔒 `GET /receipt-scans/{id}`, 🔒 `POST /receipt-scans/{id}/service-record`, 🔒 `GET /receipt-scans/usage` |
| **Billing** | 🔒 `POST /billing/checkout` (`{"interval": "month"\|"year"}`), 🔒 `POST /billing/portal`, 🔒 `GET /billing/subscription`, `POST /billing/webhook` (Stripe only, signature-checked) |
| **Mileage logs** | 🔒 `POST/GET /mileage-logs/vehicle/{vehicle_id}` (paginated), 🔒 `DELETE /mileage-logs/{id}` |
| **Documents** | 🔒 `POST/GET /documents/vehicle/{vehicle_id}` (multipart upload), 🔒 `POST /documents/vehicle/{vehicle_id}/scan` (AI fills it in), 🔒 `GET/PUT/DELETE /documents/{id}`, 🔒 `GET /documents/{id}/download-url` |
| **Reminders** | 🔒 `POST/GET /reminders/vehicle/{vehicle_id}` (`?include_completed=true`), 🔒 `GET/PUT/DELETE /reminders/{id}`, 🔒 `POST /reminders/{id}/complete` |
| **Dashboard** | 🔒 `GET /dashboard` |
| **Sharing** | 🔒 `POST/GET /shares/vehicle/{vehicle_id}`, 🔒 `DELETE /shares/{id}` (revoke), 🔒 `POST/DELETE /shares/{id}/summary` (AI summary), `GET /public/history/{token}`, `GET /public/history/{token}/pdf` — public, no login |

`GET /health` (no prefix) is a plain liveness probe.

### Accounts & sessions

- **Email verification:** sign-up sends a link. Unverified accounts work
  normally except for ownership transfers, which are addressed by email.
- **Password reset:** `forgot-password` always answers 202 (it never reveals
  which emails have accounts); the link works once, for 60 minutes, and
  using it logs out every existing session.
- **Refresh-token rotation:** each `/auth/refresh` uses up the refresh token
  and returns a new pair. Replaying a used one means it was copied, so that
  whole login is revoked. Access tokens are short-lived and never looked up.
- Emailed tokens and refresh tokens are stored as hashes / IDs, never in a
  form that could be replayed from a database leak.
- **Rate limits** (per IP) on register, login, refresh, verification and
  password-reset endpoints → `429 rate_limited`. Counted in Redis, so every
  API process and server shares them. If Redis is down, requests are allowed
  (and the outage is logged) rather than locking everyone out.
- **Logging:** one line per request with method, path, status and duration.
  Every response has an `X-Request-ID` header, and every log line carries it.
  Readable text locally, JSON lines elsewhere (`APP_ENV` ≠ `local`).

### Your data: export and deletion

- **Export:** `GET /users/me/export` returns everything stored about you as
  one JSON file: account, vehicles and ownership periods, the records and
  readings you added, documents, reminders, share links, scans and AI usage.
  Receipts and documents come as download links that work for 7 days.
  Passwords and internal storage keys are never included.
- **Deletion:** `DELETE /users/me` with your password. What goes and what
  stays:
  - **Goes:** the account, documents, reminders, scans, share links, AI
    usage, tokens and every stored file of yours, plus any car **only you**
    ever owned, with its history.
  - **Stays, anonymised:** records you added to cars that have changed
    hands. They're part of those cars' history, which the next owners and
    buyers rely on, and they no longer identify you. Your ownership periods
    stay too, without you, so owner counts stay true.
  - A car with earlier owners that you still own is left **ownerless**: the
    next person to register its VIN takes it over, history and all.
  - Refused (409) while a Pro plan is still renewing: cancel it first, so
    nothing keeps charging. A confirmation email is sent afterwards.

### Ownership: the history belongs to the car

A vehicle is identified by its VIN, and its history follows it from owner to
owner. Who may do what is decided in one place, `OwnershipService`:

| You are… | You can |
|---|---|
| **Current owner** | See the full history (including previous owners' records), add records, edit/delete the records *you* added, start a transfer |
| **Past owner** | Read-only: the vehicle, plus records dated up to the day you sold it |
| **Anyone else** | Nothing — a 404, identical to the vehicle not existing |

- A sale is a transfer: the seller offers the car to the buyer's email, the
  buyer accepts, and ownership moves over in one transaction. Offers expire
  after 14 days.
- A vehicle that has ever changed hands can't be deleted — its history belongs
  to everyone who owned it.
- Past owners get an honest 403 on writes (they already know the car exists);
  strangers always get a 404.

### Owner features

- **Mileage logs:** every odometer reading, by hand or from a service record's
  odometer field (copied automatically, kept in sync on edit/delete). The
  vehicle's `current_mileage` is always the latest reading — setting it on
  the vehicle just logs today's reading. Odometers only go up: a reading that
  contradicts the history is rejected with a 422.
- **Documents:** insurance, registration, inspection, warranty, other — a file
  plus optional issue/expiry dates and an `expiry_status`. Private to the
  uploader: they carry the owner's name, so they don't pass to the next owner.
  `POST /documents/vehicle/{id}/scan` lets AI fill in the kind, title and
  dates (one AI action). It's saved straight away, since documents are
  private and editable, with `ai_filled: true` and `ai_warnings` for what to
  check: unreadable dates, expiry before issue, or a number plate that isn't
  this car's. Editing the document clears the warnings. Expiring documents
  then come up in the dashboard and the due emails like any other.
- **Reminders:** due by date, mileage, or both (whichever comes first), with
  an optional repeat (`repeat_months` / `repeat_km`). Completing a repeating
  one schedules the next from the day and mileage it was done. Private to the
  current owner.
- **Due emails:** around 8am in the owner's own time zone, one email listing
  reminders and documents that have just become due soon or overdue (the same
  list as the dashboard), with distances in their unit. Each item is emailed
  once per status, and again if its due date or mileage changes. Verified
  addresses only; `email_reminders: false` turns them off.
- **IDs are UUIDv7** everywhere (`"id": "01a020c2-f4be-7952-…"`): nothing to
  count or guess in a URL, and still time-ordered so indexes stay fast. A
  non-UUID id in a path is a 422.
- **Countries, currencies, units:** codes only — ISO 3166 countries (`GB`),
  ISO 4217 currencies (`USD`), BCP 47 locales (`en-GB`), IANA time zones.
  A cost always carries its currency (defaulting to the user's preferred
  one), and totals come back one per currency, never added across them.
  Distances are km in the DB and the API; `distance_unit` is a display
  preference for clients. See `app/shared/i18n.py`.
- **Status everywhere** comes from `app/shared/due.py`: `overdue`, `due_soon`
  (within 30 days or 1,000 km) or `ok`.
- **Dashboard:** overdue and due-soon items across all your cars, most urgent
  first; spend on records you added (per currency); last service and mileage per car. For
  documents, only the newest expiry per kind counts, so a renewed policy
  doesn't leave last year's showing as expired.
- **Shareable history:** a read-only link (1–365 days, default 30) showing the
  vehicle, owner count, full service history with garages and receipt counts,
  and odometer readings — never anything identifying an owner. Also as a PDF,
  in any language: bundled Noto fonts (`app/assets/fonts/`, SIL Open Font
  License) with text shaping, so Urdu and Arabic join and run right to left.
  Links can be revoked, count their views, and stop working when the car is
  sold. Public endpoints are rate-limited (60/min per IP).
- **Checks for buyers:** every shared history carries `checks`, worked out
  by plain code (no AI): record count and span, how many have receipts or a
  named garage, average km a year, and `flags` worth asking about, such as
  service gaps over 18 months, a last service over 18 months ago, an odometer
  that went down, or no receipts at all.
- **AI summary (optional):** `POST /shares/{id}/summary` has Claude write 3–5
  neutral sentences for the buyer, in the owner's `locale`, from exactly what
  the buyer sees (minus VIN and plate) plus the checks. It's told to mention
  every flag and never to guess at condition or value. It appears on the
  page and PDF labelled as AI-written. The owner can regenerate it or remove
  it (`DELETE /shares/{id}/summary`) but can't edit it. One AI action each.

### AI receipt scanning

1. `POST /receipt-scans/vehicle/{id}` with a photo (JPEG/PNG/HEIC) or PDF.
   Claude reads it and the API answers with a **draft**: date, odometer,
   service type, description, cost, and the garage if it matches one in the
   directory, plus the line items, currency and `warnings` (unreadable fields,
   "not a vehicle receipt", an odometer that contradicts the history).
2. The owner checks the draft, then `POST /receipt-scans/{id}/service-record`
   with the final fields. That runs every normal service-record check and
   attaches the scanned file as the record's receipt. Nothing reaches the
   history without this step.

- **One AI allowance:** every AI feature draws on the same monthly allowance
  (calendar month, UTC), counted from the `ai_usage` ledger: one row per AI
  call, with its model and tokens. `free` gets `FREE_AI_ACTIONS_PER_MONTH`
  (default 5); `pro` is unlimited unless `PRO_AI_ACTIONS_PER_MONTH` sets a
  fair-use cap (worth setting before launch). Over it → `402
  quota_exceeded`, checked *before* calling the AI; a failed call doesn't
  count. `GET /ai/usage` shows it (`GET /receipt-scans/usage` still works,
  deprecated).
- **How accurate it is:** `python -m scripts.eval_receipts` runs the real
  reader over receipts with known answers and scores each field
  (`--synthetic 10` generates some to start with). Real receipts stay out of
  git; see [evals/receipts/README.md](evals/receipts/README.md).
- **What it costs:** `python -m scripts.ai_usage_report` lists calls and
  tokens per month, feature and model, with the cost once
  `AI_PRICE_INPUT_PER_MTOK` / `AI_PRICE_OUTPUT_PER_MTOK` are set.
- **Model:** `AI_MODEL` (default `claude-sonnet-5-5`). HEIC and very large
  photos are converted/scaled to JPEG before sending; the stored receipt is
  always the original file.
- **No key, no problem:** with `ANTHROPIC_API_KEY` empty, scanning answers
  `503 service_unavailable` and everything else works. Tests use a fake
  reader, so CI never calls the API.
- **Privacy:** receipt and document images, and a shared history's records
  (for its summary), are sent to Anthropic; mention it in the privacy
  policy before launch.

To try it for real, put a key in `.env` (`ANTHROPIC_API_KEY=...`), run
`docker compose up -d api`, and use Swagger at `/docs`.

### Paid plans (Stripe)

- **Upgrade:** `POST /billing/checkout` returns a link to Stripe's hosted
  checkout (monthly or yearly). Card details never touch this API.
- **Manage:** `POST /billing/portal` returns a link to Stripe's billing portal:
  change card, switch monthly/yearly, cancel, download invoices.
- **Webhooks keep us in sync:** Stripe calls `POST /billing/webhook`; every
  event's signature is verified, each event is handled once (Stripe can send
  one twice), and the subscription is re-read from Stripe rather than trusted
  from the event, so events arriving out of order can't leave stale state.
- **`users.plan` is the one switch:** `active` / `trialing` / `past_due`
  → `pro`; anything else → `free`. A failed card keeps Pro while Stripe
  retries (the user gets an email); Pro ends when Stripe gives up and cancels.
- **Emails:** welcome to Pro, payment failed, Pro ended.
- Subscribing needs a verified email. No free trial: the free plan is the trial.
- **Prices live in Stripe**, not in code — only their ids are config
  (`STRIPE_PRICE_MONTHLY`, `STRIPE_PRICE_YEARLY`).
- **Tax:** `STRIPE_AUTOMATIC_TAX=true` has Stripe calculate and collect sales
  tax / VAT. Off by default — set up Stripe Tax in the dashboard first.
- Without `STRIPE_SECRET_KEY`, checkout/portal/webhook answer 503 and
  everything else works. Tests use a fake provider.

**Trying it locally (Stripe test mode):**

1. In the Stripe dashboard (test mode), create a product "Car Passport Pro"
   with a monthly and a yearly recurring price. Put the secret key and both
   price ids in `.env`.
2. Install the Stripe CLI and forward webhooks:
   `stripe listen --forward-to localhost:8000/api/v1/billing/webhook` —
   it prints a `whsec_...` secret; put it in `.env` as `STRIPE_WEBHOOK_SECRET`.
3. `docker compose up -d api`, call `POST /billing/checkout` (verified user),
   open the link, and pay with test card `4242 4242 4242 4242`.

## Current status

**Built:** the full vehicle catalog (makes → models → vehicles), JWT auth,
VIN-based vehicles whose history transfers between owners, garages, service records, receipt uploads
through the storage abstraction, and a demo-data seed script. Receipt uploads
are checked against a content-type allowlist and the configured size limit;
presigned download URLs work from a browser, not just inside the Docker
network (`S3_PUBLIC_ENDPOINT_URL`). Email verification, password reset,
refresh-token rotation, rate limiting and structured logging. Mileage logs,
documents, reminders, a dashboard and a shareable history (web + PDF).
AI receipt scanning with free/pro plan limits, and Stripe billing. Admin
role for the shared catalog, a background worker (Redis + arq) for reminder
emails and cleanup, stored files deleted with their rows, one AI allowance
with token tracking and an accuracy harness, AI document scanning, buyer
checks and an AI summary on shared histories, data export and account
deletion, and PDFs in any script (Noto fonts with text shaping). 207 tests,
all green.

**Not built yet:**
- A production image and deployment (multiple workers, non-root, no
  `--reload`), with password hashing moved off the event loop
- Stripe tested end to end with real test-mode keys
- The garage app (`app/modules/business/`)

See recent commit history / conversation notes for the reasoning behind
specific architectural choices (ownership via 404 vs 403, CASCADE vs RESTRICT
per relationship, why `garages` is a shared directory rather than per-user).
