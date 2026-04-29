# White Guy Challenge Backend

FastAPI backend for syncing a local PostgreSQL database with the `crm-api-mock` API.

## Main components

- FastAPI app with `POST /api/v1/sync`
- CLI entrypoint using the same sync service
- SQLAlchemy models and Alembic migrations
- Concrete client for the mock CRM `/v1/*` endpoints
- Company duplicate matching with `pg_trgm`, deterministic thresholds, and optional OpenAI review

## Available routes

### `GET /health`

Simple liveness check.

Example response:

```json
{
  "status": "ok"
}
```

### `POST /api/v1/sync`

Triggers one full bidirectional sync run. This is the same operation used by the CLI.
It always processes all synced entity types: `company`, `address`, `contact`, `deal`, plus deal-contact associations.

Request body:

```json
{
  "no_llm": false,
  "dry_run": false
}
```

Notes:

- `no_llm` disables the optional LLM-assisted company matching step.
- When `no_llm=false`, Company duplicate checks can call OpenAI using `APP_LLM_MODEL_NAME` and `OPENAI_API_KEY`.
- If `OPENAI_API_KEY` is missing, Company matching falls back to deterministic similarity scoring automatically.
- `dry_run` executes the sync logic without writing changes to the local database or the external CRM.
- Pulling from the mock CRM uses its native cursor pagination contract: `data`, `next_cursor`, `has_more`.
- Remote API `429` and `5xx` responses are retried automatically up to 3 times with exponential backoff starting at 2 seconds.
- If a specific row still fails after 3 attempts, it is skipped and the sync continues with the next row.
- For unmatched remote Companies, the sync first checks `external_id`, then runs a duplicate search against local Companies using PostgreSQL `pg_trgm`.
- The fallback matcher uses three confidence bands: `high` merges, `medium` creates a review item, `low` creates a new Company.

Success response shape:

```json
{
  "run_id": "7a577bb1-9b60-4e8d-9346-f4f7f7234fd7",
  "status": "completed",
  "started_at": "2026-04-28T12:00:00Z",
  "finished_at": "2026-04-28T12:00:03Z",
  "trigger_source": "http",
  "dry_run": false,
  "no_llm": false,
  "processed": 12,
  "succeeded": 9,
  "failed": 1,
  "skipped": 1,
  "needs_review": 1,
  "items": [
    {
      "entity_type": "company",
      "action": "pull",
      "status": "synced",
      "local_id": "b2c7f700-fd46-444f-a272-7de99fa416f5",
      "external_id": "cmp_123",
      "message": null
    }
  ]
}
```

Common status codes:

- `200 OK`: sync request accepted and run completed synchronously
- `409 Conflict`: another sync is already running
- `422 Unprocessable Entity`: invalid request payload

Example `curl`:

```bash
curl -X POST http://localhost:8000/api/v1/sync \
  -H "Content-Type: application/json" \
  -d '{"no_llm":true,"dry_run":false}'
```

### Local CRUD routes

These routes manage the local database. Any create, update, delete, or deal-contact association change marks the local record as `needs_sync=true`, so the next sync pushes it to the mock CRM.

#### Companies

- `GET /api/v1/companies`
- `POST /api/v1/companies`
- `GET /api/v1/companies/{company_id}`
- `PATCH /api/v1/companies/{company_id}`
- `DELETE /api/v1/companies/{company_id}`

#### Addresses

- `GET /api/v1/addresses`
- `POST /api/v1/addresses`
- `GET /api/v1/addresses/{address_id}`
- `PATCH /api/v1/addresses/{address_id}`
- `DELETE /api/v1/addresses/{address_id}`

#### Contacts

- `GET /api/v1/contacts`
- `POST /api/v1/contacts`
- `GET /api/v1/contacts/{contact_id}`
- `PATCH /api/v1/contacts/{contact_id}`
- `DELETE /api/v1/contacts/{contact_id}`

#### Deals

- `GET /api/v1/deals`
- `POST /api/v1/deals`
- `GET /api/v1/deals/{deal_id}`
- `PATCH /api/v1/deals/{deal_id}`
- `DELETE /api/v1/deals/{deal_id}`
- `POST /api/v1/deals/{deal_id}/contacts/{contact_id}`
- `DELETE /api/v1/deals/{deal_id}/contacts/{contact_id}`

Notes:

- Local resource IDs are UUIDs.
- `GET` list routes use `page` / `limit` pagination and return metadata: `items`, `page`, `limit`, `total`, `pages`, `has_next`, `has_previous`.
- `page` starts at `1`. `limit` defaults to `20` and is capped at `100`.
- `GET` list and read routes accept `include_deleted=true` to surface soft-deleted local records.
- Deal reads include `contact_ids`.
- Address enforces the local `Company 1:1 Address` rule.

### FastAPI docs

These are also available by default:

- `GET /docs`
- `GET /redoc`
- `GET /openapi.json`

## Local commands

```bash
pip install -e ".[dev]"
alembic upgrade head
white-guy-api
white-guy-sync sync --help
pytest
```

## Docker Compose

```bash
docker compose up --build
```

This starts:

- the backend API at `http://localhost:8000`
- PostgreSQL at `localhost:5432`

The backend expects the mock CRM to already be running outside this compose stack.
Both local runs and Docker runs read `APP_EXTERNAL_API_BASE_URL` from `.env`.
The current default is `http://localhost:8001/v1`.
The API runs `alembic upgrade head` before starting.

Optional LLM settings:

```bash
APP_LLM_MODEL_NAME=gpt-5.4-mini
OPENAI_API_KEY=your-key-here
```

To run the sync CLI in the same stack:

```bash
docker compose --profile tools run --rm sync sync --no-llm
```
