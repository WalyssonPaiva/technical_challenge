# White Guy Challenge

FastAPI + PostgreSQL backend with a small Next.js frontend for managing local records, inspecting the mock CRM side, and triggering full bidirectional sync runs.

## Stack

- Backend: FastAPI + SQLAlchemy + Alembic
- Database: PostgreSQL
- Frontend: Next.js in [`technical-challenge-frontend/`](technical-challenge-frontend/README.md)
- External dependency: the mock CRM API must already be running on `http://localhost:8001/v1`

## Run From Zero

This section assumes Docker only.

1. Make sure Docker is installed.
2. Make sure the mock CRM API is already running outside this repo on `http://localhost:8001/v1`.
3. Create the backend env file if needed:

```bash
cp .env.example .env
```

4. Start the local stack:

```bash
./scripts/docker-up.sh -d
```

This starts:

- Postgres on `localhost:5432`
- FastAPI backend on `localhost:8000`
- Next.js frontend on `localhost:3000`

5. Open:

- Backend health: `http://localhost:8000/health`
- Frontend: `http://localhost:3000`

6. Stop the stack:

```bash
./scripts/docker-down.sh
```

## Frontend

The frontend lives in [`technical-challenge-frontend/`](technical-challenge-frontend/README.md) and is also built by the root `docker-compose.yml`.

What it does:

- shows a `Local DB` panel for this API
- shows a `Mock API` panel for the external CRM
- supports basic CRUD for Company, Address, Contact, and Deal on both sides
- supports local `page/limit` pagination and mock cursor pagination
- exposes a `Sync now` action that calls the backend sync route

The mock API bearer token stays server-side in the frontend container env.

## Tests

Run the Dockerized test suite:

```bash
./scripts/test-docker.sh
```

You can also run pytest inline:

```bash
docker-compose run --rm --no-deps api python -m pytest
```

Useful variants:

```bash
docker-compose run --rm --no-deps api python -m pytest tests/test_sync_service.py
docker-compose run --rm --no-deps api python -m pytest -k company
```

Notes:

- The tests do not require the live mock CRM API.
- They use fake CRM clients plus SQLite fixtures.
- Only real sync/manual remote CRUD flows need the live mock API process.

## Shell Scripts

Only these helper scripts exist in [`scripts/`](scripts/):

- `./scripts/docker-up.sh`
  Runs `docker compose up --build`.
- `./scripts/docker-down.sh`
  Runs `docker compose down`.
- `./scripts/test-docker.sh`
  Builds the API image and runs the test suite in Docker.

## Main Runtime Routes

Backend routes:

- `GET /health`
- `POST /api/v1/sync`
- `GET|POST|PATCH|DELETE /api/v1/companies`
- `GET|POST|PATCH|DELETE /api/v1/addresses`
- `GET|POST|PATCH|DELETE /api/v1/contacts`
- `GET|POST|PATCH|DELETE /api/v1/deals`
- `POST|DELETE /api/v1/deals/{deal_id}/contacts/{contact_id}`

Frontend route:

- `GET /` on `http://localhost:3000`

## Architectural Decisions And Trade-Offs

### Database choice

PostgreSQL is the runtime database because the sync logic depends on `pg_trgm` for Company candidate lookup and because Postgres is a more realistic fit for migrations, locking, and future concurrency than SQLite.

Trade-off:

- PostgreSQL increases setup cost compared with SQLite.
- SQLite is still used in tests for speed and isolation, so exact trigram behavior is approximated there with fallback fuzzy matching.

### Backend shape

The backend is a single FastAPI service with one shared sync service used by both the HTTP route and the CLI.

Reasons:

- Keeps the challenge implementation small and testable.
- Avoids duplicating sync logic between route and command-line entrypoints.
- Makes it easier to reason about retry behavior, logging, and entity ordering.

Trade-off:

- Sync currently runs synchronously in-process.
- A long sync occupies the request thread and is not ideal for production-scale workloads.

### Data model approach

The local tables intentionally mirror the mock CRM entities closely instead of using a generic multi-CRM abstraction.

Reasons:

- Simpler to finish in a take-home.
- Easier to inspect, test, and debug.
- Fewer translation layers.

Trade-off:

