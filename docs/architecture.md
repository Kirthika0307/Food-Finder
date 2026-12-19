# Architecture — AI Restaurant Recommendation Service

This document describes how to build the system in [`problemStatement.txt`](./problemStatement.txt): a Zomato-inspired recommender that filters a real restaurant catalog, then uses an LLM to rank and explain the shortlist.

[`problemStatement.md`](./problemStatement.md) is still the earlier “increase text reviews” program write-up and does not match the brief. Treat the `.txt` file as the product spec until that markdown file is rewritten.

## 1. What we are building

A single-user web app that:

1. Loads and cleans the Hugging Face dataset [`ManikaSaini/zomato-restaurant-recommendation`](https://huggingface.co/datasets/ManikaSaini/zomato-restaurant-recommendation).
2. Accepts preferences: location, budget, cuisine, minimum rating, and free-text notes (for example “family-friendly” or “quick service”).
3. Filters and ranks restaurants in application code.
4. Sends only that shortlist to an LLM.
5. Shows a small set of cards: name, cuisine, rating, estimated cost, and an explanation grounded in the catalog.

The LLM does not search the dataset and does not invent restaurants. Retrieval is deterministic. Generation only reorders and explains candidates the filter already returned.

### Dataset facts that shape the design

| Fact | Implication |
| --- | --- |
| About **51,717 rows**, about **574 MB** | Do not load raw rows into the prompt or into the browser. |
| `reviews_list` can be up to ~1.3M characters per row | Drop full review text from the serving catalog. Keep a short snippet only if needed. |
| Same restaurant appears many times (`listed_in(type)`, `listed_in(city)`) | Deduplicate before serving. |
| `rate` is a string such as `4.1/5`, plus non-numeric values | Parse to a float offline. |
| `approx_cost(for two people)` is a string with ~70 distinct values | Parse to an integer offline and map to budget bands. |
| `location` has ~93 localities; sample rows are **Bengaluru** neighbourhoods | Location matching is against neighbourhood / listed city, not a national city index. Delhi will not match unless the catalog is extended. |
| `phone` is personal/business contact data | Never send phone numbers to the LLM or render them by default. |

Columns used:

| Column | Serving use |
| --- | --- |
| `name` | Display and identity |
| `address` | Display; part of the dedupe key |
| `location` | Hard filter |
| `listed_in(city)` | Secondary location match |
| `cuisines` | Hard filter (comma-separated) |
| `rate` | Hard filter and ranking |
| `votes` | Ranking confidence |
| `approx_cost(for two people)` | Budget filter and display |
| `rest_type` | Soft match for “quick service”, cafe, dining |
| `dish_liked` | Soft match and explanation evidence |
| `online_order`, `book_table` | Display flags |
| `listed_in(type)` | Display (Buffet, Cafes, Delivery, …) |
| `url` | Optional outbound link; strip tracking query strings |
| `reviews_list`, `menu_item`, `phone` | Excluded from the default serving record |

## 2. Quality bar

| Requirement | How the architecture meets it |
| --- | --- |
| Recommendations stay inside the dataset | The model receives candidate IDs and must return only those IDs. The API drops unknown IDs. |
| Explanations match the row | The prompt includes the fields the explanation may cite. The UI shows those same fields beside the prose. |
| Fast enough for an interactive form | Filtering runs on an in-memory or SQLite index. The model sees at most ~15 rows, not 50k. |
| Works when the model is down | Return the deterministic top-N with a templated reason and a visible “AI explanation unavailable” state. |
| Cheap to run locally | One Python process. No vector database required for v1. |

## 3. System context

```mermaid
flowchart LR
  User[User] --> UI[Web UI]
  UI --> API[Recommendation API]
  API --> Filter[Filter and rank]
  Filter --> Catalog[(Clean catalog)]
  API --> LLM[LLM provider]
  LLM --> API
  API --> UI
  Pipeline[Offline ingest] --> Catalog
  HF[Hugging Face dataset] --> Pipeline
```

Runtime dependencies:

- The cleaned catalog on local disk.
- An OpenAI-compatible chat API, configured with an environment variable. The app must start and serve deterministic results when the key is missing.

## 4. Logical architecture

Five layers. Each layer may call only the layer below it.

```text
┌─────────────────────────────────────────────┐
│  Interface      form, results, empty states │
├─────────────────────────────────────────────┤
│  Application    one use case: recommend     │
├─────────────────────────────────────────────┤
│  Retrieval      filter, relax, score, cap   │
├─────────────────────────────────────────────┤
│  Generation     prompt, schema, parse, guard│
├─────────────────────────────────────────────┤
│  Catalog        cleaned rows + indexes      │
└─────────────────────────────────────────────┘
         ▲
         │ built by
┌─────────────────────────────────────────────┐
│  Ingest         load, clean, dedupe, write  │
└─────────────────────────────────────────────┘
```

### 4.1 Ingest (offline)

Run once, and again only when the dataset or cleaning rules change. Not on the request path.

Steps:

1. Load the dataset with the Hugging Face `datasets` library (streaming if memory is tight).
2. Normalize text: strip whitespace, fix obvious encoding damage in names where practical, lowercase copies used only for matching.
3. Parse `rate`: take the number before `/`. Drop or null out `NEW`, `-`, and blanks. A null rating fails a minimum-rating filter.
4. Parse cost: remove commas and non-digits. Store `cost_for_two` as an integer.
5. Split `cuisines` and `dish_liked` on commas into lists.
6. Deduplicate on a normalized `(name, address)` key. When duplicates disagree, keep the row with the highest `votes`, then the highest rating.
7. Assign a stable `restaurant_id` (hash of the dedupe key, or a monotonic id stored with the key).
8. Write a serving file that **omits** `reviews_list`, `menu_item`, and `phone`.

Suggested artifact: `data/catalog.parquet` plus `data/catalog_meta.json` (row counts, distinct locations, distinct cuisines, build time).

Budget bands, applied at query time so they can change without a rebuild:

| Band | `cost_for_two` (INR) |
| --- | --- |
| low | under 400 |
| medium | 400–800 |
| high | above 800 |

These cut points match the cost values visible in the dataset (200–900 in the sample). Keep them in one config module.

### 4.2 Catalog (online)

Read-only after ingest. Two acceptable v1 stores:

| Store | When to use it |
| --- | --- |
| **Parquet or JSON loaded into memory** | Simplest. A deduped catalog without reviews should be far smaller than 574 MB and is comfortable for one process. |
| **SQLite** | Prefer this if you want indexed `location` / cuisine filters without holding every string in Python. |

Index or precompute:

- location → restaurant ids (match `location` and `listed_in(city)`, case-insensitive)
- cuisine token → restaurant ids
- numeric `rating` and `cost_for_two` for range filters

Do not put the full 574 MB file in the request path.

### 4.3 Retrieval

Input is a validated preference object:

```text
location: string            required
budget: low | medium | high required
cuisine: string             required
min_rating: float           required, default 3.5, range 0–5
preferences: string         optional, max ~500 chars
```

Pipeline:

1. **Hard filter.** Location token is contained in `location` or `listed_in(city)`. At least one cuisine token matches. `rating >= min_rating`. `cost_for_two` falls in the budget band. Rating and cost must be non-null.
2. **Relax if the hard filter returns fewer than 5 rows.** Relax in this order, one step at a time, and record each step: drop cuisine, then widen budget to the neighbouring band, then lower `min_rating` by 0.5 (floor 0). Stop when there are at least 5 rows or no constraints remain except location. If location itself matches nothing, return an empty result and the list of known locations. Do not ask the LLM to invent a city.
3. **Score.**  
   `score = rating * log(1 + votes) + soft_preference`
   `soft_preference` is a small bonus when `preferences` keywords hit `rest_type`, `dish_liked`, `cuisines`, or `listed_in(type)`. Example map: “quick” → Quick Bites / fast food; “family” → Casual Dining / Buffet. This is a heuristic, not a claim of true family-friendliness.
4. **Cap.** Send the top **15** scored rows to the model. Display at most **5** after the model responds.

Retrieval owns ranking math. The model may reorder only inside this cap.

### 4.4 Generation

Provider-agnostic chat client (OpenAI-compatible HTTP). Configuration via environment:

| Variable | Purpose |
| --- | --- |
| `LLM_BASE_URL` | API root |
| `LLM_API_KEY` | Secret. Never committed. |
| `LLM_MODEL` | Model name |
| `LLM_TIMEOUT_SECONDS` | Fail over to the deterministic list |

Prompt contents:

- System: recommend only from the JSON candidates; copy `restaurant_id` exactly; do not mention restaurants that are absent; if a field is null, do not guess it; write 1–2 sentences per pick; respect any relaxation notes.
- User: the preference object, the relaxation log, and the 15 candidates with id, name, cuisines, rating, votes, cost, location, rest type, liked dishes, online order, book table.

Response shape (JSON only):

```json
{
  "summary": "one sentence",
  "recommendations": [
    {
      "restaurant_id": "…",
      "explanation": "…"
    }
  ]
}
```

Guards:

- Parse JSON. On failure, retry once with a stricter “JSON only” nudge, then fall back.
- Drop ids that were not in the candidate set.
- If the model returns fewer than 1 valid id, fall back.
- Reattach name, cuisine, rating, and cost from the catalog, not from model text.
- Truncate explanations for display.

Temperature should stay low (around 0.2). The task is selection and wording, not open-ended invention.

### 4.5 Application service

One function, `recommend(preferences) -> RecommendationResponse`:

1. Validate input.
2. Call retrieval.
3. If the candidate list is empty, return `status: empty` and filter suggestions (known locations or cuisines).
4. Call generation inside a timeout.
5. Merge model output onto catalog rows.
6. Attach `source: llm` or `source: fallback`, plus the relaxation log so the UI can say “cuisine filter was widened”.

No other use case in v1. No accounts, orders, or saved lists.

### 4.6 Interface

A single page is enough (server-rendered form or a small frontend over a JSON API).

Form fields mirror the brief: location, budget, cuisine, minimum rating, additional preferences.

Each result card shows only:

- Restaurant name
- Cuisine
- Rating (and vote count as secondary text)
- Estimated cost for two
- AI explanation
- Optional: locality, online order, table booking

Empty, loading, and fallback states are part of the contract, not polish added later.

## 5. Process view (one request)

```mermaid
sequenceDiagram
  participant U as User
  participant UI as UI
  participant App as Application
  participant R as Retrieval
  participant C as Catalog
  participant G as Generation

  U->>UI: Submit preferences
  UI->>App: recommend(preferences)
  App->>R: filter and score
  R->>C: read matching rows
  C-->>R: rows
  R-->>App: top 15 plus relaxation log
  alt candidates exist and LLM is configured
    App->>G: prompt with candidates only
    G-->>App: ranked ids plus explanations
    App->>App: keep known ids, join catalog fields
  else no candidates or LLM error
    App->>App: empty result or deterministic fallback
  end
  App-->>UI: response
  UI-->>U: cards or empty state
```

## 6. Deployment view

v1 runs on one machine.

```text
repo/
  docs/                  problem statement and this architecture
  data/                  catalog.parquet, gitignored if large
  src/
    ingest/              dataset load and clean
    catalog/             load and query
    retrieval/           filter, relax, score
    generation/          prompt, client, guards
    app/                 recommend use case and HTTP or UI entry
  tests/
```

Suggested stack, chosen to match a data-and-LLM milestone rather than a large product surface:

| Piece | Choice |
| --- | --- |
| Language | Python 3.11+ |
| Ingest | `datasets`, `pandas` or `pyarrow` |
| API | FastAPI, if you want a separate UI |
| UI | Server page (FastAPI + templates) or Streamlit |
| Catalog | Parquet in memory, SQLite if you outgrow it |
| LLM | Any OpenAI-compatible chat completions endpoint |
| Config | `.env` locally, not committed |

Start the API or UI only after ingest has written the catalog. A missing catalog is a startup error with the command to run ingest, not a runtime surprise inside the LLM call.

### Request and response contract

`POST /recommendations`

```json
{
  "location": "Banashankari",
  "budget": "medium",
  "cuisine": "Italian",
  "min_rating": 4.0,
  "preferences": "quick service"
}
```

```json
{
  "status": "ok",
  "source": "llm",
  "summary": "…",
  "relaxations": [],
  "recommendations": [
    {
      "restaurant_id": "…",
      "name": "…",
      "cuisines": ["Cafe", "Italian"],
      "rating": 4.2,
      "votes": 504,
      "cost_for_two": 550,
      "location": "Banashankari",
      "explanation": "…"
    }
  ]
}
```

`status` is `ok`, `fallback`, or `empty`.

Also expose `GET /meta/locations` and `GET /meta/cuisines` so the form can offer real values from the catalog instead of free-typed cities the dataset does not contain.

## 7. Data flow and what crosses each boundary

| Boundary | Allowed through | Kept back |
| --- | --- | --- |
| Hugging Face → ingest | All source columns | — |
| Ingest → catalog | Clean identity, food, price, rating, location, flags | Raw reviews, menus, phone, duplicate listings |
| Catalog → LLM | Top 15 compact rows | The rest of the catalog, phone, full reviews |
| LLM → UI | Ids and explanation text | Any field the model adds that is not in the catalog |
| UI → user | The six display fields in the brief | Internal scores, raw prompts |

## 8. Cross-cutting concerns

**Secrets.** API key only in the environment. Logs must not print the key or the full prompt at info level.

**Latency.** Budget a few hundred milliseconds for filtering and the provider’s latency for generation. Timeout and fall back rather than hanging the form.

**Cost.** Token use is bounded by the 15-row cap and by omitting reviews. Do not add a second model call for summarization; the same response already includes `summary`.

**Abuse of the form.** Cap `preferences` length. Rate-limit the recommend endpoint if it is exposed beyond localhost. The dataset is public; the cost risk is the LLM, not the catalog.

**Honesty of explanations.** Soft keyword boosts must not be described as verified attributes. The prompt should say that “family-friendly” was inferred from restaurant type and dishes, not from a dedicated label.

**Tests.**

| Test | Assert |
| --- | --- |
| Rating and cost parsers | `4.1/5` → 4.1; `800` and `1,200` parse; `NEW` → null |
| Dedupe | Same name and address collapse to one id |
| Filter | Cuisine, budget, and rating each exclude known fixtures |
| Relaxation | An impossible cuisine still returns rows and records the step |
| Generation guard | An unknown `restaurant_id` is discarded |
| Fallback | A mocked LLM timeout still returns catalog-backed rows |

## 9. Explicit non-goals for v1

- User accounts, order history, or personalization across sessions
- Live Zomato crawling or a private Zomato API
- Training or fine-tuning a model
- Vector search over full review text (the review field is large and noisy; add embeddings later only on `dish_liked` + `cuisines` + `rest_type` if keyword soft-match is too weak)
- Maps, delivery checkout, table booking transactions
- Multi-city coverage beyond what this dataset contains

## 10. Build order

1. Ingest a sample, then the full dataset; confirm deduped row count and location list.
2. Retrieval with a fixture query (`Banashankari`, medium, Italian, rating ≥ 4) and a no-hit query.
3. API or UI that returns the deterministic top 5 with templated explanations.
4. LLM call, JSON guard, and fallback.
5. Empty and relaxation copy on the results page.

Step 3 is a usable product. Step 4 adds the required AI explanations without making the catalog depend on the model.
