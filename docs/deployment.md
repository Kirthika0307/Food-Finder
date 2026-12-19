# Deployment — Vercel frontend and Railway backend

This project is split across two free hosts:

| Piece | Host | What runs there |
| --- | --- | --- |
| Next.js UI in `frontend/` | [Vercel](https://vercel.com) Hobby | The form, result cards, and a same-origin proxy at `/backend/*` |
| FastAPI API at the repo root | [Railway](https://railway.com) Free | Catalog load, filtering, Groq ranking, `/health`, `/meta/*`, `/recommendations` |

The browser talks only to the Vercel URL. Vercel forwards `/backend/*` to Railway using `API_BASE_URL` from [`frontend/next.config.ts`](../frontend/next.config.ts). The Groq key stays on Railway.

```text
Browser  →  https://<app>.vercel.app
              │
              ├─ pages and static files     (Vercel)
              └─ /backend/*  rewrite        →  https://<api>.up.railway.app/*
```

Deploy Railway first so you have a public API URL before you build the frontend.

## What this repo needs before either host can run it

Both platforms deploy from Git. The serving catalog, Railway start command, and Python version are already in the repo. You still need to push that repo to GitHub.

### 1. Confirm the serving catalog is present

The API loads `data/catalog.parquet` and `data/catalog_meta.json` at startup. [`.gitignore`](../.gitignore) ignores other files under `data/` and keeps those two serving files trackable.

Those files are small (about 1.2 MB of parquet plus a few KB of metadata). The raw Hugging Face dump is not in this repo and should stay out.

If the catalog is missing, rebuild it locally:

```powershell
python ingest.py
```

Commit both catalog files with the rest of the project. Do not commit `.env`.

Running a full ingest on Railway Free is a poor fit: the source dataset is about 574 MB, the Free plan allows 0.5 GB RAM and 1 GB of ephemeral disk, and a restart would download the dataset again. The deploy ships the already-built catalog.

### 2. Push the repository to GitHub

From the repo root:

```powershell
git init
git add .
git commit -m "Prepare Food Finder for Vercel and Railway"
```

Create an empty GitHub repository, then:

```powershell
git branch -M main
git remote add origin https://github.com/<you>/<repo>.git
git push -u origin main
```

Vercel and Railway both need access to that GitHub repo.

### 3. Collect accounts and keys

- GitHub account with this repo
- [Vercel](https://vercel.com/signup) account, Hobby plan
- [Railway](https://railway.com) account, Free plan
- Optional: a [Groq](https://console.groq.com) API key. Without it the API still returns catalog-backed cards and marks the AI explanation as unavailable.

Vercel Hobby is for personal, non-commercial use.

## Deploy the backend on Railway

The Python app lives at the repository root. Leave Railway’s root directory as `/`. Do not point it at `frontend/`.

### Create the service

1. Open [Railway](https://railway.com/new) and create a new project.
2. Choose **Deploy from GitHub repo** and select this repository.
3. Open the new service → **Settings**.
4. Set **Root Directory** to `/` (the default).
5. Leave the Python version on the repo default. [`runtime.txt`](../runtime.txt) pins `python-3.12`.

### Build and start commands

[`railpack.json`](../railpack.json) already sets the start command Railway needs. There is no root `main.py`, and the FastAPI packages live under `src/`, so Railpack’s FastAPI default (`uvicorn main:app`) would miss the app.

If the dashboard start command is blank, Railway should use:

```bash
PYTHONPATH=src uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

`PYTHONPATH=src` is required. `pytest.ini` sets that path for tests; Railway does not read `pytest.ini`.

Bind to `0.0.0.0` and `$PORT`. Railway injects `PORT`. A process that listens only on `127.0.0.1:8000` will fail the public health check.

Set the health check path to `/health`. That route returns `{"status":"ok"}` even when the catalog is missing, so also open `/meta/locations` after deploy.

### Environment variables

In the Railway service → **Variables**, add:

| Name | Value | Required |
| --- | --- | --- |
| `LLM_BASE_URL` | `https://api.groq.com/openai/v1` | Yes, if you want model explanations |
| `LLM_API_KEY` | your Groq key | No. A blank key keeps deterministic fallback |
| `LLM_MODEL` | `openai/gpt-oss-120b` | No. This is the app default |
| `LLM_TIMEOUT_SECONDS` | `20` | No. This is the app default |
| `CORS_ORIGINS` | `https://<app>.vercel.app` | No. Needed only if a browser calls Railway directly |

Do not put the Groq key in Vercel. The frontend never calls Groq.

Railway also sets `PORT` itself. Do not override it unless you know the public domain’s target port.

### Public URL

1. Service → **Settings** → **Networking** → **Public Networking**.
2. Click **Generate Domain**.
3. Copy the URL. It looks like `https://food-finder-production.up.railway.app`.

Confirm the API:

```text
GET https://<your-service>.up.railway.app/health
GET https://<your-service>.up.railway.app/meta/locations
```

`/health` should return `{"status":"ok"}`. `/meta/locations` should return Bengaluru localities such as `Banashankari`. A 503 with “Catalog is not loaded” means the parquet files were not in the deploy.

Keep this Railway URL. The Vercel project needs it as `API_BASE_URL`.

## Deploy the frontend on Vercel

The Next.js app is in `frontend/`. Vercel must treat that folder as the project root.

### Import the project

1. Open [Vercel](https://vercel.com/new) and import the same GitHub repository.
2. Set **Root Directory** to `frontend`.
3. Leave the framework preset as **Next.js**.
4. Leave install, build, and output on the Next.js defaults (`npm install`, `npm run build`, `.next`).

### Environment variable

Add this **before** the first production build:

| Name | Value |
| --- | --- |
| `API_BASE_URL` | `https://<your-service>.up.railway.app` |

No trailing slash. Use the Railway public URL from the previous section.

`API_BASE_URL` is read in `next.config.ts` when Next.js builds. A value added after the first deploy does nothing until you redeploy. It is not a `NEXT_PUBLIC_` variable, so it stays on the Vercel server and is not baked into browser JavaScript.

Apply the variable to Production, Preview, and Development if you want preview deploys to reach the same API.

### Deploy

Click **Deploy**. When the build finishes, Vercel gives you a URL such as `https://food-finder.vercel.app`.

Open that URL. The locality and cuisine dropdowns load through `/backend/meta/locations` and `/backend/meta/cuisines`, which Vercel rewrites to Railway.

## How the two services connect

[`frontend/lib/api.ts`](../frontend/lib/api.ts) calls same-origin paths:

- `GET /backend/meta/locations`
- `GET /backend/meta/cuisines`
- `POST /backend/recommendations`

[`frontend/next.config.ts`](../frontend/next.config.ts) rewrites those to `${API_BASE_URL}/meta/...` and `${API_BASE_URL}/recommendations`.

Because the browser stays on the Vercel origin, CORS does not affect the live UI. If you later call Railway from the browser, add that Vercel origin to `CORS_ORIGINS` on Railway. Local Next.js origins stay allowed by default.

Recommendation rate limits use `X-Forwarded-For` when Vercel or Railway forwards the browser address, so visitors do not share one proxy bucket.

Vercel’s proxied-request timeout is 120 seconds. A recommendation call waits on filtering plus at most `LLM_TIMEOUT_SECONDS` (20 by default), so it fits inside that window.

## Verify the live app

Use the Vercel URL, not the Railway URL, for the product check.

1. The page loads and the location list includes Bengaluru localities.
2. Search **Banashankari**, medium, **Italian**, minimum rating **4**, preferences **quick service**. You should see up to five cards with name, cuisine, rating, cost, and an explanation.
3. Repeat with a cuisine that does not exist in that locality. The page should say the search was widened.
4. If you set `LLM_API_KEY` on Railway, `source` on `POST /recommendations` can be `llm`. Remove the key, redeploy Railway, and the same search should still return catalog facts with fallback copy.

You can also hit the API through the Vercel proxy:

```text
GET https://<app>.vercel.app/backend/health
GET https://<app>.vercel.app/backend/meta/locations
```

## Free-plan limits that affect this app

**Railway Free**

- About $5 of usage credit each month. No credit card required.
- Up to 1 vCPU and 0.5 GB RAM per service.
- The service sleeps after 5–10 minutes with no outbound traffic. The next request wakes it, so the first search after idle time is slower while the catalog reloads.
- When the monthly credit is gone, the service stops until the next cycle or an upgrade.
- New accounts also get a 30-day trial with higher limits. After the trial, switch to Free or upgrade, then redeploy if the service stopped.

**Vercel Hobby**

- Fine for this Next.js UI.
- 100 deployments per day.
- Proxied rewrites to Railway time out after 120 seconds.

The cleaned catalog is about 12,500 restaurants held in memory. That fits in 0.5 GB for this app. Watch Railway metrics if you later add heavier dependencies.

## Redeploy after a change

| Change | What to do |
| --- | --- |
| Frontend UI or `next.config.ts` | Push to GitHub. Vercel rebuilds. If `API_BASE_URL` changed, confirm the new value is set, then redeploy. |
| API, retrieval, or prompt code | Push to GitHub. Railway rebuilds. |
| Catalog contents | Run `python ingest.py` locally, commit the updated parquet and meta files, push. |
| Groq key or model | Update Railway variables and redeploy the Railway service. |
| Railway public URL | Update `API_BASE_URL` on Vercel and redeploy the frontend. The rewrite destination is fixed at build time. |

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Railway deploy fails with “No start command could be found” | `railpack.json` was not used and the dashboard start command is blank | Confirm `railpack.json` is in the repo root, or set `PYTHONPATH=src uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Railway crash: `ModuleNotFoundError: No module named 'app'` | `PYTHONPATH` is missing | Keep `PYTHONPATH=src` in the start command or service variables |
| Public Railway URL returns “Application failed to respond” | Process is not listening on `$PORT` / `0.0.0.0` | Use the start command above. Confirm the domain target port matches |
| `/health` works, UI says catalog is not loaded | `data/catalog.parquet` was not deployed | Commit both catalog files and redeploy Railway |
| Vercel build succeeds, dropdowns stay empty or show a catalog error | `API_BASE_URL` missing, still `http://127.0.0.1:8000`, or set after the build | Set the Railway HTTPS URL and redeploy Vercel |
| Vercel `/backend/*` returns 502 / `ROUTER_EXTERNAL_TARGET_ERROR` | Railway is asleep, crashed, or the URL is wrong | Open the Railway `/health` URL, check logs, then retry |
| Cards appear, explanations say AI is unavailable | No Groq key, timeout, or provider error | Set `LLM_API_KEY` on Railway. Confirm `LLM_BASE_URL` and `LLM_MODEL` |
| Search returns 429 after a few tries | Recommendation rate limit is 20 requests per minute per client IP | Wait a minute, then search again |
| First request after idle is slow | Railway Free slept the service | Wait for wake-up. Hobby keeps the service always on |

## Local check before you deploy

Backend, from the repo root:

```powershell
$env:PYTHONPATH = "src"
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Frontend, in a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). The Next.js rewrite already points at `http://127.0.0.1:8000` when `API_BASE_URL` is unset.

## Environment summary

**Railway**

```text
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_API_KEY=<groq key or empty>
LLM_MODEL=openai/gpt-oss-120b
LLM_TIMEOUT_SECONDS=20
# CORS_ORIGINS=https://<app>.vercel.app
```

**Vercel** (`frontend` root)

```text
API_BASE_URL=https://<your-service>.up.railway.app
```

Never commit `.env` or paste the Groq key into the frontend, Vercel, or Git.
