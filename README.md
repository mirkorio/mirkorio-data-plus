# Mirkorio Data +

Mirkorio Data + turns one business question and one spreadsheet into a reviewed, explainable analysis with charts, Gemini-generated recommendations, follow-up questions, and a PDF report.

## Current MVP

- Public hosted app with no login, account, database, or analysis history.
- CSV and XLSX uploads (maximum 100 MB, 50,000 rows, 100 columns; XLSX analysis uses the first worksheet).
- Dataset profiling, data quality score, a paginated full view of the analyzed worksheet, and user-approved duplicate/missing-value cleaning.
- A Power BI-inspired results dashboard with date/category filters, selectable visible measures and charts, selectable chart presentations, resizable/reorderable tiles, business-aware metrics, date trends, grouped findings, Gemini insights/chat, and professional PDF snapshots.
- Persistent System/Light/Dark themes with accent choices in the header Settings menu, month-name date labels, calculation explanations/formulas, and a paginated worksheet viewer on the results dashboard.
- PDF snapshots include the active dashboard filters and visible dashboard visuals; chart values are printed beside the visual or in a readable table, and all report calculations are recomputed server-side.
- Uploads and analysis sessions are held in the analytics service's memory and expire after 60 minutes of inactivity. Restarting the service clears them. Deploy a single analytics-service replica because sessions are in-process.

## Guides

- [Architecture and build process](docs/ARCHITECTURE.md)
- [Screenshot-based user guide](docs/USER_GUIDE.md), illustrated with the provided 5,000-row workbook; the optional [synthetic sales CSV](docs/sample-data/synthetic-sales.csv) is a safe practice file.

## Important privacy note

The deployed app is public by design: anyone can use it. Do not upload sensitive, personal, confidential, or regulated data. The analytics service temporarily holds the uploaded dataset in memory. The full-data viewer returns only the requested worksheet page to your browser. Gemini receives the objective and bounded computed aggregates (which can include category labels), not full rows. Gemini credentials remain on the analytics service and must never be added to the frontend.

This MVP's in-process limits are basic abuse controls, not a substitute for an edge/WAF quota or private access control. Add a hosting-layer rate limit before promoting the public URL widely.

## Local development

Prerequisites: Node.js 20.9+, Python 3.12+ (Python 3.14 works locally), and a Gemini API key for AI features.

1. In development, the web app defaults to the analytics API at `http://localhost:8000`. Only if you need to override it, create `.env.local` in the project root and set `NEXT_PUBLIC_ANALYTICS_API_URL`.
2. For AI features, copy `services/analytics/.env.example` to `services/analytics/.env` and set `GEMINI_API_KEY`. Gemini is optional; the computed analysis remains available without it.
3. Create and install the analytics environment once:

   ```powershell
   cd services/analytics
   py -3.14 -m venv --copies .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   cd ../..
   npm install
   ```

4. Start both services from the project root:

   ```powershell
   npm run dev
   ```

   The command waits for FastAPI health on port 8000 before starting Next.js. Press Ctrl+C to stop both services. If port 3000 is already occupied, Next.js will choose the next available port.

5. Open the URL printed by Next.js (usually <http://localhost:3000>).

`npm run dev:all` is an alias for the same combined startup. For debugging services separately, run `uvicorn app.main:app --env-file .env --reload --port 8000` from `services/analytics` and `npm run dev:web` from the project root. Gemini errors are reported in the app; the computed non-AI analysis remains available if Gemini is unconfigured or unavailable.

## Tests and checks

From `services/analytics` with the virtual environment active:

```powershell
python -m pytest
```

From the project root:

```powershell
npm run lint
npx tsc --noEmit
npm run build
```

## Deployment

- Deploy the Next.js project root to Vercel. Set `NEXT_PUBLIC_ANALYTICS_API_URL` to the public Railway API URL; production builds do not fall back to `localhost`.
- Deploy `services/analytics` as a Railway service using its Dockerfile. Set `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL`, and `ANALYTICS_ALLOWED_ORIGINS` (the exact Vercel origin, plus local origin only when needed). Use model IDs available to the key and compatible with `generateContent` (defaults: `gemini-3.8-flash` and `gemini-3.5-flash-lite`; do not include a `models/` prefix). On a timeout, rate limit, model 404, or upstream 5xx, the API tries the fallback model; each attempt is capped at 20 seconds (about 40 seconds total). A 503 after both attempts usually indicates shared account quota or provider availability.
- Keep one analytics-service replica while sessions are in memory. Set an upstream rate limit and verify the configured origins and environment variables before sharing the public URL.

No Supabase project or account setup is required for this MVP. Persistent history, user accounts, and multi-user data separation are intentionally deferred.
