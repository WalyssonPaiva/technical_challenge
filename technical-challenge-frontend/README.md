# Technical Challenge Frontend

Minimal Next.js frontend for the sync backend in `technical_challenge`.

## Env

Create `.env.local` from the example:

```bash
cp .env.example .env.local
```

Variables:

- `LOCAL_API_BASE_URL`
  Backend base URL for the local API. Use the `/api/v1` prefix.
- `MOCK_API_BASE_URL`
  Mock CRM base URL. Use the `/v1` prefix.
- `MOCK_API_BEARER_TOKEN`
  Bearer token used by the server-side proxy for the mock CRM.

## Run

```bash
npm install
npm run dev
```

Open `http://localhost:3000`.

## What it does

- Left panel manages the local backend records.
- Right panel manages mock CRM records.
- Each panel can switch between Companies, Addresses, Contacts, and Deals.
- The form changes with the selected entity and uses the current request body fields.
- `Sync now` triggers the backend sync route and refreshes both panels.

## Notes

- Mock CRM auth stays server-side through the Next route proxy.
- Local API calls also go through a small proxy so the browser does not depend on CORS setup.
- Local API pagination uses page/limit.
- Mock CRM pagination uses its cursor response shape.

