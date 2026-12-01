# Review Insights (Zesto)

Dashboard for a product manager to see **what customers talk about, how they feel, and the reviews behind each number**. React + Django REST + PostgreSQL, started with Docker Compose.

## Run
```bash
cp .env.example .env        # set ONE key: GEMINI_API_KEY / GROQ_API_KEY / OPENAI_API_KEY / ANTHROPIC_API_KEY (optional LLM_MODEL)
docker compose up --build   # UI http://localhost:3000   API http://localhost:8000/api/health
```
Differences from the starter: no extra Python/JS dependencies (the LLM client is plain `urllib`, provider chosen by whichever key is set); the "Import CSV" button in the UI calls `POST /api/import`. Without a key the app starts and the UI says so. Tests: `docker compose exec backend python manage.py test reviews`.

## Product
- **User / decision:** Priya (PM) decides what to fix next: which themes drive negative sentiment, and is it getting worse.
- **Chosen feature: "What changed"**: negative mentions per theme, latest month vs. previous month. A PM acts on *change*, not on totals, and it comes from dates we already store, so it is cheap and exact (computed in SQL/Python, not by the LLM).
- **Left out on purpose:** `/api/ask` bonus, auth, per-review manual relabelling, charts library, keyword fallback when there is no key.

## Architecture
- **Models:** `Review` (one CSV row) · `Theme` → `SubTheme` · `ReviewTheme` (review × sub-theme × sentiment; one review can have many rows) · `AnalysisRun` (status/progress of the background job).
- **Endpoints:** `POST /api/import` (parse + validate CSV, insert, start analysis, returns 202) · `GET /api/export/labels.csv` (202 while running, 503 on failure/no key, 200 CSV when done; reviews with no label are written as `NONE`) · `GET /api/status` · `GET /api/themes` · `GET /api/reviews?theme_id|sub_theme_id` · `GET /api/trend`. Dashboard endpoints share filters `city, platform, rating, month`.
- **Theme finding runs in a background thread** started by the import (so the request returns at once and the export can poll). Two LLM passes: (A) *discover* a taxonomy from a sample of reviews, so new topics get found and named, nothing is hard-coded; (B) *tag* every review in batches of 15 against that taxonomy (multi-label + sentiment; the model may add new themes). Retries with backoff for rate limits; failures are stored on `AnalysisRun` and shown in the UI. A thread is enough for ≤1,000 rows; with more time I'd use a queue (Celery/RQ) so jobs survive restarts.

## How well it works
_Not filled in yet: run it with your key, then paste the real output:_
```bash
curl -s localhost:8000/api/export/labels.csv > my_labels.csv && python3 check_labels.py my_labels.csv
```
Theme F1: **TODO** · Sentiment accuracy: **TODO**. Two wrong cases: **TODO** (write 2 real examples from the output).

## AI tools
**TODO: list honestly.** (e.g. "Claude: scaffolded backend/frontend code, which I then read and tested.")

## Next (with another day)
Task queue instead of a thread; embeddings + clustering to merge near-duplicate themes; evaluate prompts on `labels.csv` per theme; `/api/ask` with answers computed from SQL; pagination on reviews.