- Less reusable if a second CRM provider is introduced later.
- Some sync concerns stay embedded in entity-specific code instead of a generic framework.

### Sync conflict model

The sync uses `updated_at` plus last-write-wins behavior, with explicit row-level retries and partial-failure continuation.

Reasons:

- Easy to explain.
- Deterministic.
- Good enough for a challenge without building a full conflict-resolution UI.

Trade-off:

- It can still overwrite data that is semantically better but older.
- Delete semantics and duplicate semantics remain simplified.

## LLM Provider And Threshold Justification

The optional LLM provider is OpenAI.

- Model name comes from `APP_LLM_MODEL_NAME`.
- The current default is `gpt-5.4-mini`.
- The code uses structured JSON output for Company matching decisions.

Important caveat:

- I did not test the OpenAI path end-to-end because no token was available during implementation and there was not enough time left to add a proper live-provider validation pass.

### Thresholds

The current thresholds are:

- `0.93` for auto-merge
- `0.75` for review
- below that, create a new Company

Why these numbers:

- They are a practical starting point, not something rigorously calibrated.
- They are partly a guess based on the normalized-name logic, suffix handling, domain equality, and fuzzy similarity behavior observed during implementation.
- They are intentionally conservative enough to avoid blindly merging weak matches.

What happens without the LLM:

- The system falls back to database-first candidate lookup using PostgreSQL `pg_trgm`.
- After retrieving top candidates, it uses normalized/fuzzy scoring only.
- This fallback is the only matching path I effectively validated end-to-end.

If I had more time here, I would build a labeled Company-match dataset and tune the thresholds against real precision/recall results instead of using heuristic cutoffs.

## What I’d Do With More Time

- Move sync execution out of the request thread into an async/background job system.
- Add a `sync_jobs` table and return a job id from `POST /api/v1/sync` instead of blocking the request.
- Add `GET /api/v1/sync/{job_id}` for job status and result polling.
- Add cron-specific schedules for different sync modes.
- Run incremental sync on a short cadence, for example every few minutes.
- Run a full reconciliation sync on a lower cadence, for example nightly.
- Add separate scheduled jobs for cleanup tasks such as delete reconciliation, stale review reminders, and cache cleanup.
- Add entity-specific schedules if needed, for example Contacts more often than Deals.
- Add a dead-letter / failed-items queue instead of only returning row failures in the run summary.
- Add metrics and alerts around retries, failure rate, review rate, and sync duration.
- Add better delete semantics, especially around remote duplicates and multiple possible external identities.
- Add a proper audit trail for each row change instead of just run summaries and review items.
- Add webhook ingestion so the system is not forced to rely only on polling.
- Add a manual review UI for ambiguous Company matches.
- Add Postgres-based integration tests so `pg_trgm` behavior is tested directly, not only approximated through the SQLite fallback.

## Anything Considered And Rejected

These are the main approaches I considered earlier and then dropped or simplified.

- A more generic sync architecture with shared endpoint catalogs, repository layers, DTO-heavy adapters, and a separate external-links abstraction was suggested by codex planning.
  This was part of the initial planning direction, but it was too heavy for the challenge and was explicitly simplified later.
- Running the mock API inside this repo’s Docker Compose stack.
  This was rejected because I want a simple configuration and more plug and play approach, without something so externally coupled to the stack.
- A sync route with per-entity filters and sync limits.
  This was rejected because the final requirement was to always sync the whole graph, not let the public route do partial entity runs.
- A more formal alias table for representing multiple remote ids pointing to one canonical local Company.
  I considered it because duplicate remote Companies can justify it, but I kept the simpler challenge-scoped approach instead of widening the schema and sync semantics further.
- A full queue/worker architecture in v1.
  This was a good production direction, but not the right complexity level for the current scope.
- Overly abstract database/sync layers that made the code cleaner in theory but slower to finish and harder to reason about under time pressure.

## AI Tool Note

Initial planning started with `gpt-5.4` using `xhigh` reasoning in planning mode.

Detailed workflow notes are intentionally kept out of this README and live in [AI_TOOL_WORKFLOW.md](/C:/Users/walys/Documents/projects/white_guy_challenge/AI_TOOL_WORKFLOW.md).
