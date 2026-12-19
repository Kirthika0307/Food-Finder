# Implementation Plan — AI Restaurant Recommendation Service

Phase-wise plan for building the system in [`architecture.md`](./architecture.md).

The buildable brief is [`problemStatement.txt`](./problemStatement.txt): take location, budget, cuisine, minimum rating, and free-text preferences; filter the Hugging Face Zomato dataset; ask an LLM to rank and explain a shortlist; show name, cuisine, rating, cost, and an explanation.

[`problemStatement.md`](./problemStatement.md) still describes an older “increase text reviews” program and is not the spec for these phases. Do not implement accounts, review submission, incentives, or a reviews funnel.

## Decisions this plan locks

| Decision | Choice |
| --- | --- |
| Runtime | Python 3.11+, one process |
| Serving | FastAPI plus server-rendered pages, so the form and the JSON contract live together |
| Catalog | Parquet written by ingest, loaded into memory at startup |
| LLM | Groq’s OpenAI-compatible chat API at `https://api.groq.com/openai/v1`. Phase 4 uses `openai/gpt-oss-120b`. `llama-3.3-70b-versatile` is decommissioned and is not used. Set `LLM_MODEL` to `qwen/qwen3.6-27b` only to choose the other allowed model. The app must run with no key. |
| Candidate cap | 15 rows to the model, 5 cards on screen |
| City coverage | Bengaluru localities in this dataset only |

## Definition of done

A person can open the app, submit Banashankari / medium / Italian / rating 4 / “quick service”, and see up to five catalog-backed cards. With an API key, explanations come from the model and every restaurant id exists in the candidate set. Without a key, or when the model times out, the same page shows the deterministic top results and says the AI explanation is unavailable. An unknown location returns an empty state and real location names from the catalog.

## Phase 0 — Scaffold

**Outcome:** the repo can install, test, and boot before any dataset work.

**Tasks**

1. Add `requirements.txt` with FastAPI, Uvicorn, Jinja2, `datasets`, `pyarrow`, `pandas`, `httpx`, and `pytest`.
2. Create the package layout from the architecture:

```text
src/ingest/
src/catalog/
src/retrieval/
src/generation/
src/app/
tests/
data/                  gitignored catalog output
```

