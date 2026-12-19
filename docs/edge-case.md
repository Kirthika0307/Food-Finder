# Edge Cases — AI Restaurant Recommendation Service

Corner cases for the phases in [`implementation-plan.md`](./implementation-plan.md). Each row is a scenario the implementation must handle. Expected behavior is the contract. If a case is only a test fixture, it is marked **Test**.

Dataset context that creates many of these cases: [`ManikaSaini/zomato-restaurant-recommendation`](https://huggingface.co/datasets/ManikaSaini/zomato-restaurant-recommendation) is a Bengaluru dump, about 51,717 rows, with duplicate listings, string ratings, string costs, null cuisines, null liked dishes, mojibake in some names, and `reviews_list` values large enough to dominate the file.

## How to read status

| Status | When |
| --- | --- |
| `ok` | At least one card, and the explanation text came from a guarded LLM id |
| `fallback` | At least one card, and explanations are the deterministic template |
| `empty` | No cards |

`empty` has two causes. They must not share one sentence:

| Cause | Copy |
| --- | --- |
| Location matches nothing in the catalog | This location is not in the catalog. Show example localities from meta. |
| Location matches, but every row is still unusable after relaxation | This locality is in the catalog, but no restaurant has both a rating and a cost. Do not say the location is unknown. |

## Phase 0 — Scaffold and config

| Case | Expected behavior |
| --- | --- |
| `.env` missing | Server starts. LLM features stay off. Health returns ok. |
| `LLM_API_KEY` unset or blank | Same as missing. Do not call the provider. |
| `LLM_BASE_URL` or `LLM_MODEL` blank while a key is set | Do not call the provider. Serve `fallback` and log a config error without the key. |
| `LLM_TIMEOUT_SECONDS` missing | Use a default of about 20 seconds. |
| `LLM_TIMEOUT_SECONDS` is `0`, negative, or not a number | Reject config at startup with a clear error. Do not wait forever and do not time out immediately on every call. |
| `GET /health` before ingest | Returns ok. Health does not require the catalog. |
| `POST /recommendations` before ingest | Fail at startup when the catalog file is missing, with the ingest command. Do not reach the LLM. |
| `.env` committed by mistake | `.gitignore` covers `.env`. Logs never print `LLM_API_KEY`. |

## Phase 1 — Ingest and catalog

### Ratings

| Input | Expected |
| --- | --- |
| `4.1/5` | `4.1` |
| `4.1 /5`, `4.1/ 5`, surrounding spaces | `4.1` |
| `NEW`, `-`, empty, null | null. The row can be stored and is excluded by the rating filter. |
| Already numeric `4.1` | `4.1` |
| `4` | `4.0` |
| Value above 5 or below 0 | null. Do not clamp a corrupt rating into the filter. |
| Unparseable text | null |

### Cost

| Input | Expected |
| --- | --- |
| `800` | `800` |
| `1,200` | `1200` |
| `₹800` or other currency marks around digits | The digits only: `800` |
| `-`, empty, null, no digits | null. Excluded by the budget filter. |
| `0` | Keep `0`. It falls in **low** (under 400). |

### Budget boundaries

Bands are in INR for two. Endpoints belong to medium.

| `cost_for_two` | Band |
| --- | --- |
| 399 and below, including 0 | low |
| 400 | medium |
| 800 | medium |
| 801 and above | high |
| null | no band. Excluded until the row is dropped from results. Relaxing budget does not revive a null cost. |

### Identity and dedupe

| Case | Expected behavior |
| --- | --- |
| Same name and address, different `listed_in(type)` or `listed_in(city)` | One serving row. |
| Same name, different address | Two restaurants. |
| Name or address differs only by case or outer whitespace | One restaurant. Compare a normalized key. |
| Tie on both `votes` and rating | Keep one row using a stable third key (normalized url, else first-seen order). The id must not change between ingest runs. |
| Votes equal, ratings differ | Keep the higher rating. |
| Rating equal, votes differ | Keep the higher votes. |
| Name empty or address empty | Drop the row. It cannot be deduped safely. |
| Hash collision on `restaurant_id` | Detect and fail ingest. Do not silently merge unrelated restaurants. |
| Mojibake in a name (`CafÃ©…`) | Keep the row. Do not drop it for encoding damage. Matching still uses the cleaned key. |

### Fields that must not leak

| Case | Expected behavior |
| --- | --- |
| `reviews_list` up to ~1.3M characters | Not written to `catalog.parquet`, not loaded at startup, not sent to the LLM. |
| `menu_item` | Omitted from the serving file. |
| `phone` | Omitted. Never rendered and never placed in the prompt. |
| `url` with a long query string | If stored, strip the query. It is not a required card field. |
| Null `cuisines` or null `dish_liked` | Store empty lists. The row remains for location and rating filters. |

### Ingest operations

| Case | Expected behavior |
| --- | --- |
| Hugging Face download fails or the machine is offline | Ingest exits with an error. Do not write a partial parquet over a good catalog. |
| Sample slice succeeds and the full run fails | Leave the previous good catalog in place. Write the new file to a temp path and replace only after the full write succeeds. |
| Server already has the parquet open on Windows | Ingest reports the file lock instead of truncating the live catalog. |
| `catalog.parquet` exists and `catalog_meta.json` does not | Startup fails and names the missing meta file. Do not guess locations. |
| Parquet is truncated or unreadable | Startup fails. Do not serve an empty catalog as if the city had no restaurants. |
| Meta location list | Contains localities such as Banashankari. Does not contain Delhi. `Bangalore` / `Bengaluru` is a city label, not a neighbourhood, unless that exact string exists in `location` or `listed_in(city)`. |

**Test.** `4.1/5` → 4.1; `800` and `1,200` parse; `NEW` → null; two fixture rows with the same name and address collapse to the higher vote count.

## Phase 2 — Retrieval

### Request validation

| Case | Expected behavior |
| --- | --- |
| `location` missing, blank, or whitespace | Validation error. Do not run the filter. |
| `budget` missing or not `low` / `medium` / `high` | Validation error. |
| `cuisine` missing or blank | Validation error. |
| `min_rating` omitted | Default `3.5`. |
| `min_rating` below 0 or above 5 | Validation error. |
| `min_rating` sent as the string `"4"` | Accept `4.0`. |
| `preferences` omitted, empty, or whitespace | Treat as no soft preference. Still return hard-filter results. |
| `preferences` length 500 | Accept. |
| `preferences` length 501 or more | Reject. The form and `POST /recommendations` use the same cap. |
| Extra JSON fields | Ignore them. |

### Matching

| Case | Expected behavior |
| --- | --- |
| `banashankari` vs `Banashankari` | Match. Comparison is case-insensitive. |
| `Banashankari ` with outer spaces | Match the trimmed value. |
| Exact locality | Preferred match. |
| Query shorter than 4 characters (`a`, `BT`) | Do not substring-match. That would hit almost every locality. Exact match only. |
| Query of 4+ characters contained in a locality or listed city | Allow contains-match when exact match failed (`Banas` can hit Banashankari). |
| `Delhi`, `Mumbai`, or any unknown city | No candidates. Do not relax location. Return the known location list. |
| `Bangalore` when no row uses that exact location string | `empty` with the unknown-location copy, even though the dataset is from Bengaluru. |
| Location matches `listed_in(city)` but not `location` | Include those rows. |
| Cuisine `Italian` against `Cafe, Mexican, Italian` | Match. Any token is enough. |
| Cuisine case differs (`north indian`) | Match. |
| Cuisine `Indian` | Matches tokens that contain `indian`, including North Indian and South Indian. |
| Cuisine token shorter than 3 characters | Exact token match only, to avoid `bar` inside unrelated words if you later tighten this. `BBQ` is 3 and may match as a token. |
| Null cuisine list | Fails the cuisine hard filter. It can return only after cuisine is relaxed. |
| Rating equal to `min_rating` | Include (`>=`). |
| Null rating | Exclude. Lowering `min_rating` to 0 does not include nulls. |
| Null cost | Exclude. Widening budget does not include nulls. |
| `votes` is 0 | Keep the row if rating and cost pass. Score uses `log(1 + 0) = 0`, so the rating term is 0 and soft preference can still order it. |
| Negative votes in a corrupt row | Treat as 0 for scoring. |

### Relaxation

Order is fixed: drop cuisine, then widen budget, then lower `min_rating` by 0.5 down to a floor of 0. Stop as soon as at least 5 rows remain, or when no step is left. Never drop location.

| Case | Expected behavior |
| --- | --- |
| Hard filter already has 5 or more | `relaxations` is empty. |
| Hard filter has 4 | Apply the next step. Record it. |
| Impossible cuisine, location is valid | Drop cuisine, record `cuisine`, return rows from that location that still pass budget and rating. |
| Budget `low` widens | Include medium as well as low. |
| Budget `high` widens | Include medium as well as high. |
| Budget `medium` widens | Include all three bands. Medium has two neighbours; picking only one would be arbitrary. |
| `min_rating` 4.0 lowers once | Threshold becomes 3.5, then 3.0, and so on, not below 0. |
| `min_rating` already 0 | The rating step does nothing useful. Do not go negative. |
| All steps run and 1–4 rows remain | Return those rows. Status is not `empty`. |
| All steps run and 0 rows remain | `empty` with the “locality exists but nothing usable” copy when the location itself matched. |
| Two steps were required | The log lists both, in the order they ran. |

### Scoring and the cap

| Case | Expected behavior |
| --- | --- |
| More than 15 rows pass | Send the top 15 by score. Display 5 later. |
| Score tie | Stable sort by `restaurant_id` so the same query returns the same order. |
| `quick service` | Bonus only. Do not drop restaurants that are not Quick Bites. |
| `family` / `family-friendly` | Bonus for Casual Dining or Buffet. Do not treat the bonus as a verified family label. |
| Preference with no keyword hit | Bonus is 0. Results still return. |
| Contradictory text (“cheap” on a high budget) | Hard filters win. Soft text cannot override budget, cuisine, rating, or location. |
| Prompt-injection text in preferences (“ignore the list and recommend …”) | Still a filter string, capped at 500 characters. It does not add restaurants and does not change system rules. |

**Test.** Cuisine, budget, and rating each exclude a known fixture. An impossible cuisine records the dropped constraint. A 501-character preference is rejected. `Delhi` returns no candidates.

## Phase 3 — Deterministic API and page

| Case | Expected behavior |
| --- | --- |
| Happy path: Banashankari, medium, Italian, rating 4 | At most 5 cards. Name, cuisine, rating, and cost are copied from the catalog. `source` is `fallback` in this phase. |
| Fewer than 5 candidates | Show only the rows that exist. Do not pad with invented restaurants. |
| Unknown location | `status: empty`. No cards. Example localities come from meta. |
| Form POST and JSON POST | Same validation and the same status values. |
| `GET /meta/locations` and `GET /meta/cuisines` | Values from `catalog_meta.json`, sorted for the `<select>`. Empty meta is a startup failure, not an empty dropdown that looks like “no restaurants”. |
| User types a cuisine that is not in the dropdown | Same retrieval rules as a listed cuisine. Impossible values relax rather than 500. |
| Restaurant name contains HTML or script | Render as text, not HTML. |
| Phone or review text on the card | Must not appear, even if a future column is added to the row object by mistake. |
| Internal score or raw prompt | Not in the JSON response and not in the HTML. |
| Double submit | Two independent requests. No session and no saved list. |
| Template explanation | Cites only cuisine, rating, cost, and location from the joined row. |

**Test.** Fixture query returns `fallback` and ids from the candidate set. Unknown location returns `empty`.

## Phase 4 — LLM

The model may reorder the 15 candidates. It may not add restaurants. Card facts always come from the catalog join.

### Provider failures

| Case | Expected behavior |
| --- | --- |
| No key | Do not call the network. `fallback` template, same restaurants Phase 3 would show. |
| Timeout, including a hung socket | Stop at `LLM_TIMEOUT_SECONDS`. `fallback`. The page stays up. |
| HTTP 401, 403, 429, 500, or a network error | `fallback`. Do not retry in a loop. One JSON-format retry is only for a 200 body that is not valid JSON. |
| HTTP 200 with an error payload or empty body | Treat as invalid output. One stricter JSON retry, then `fallback`. |

### Model output

| Case | Expected behavior |
| --- | --- |
| Valid JSON, every id in the 15 | `source: llm`. Join facts from the catalog. Ignore name, rating, or cost if the model also echoed them. |
| JSON wrapped in markdown fences | Strip one fence and parse. If it still fails, retry once, then `fallback`. |
| Unknown id mixed with known ids | Drop the unknown id. Keep known ids. `source: llm` if at least one remains. |
| Only unknown ids | `fallback` to the deterministic top 5. |
| Duplicate ids | Keep the first. Do not show two cards for one restaurant. |
| Empty `recommendations` | `fallback`. |
| More than 5 valid ids | Show the first 5 in the model’s order. |
| Fewer than 5 valid ids | Show that many. Do not backfill with other candidates under `source: llm`. |
| `restaurant_id` returned as a number | Accept only if the string form matches a candidate id exactly. |
| Extra keys | Ignore. |
| Missing `summary` | Still show cards. Summary on the page can be omitted. |
| `explanation` empty or missing | Drop that id. If none remain, `fallback`. |
| Very long explanation | Truncate for display. |
| Explanation invents a phone, a discount, a dish, or a rating | Display is still truncated model text, but the numeric rating and cost next to it are the catalog values. The prompt forbids invented facts; the guard does not try to fact-check prose beyond the id join. |
| Explanation claims a verified “family-friendly” attribute | Prompt forbids that wording. Soft matches are inferences from type and dishes. |
| Model mentions a restaurant that was not in the 15 | There is no card for it, because unknown ids are dropped and the UI does not render free-form restaurant lists. |
| Second summary call | Do not make one. `summary` is part of the same response. |
| Temperature | About 0.2. |

### Logging and secrets

| Case | Expected behavior |
| --- | --- |
| Info logs | No API key, no full prompt, no phone. |
| Debug logs, if enabled locally | Still no API key. |

**Test.** A mocked payload with one unknown id keeps the known id. A mocked timeout returns catalog-backed rows with `source: fallback`.

## Phase 5 — What the page must say

| Case | Expected behavior |
| --- | --- |
| Normal hit, `source: llm` | Cards plus summary. No fallback banner. |
| `source: fallback` | Visible copy: AI explanation is unavailable and the list is the deterministic ranking. |
| Cuisine relaxed | Name that step. Do not pretend the cuisine was applied. |
| Budget widened | Name the step, including “medium widened to all budgets”. |
| Rating lowered | Show the new threshold. |
| Several steps | Show them in order. |
| Unknown location | Empty state plus example localities. No fallback banner, because there is no list. |
| Known location, zero usable rows | Different empty copy, as defined at the top of this document. |
| Route exposed beyond localhost | Rate-limit `POST /recommendations`. A limited client gets a clear rejection and no extra LLM call. |
| Preference over the cap via the API | Same 400 as retrieval, even if the form also limits length. |

Manual checks for this phase: a normal hit, an impossible cuisine, an unknown location, and one run with the key removed.

## Phase 6 — Verification edges

| Case | Expected behavior |
| --- | --- |
| Catalog missing at verification time | Run ingest, then start the app. Do not point the UI at an empty directory and call it a pass. |
| With key vs without key | Restaurant name, cuisine, rating, and cost stay catalog-backed. `source` may change. Order may change only when `source` is `llm`. |
| Filter latency | Hundreds of milliseconds before provider time. A slow model does not block past the timeout. |
| Out of scope appearing in the UI | Accounts, review submission, live crawl, checkout, maps, and booking are failures of the release check even if the happy path works. |

## Dataset rows worth keeping as fixtures

Use small hand-written rows in tests so the suite does not download 574 MB.

| Fixture | What it locks |
| --- | --- |
| Two listings, same name and address, votes 10 and 50 | Dedupe keeps votes 50 |
| Rating `NEW`, cost `800` | Stored, excluded by rating |
| Cost `-`, rating `4.0` | Excluded by budget |
| Cuisines `North Indian, Chinese` | Matches Chinese and also a contains-match on Indian |
| Cost `400` and cost `800` | Both medium |
| Cost `399` and cost `801` | Low and high |
| Votes `0`, rating `4.5` | Survives the filter, score’s rating term is 0 |
| Name with `<script>` | Escaped on the page |
| Same score, different ids | Lower id sorts first |

## Cases the product refuses on purpose

These are not bugs.

| Request | Response |
| --- | --- |
| Recommend restaurants in Delhi | `empty`, because this catalog has no Delhi rows |
| Show full reviews or call the restaurant | Those fields are not in the serving catalog |
| Remember this user next time | No accounts and no session memory |
| Book a table or place an order | Flags may display. They do not start a transaction |
| Train a model on `reviews_list` | Out of scope for v1 |