3. Add `.env.example` with `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, and `LLM_TIMEOUT_SECONDS`. Add `.gitignore` entries for `.env`, `data/`, and `__pycache__/`.
4. Add a config module that reads those variables and the budget bands (low &lt; 400, medium 400–800, high &gt; 800 INR for two).
5. Add a health route so startup can be checked before the catalog exists.

**Exit criteria**

- `pytest` runs (even if the suite is empty).
- The server starts and `GET /health` returns ok.
- No API key is required for this phase.

## Phase 1 — Ingest and catalog

**Maps to:** Data Ingestion in the brief.

**Outcome:** a cleaned, deduped catalog on disk and a read-only loader. Full review text and phone numbers never enter the serving file.

**Tasks**

1. Implement parsers.
   - `rate`: `4.1/5` → `4.1`. `NEW`, `-`, and blanks → null.
   - `approx_cost(for two people)`: strip commas and non-digits. `800` and `1,200` → integers. Unparseable → null.
2. Normalize name, address, location, and cuisine text. Split `cuisines` and `dish_liked` on commas.
3. Deduplicate on normalized `(name, address)`. Keep the row with the highest `votes`, then the highest rating.
4. Assign a stable `restaurant_id` from that key.
5. Write `data/catalog.parquet` and `data/catalog_meta.json` (row count before and after dedupe, distinct locations, distinct cuisines, build time).
6. Omit `reviews_list`, `menu_item`, and `phone` from the serving file.
7. Load the catalog at process start. If the file is missing, fail with the ingest command, not during a later LLM call.
8. Build in-memory indexes: location and listed city → ids, cuisine token → ids.

**Dataset source:** [`ManikaSaini/zomato-restaurant-recommendation`](https://huggingface.co/datasets/ManikaSaini/zomato-restaurant-recommendation) (~51,717 rows, ~574 MB). Run ingest on a small slice first, then the full set.

**Exit criteria**

- A sample ingest and a full ingest both finish and print before/after row counts.
- `catalog_meta.json` lists Bengaluru localities such as Banashankari. It does not list Delhi as a location.
- A row lookup returns name, cuisines, rating, votes, cost, location, rest type, liked dishes, online order, and book table.
- Phone and raw reviews are absent from the parquet schema.

**Tests**

- Rating and cost parsers, including `NEW` and comma-formatted cost.
- Two fixture rows with the same name and address collapse to one id, keeping the higher vote count.

## Phase 2 — Retrieval

**Maps to:** Integration Layer in the brief (filter and prepare). The model is not called in this phase.

**Outcome:** a function that turns preferences into at most 15 scored candidates plus a relaxation log.

**Input**

```text
location: string
budget: low | medium | high
cuisine: string
min_rating: float, default 3.5, range 0–5
preferences: string, optional, max ~500 characters
```

**Tasks**

1. Validate and reject over-long preference text.
2. Hard-filter: location token contained in `location` or `listed_in(city)`; at least one cuisine token matches; `rating >= min_rating`; `cost_for_two` inside the budget band; null rating or cost excluded.
3. If fewer than 5 rows remain, relax one step at a time and record it: drop cuisine, then widen budget to the neighbouring band, then lower `min_rating` by 0.5 down to 0. Stop at 5 rows or when only location is left.
4. If the location matches nothing, return no candidates and the known location list. Do not relax location.
5. Score `rating * log(1 + votes)` plus a small bonus when preference keywords hit `rest_type`, `dish_liked`, `cuisines`, or `listed_in(type)`. Map “quick” toward Quick Bites / fast food and “family” toward Casual Dining / Buffet. This bonus is a heuristic.
6. Return the top 15.

**Exit criteria**

- Query `Banashankari`, medium, Italian, minimum rating 4 returns only rows that satisfy the hard filter, ordered by score, length ≤ 15.
- An impossible cuisine still returns rows and names the relaxation step.
- `Delhi` returns an empty candidate list and does not invent restaurants.

**Tests**

- Cuisine, budget, and rating each exclude a known fixture.
- Relaxation records the dropped constraint.
- Preference text longer than the cap is rejected.

## Phase 3 — Deterministic product

**Maps to:** User Input and Output Display, with templated explanations standing in for the LLM.

**Outcome:** a usable app. Submitting the form shows up to five catalog-backed cards. This phase is shippable before any model is configured.

**Tasks**

1. Add `recommend(preferences)`:
   - Validate.
   - Call retrieval.
   - If there are no candidates, return `status: empty` plus known locations.
   - Otherwise take the top 5, set `source: fallback`, and fill `explanation` from a template that cites cuisine, rating, cost, and location from the catalog.
   - Set `summary` from those same fields.
2. Add `POST /recommendations` using the request and response JSON in the architecture. `status` is `ok`, `fallback`, or `empty`. For this phase every successful hit is `fallback`.
3. Add `GET /meta/locations` and `GET /meta/cuisines` from catalog metadata.
4. Add one page:
   - Form: location, budget, cuisine, minimum rating, additional preferences.
   - Prefer `<select>` options populated from `/meta` so users pick real localities and cuisines.
   - Cards: restaurant name, cuisine, rating, estimated cost for two, explanation.
   - Secondary text allowed: vote count, locality, online order, table booking.
5. Loading is the normal form POST. Show a clear empty state when status is `empty`.

**Exit criteria**

- The Banashankari / medium / Italian / 4.0 query renders cards whose name, cuisine, rating, and cost match the catalog, not handwritten examples.
- The page never shows phone numbers or review dumps.
- `POST /recommendations` matches the documented JSON shape.

**Tests**

- API test: fixture query returns `fallback` and ids that exist in the candidate set.
- API test: unknown location returns `empty`.

## Phase 4 — LLM ranking and explanations

**Maps to:** Recommendation Engine. Rank, explain, and summarize in one call.

**Outcome:** with a Groq key, the page shows model prose grounded in the shortlist. Without a key, Phase 3 behavior is unchanged.

**Provider**

| Setting | Value |
| --- | --- |
| API | `POST {LLM_BASE_URL}/chat/completions` |
| `LLM_BASE_URL` | `https://api.groq.com/openai/v1` |
| `LLM_MODEL` | `openai/gpt-oss-120b`. A missing model uses this id. `llama-3.3-70b-versatile` is decommissioned; if it is still configured, the client calls `openai/gpt-oss-120b` instead. `qwen/qwen3.6-27b` is the other model this phase accepts. |
| Auth | `Authorization: Bearer LLM_API_KEY`. A blank key skips the network. |
| Sampling | Temperature about 0.2. Ask Groq for a JSON object. |
| Reasoning | `openai/gpt-oss-120b` uses `reasoning_effort: low`. `qwen/qwen3.6-27b` uses `reasoning_effort: none` so the JSON is the message content, not a hidden trace. |

Groq scheduled `qwen/qwen3.6-27b` to shut down on 14 September 2026. If that id is rejected, set `LLM_MODEL` to its successor `qwen/qwen3.8-27b` or stay on `openai/gpt-oss-120b`.

**Tasks**

1. Add a Groq chat client using `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, and `LLM_TIMEOUT_SECONDS`. `.env.example` points at Groq and `openai/gpt-oss-120b`.
2. Build one prompt:
   - System: recommend only from the given JSON; copy `restaurant_id` exactly; do not mention missing restaurants; do not guess null fields; 1–2 sentences per pick; mention relaxations when present; treat keyword matches such as “family-friendly” as inferences from type and dishes, not as verified labels.
   - User: preferences, relaxation log, and the 15 compact candidates (id, name, cuisines, rating, votes, cost, location, rest type, liked dishes, online order, book table).
3. Require this JSON and nothing else:

```json
{
  "summary": "one sentence",
  "recommendations": [
    { "restaurant_id": "…", "explanation": "…" }
  ]
}
```

4. Parse the response. On invalid JSON, retry once with a stricter JSON-only nudge, then fall back.
5. Drop any id that was not in the 15. If no valid id remains, fall back.
6. Join name, cuisine, rating, and cost from the catalog. Ignore any extra fields the model adds.
7. Truncate explanations for display. Temperature about 0.2.
8. Set `source: llm` only when at least one guarded id is used. Otherwise `source: fallback`.
9. Do not add a second model call for the summary. Do not log the API key or the full prompt at info level.

**Exit criteria**

- A live call returns ids that all belong to the retrieval shortlist, and the card facts still come from the catalog.
- Timeout, HTTP error, malformed JSON, and an unknown id all produce `fallback` cards rather than an error page.
- Starting the app with no key still serves Phase 3 results.

**Tests**

- A mocked response that includes one unknown id drops that id and keeps the known one.
- A mocked timeout returns catalog-backed rows with `source: fallback`.

## Phase 5 — Result states and guardrails

**Outcome:** the page explains what the system did, and the public contract stays inside the architecture limits.

**Tasks**

1. When `relaxations` is non-empty, show which constraint was widened (cuisine dropped, budget widened, or minimum rating lowered).
2. When `source` is `fallback`, show that the AI explanation is unavailable and the list is the deterministic ranking.
3. When `status` is `empty`, show that the location is not in the catalog and list example localities from meta.
4. Cap `preferences` at the same limit as retrieval. If the recommend route is bound beyond localhost, add a simple rate limit. The cost risk is the LLM call.
5. Confirm the UI shows only the brief’s fields plus the small set of secondary facts already allowed. Internal scores and raw prompts stay off the page.

**Exit criteria**

- Three manual checks pass: a normal hit, a relaxed hit (impossible cuisine), and an empty location.
- Fallback copy is visible when the key is removed.
- Relaxation copy is visible when cuisine was dropped.

## Phase 6 — Verification

**Outcome:** the definition of done is checked against a running app, not only unit tests.

**Tasks**

1. Run the full automated test list from the architecture:

| Test | Assert |
| --- | --- |
| Rating and cost parsers | `4.1/5` → 4.1; `800` and `1,200` parse; `NEW` → null |
| Dedupe | Same name and address collapse to one id |
| Filter | Cuisine, budget, and rating each exclude known fixtures |
| Relaxation | An impossible cuisine still returns rows and records the step |
| Generation guard | An unknown `restaurant_id` is discarded |
| Fallback | A mocked LLM timeout still returns catalog-backed rows |

2. Run ingest if `data/catalog.parquet` is missing, then start the app.
3. Exercise the form end to end:
   - Banashankari, medium, Italian, minimum rating 4, preferences “quick service”.
   - A cuisine that matches nothing in that locality, and confirm the relaxation note.
   - A location that is not in the meta list, and confirm the empty state.
   - One run with a key and one run without, and confirm `source` changes while restaurant facts do not.
4. Confirm response time for filtering stays interactive (hundreds of milliseconds plus provider latency) and that a hung provider hits the timeout.

**Exit criteria**

- Automated tests pass.
- The four form checks above match the definition of done.
- No phase has added accounts, live crawling, fine-tuning, vector search, maps, checkout, or booking.

## Suggested sequence

| Phase | Depends on | Produces a usable demo? |
| --- | --- | --- |
| 0 Scaffold | — | Server boots |
| 1 Ingest and catalog | 0 | Catalog file exists |
| 2 Retrieval | 1 | Filter results in tests |
| 3 Deterministic product | 2 | Yes, templated explanations |
| 4 LLM | 3 | Yes, model explanations with fallback |
| 5 Result states | 4 | Yes, honest empty and relaxed states |
| 6 Verification | 5 | Release check |

Stop after Phase 3 if you need a demo before an API key is available. Phase 4 is what satisfies the brief’s requirement that an LLM rank and explain the results.
