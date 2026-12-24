# JobHunter AI

Searches public job sources in parallel, merges duplicates, scores every job against what you are looking for, and tracks your applications. It never applies for a job on your behalf.

- **Backend** (`backend/`): FastAPI, SQLAlchemy, PostgreSQL, Celery, Redis, Scrapy, OpenAI API (optional)
- **Frontend** (`frontend/`): React, TypeScript, Vite, Tailwind CSS, React Query

What works, what needs a key and what the limits are: [docs/IMPLEMENTATION_REPORT.md](docs/IMPLEMENTATION_REPORT.md).

## Run it locally

You need Python 3.12 and Node.js 22 or newer.

```bash
cd backend
python3.12 -m venv .venv          # or: uv venv --seed --python 3.12 .venv
.venv/bin/pip install -r requirements-dev.txt -c requirements.lock
cd ../frontend && npm ci && cd ..
scripts/dev.sh
```

Open http://localhost:5173 and create an account. To keep the app to yourself, set `ALLOW_REGISTRATION=false`. Accounts can then only be made on the server, with a username or an email address: `cd backend && .venv/bin/python -m app.create_user NAME`. Ctrl+C stops everything except PostgreSQL and Redis; `scripts/local-services.sh stop` stops those.

On the first run, `scripts/dev.sh` creates `.env` with a random `JWT_SECRET`, starts PostgreSQL and Redis inside `.local/` (Linux x86-64, no root or Docker needed), and creates the tables. On another system, or to use your own servers, create `.env` first and set `DATABASE_URL` and `REDIS_URL`.

If port 8000 is taken: `API_PORT=8100 scripts/dev.sh`.

## Run it with Docker

```bash
cp backend/.env.example .env      # set JWT_SECRET, and POSTGRES_PASSWORD for a server
docker compose up -d --build
```

Open http://localhost:8080 (change with `WEB_PORT`). Going to a server: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Configuration

Settings are read from `.env` in the project folder. [backend/.env.example](backend/.env.example) lists them all. Only `JWT_SECRET` is required. The most useful optional ones:

| Setting | What it adds |
| --- | --- |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | AI analysis of the best matches. Without a key, jobs are ranked with rules only |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | Adzuna listings, including on-site jobs in India |
| `JOOBLE_API_KEY` | Jooble listings |
| `BRAVE_SEARCH_API_KEY` | Finds job pages through web search |
| `GREENHOUSE_BOARDS`, `LEVER_BOARDS`, `ASHBY_BOARDS`, `RIPPLING_BOARDS`, `WORKABLE_BOARDS` | Which companies' job boards are searched. The built-in lists are in `backend/app/core/company_boards.py` |
| `CAREER_PAGE_URLS` | Career pages to crawl with Scrapy |
| `SOURCES_DISABLED` | Sources to leave out |
| `PUBLIC_URL` | [Use it from Claude](#use-it-from-claude) |
| `WEIGHT_*` | How much skills, experience, role, location and the rest count |

Restart the API and the worker after a change.

Pages in `CAREER_PAGE_URLS` that need JavaScript also need a browser: `pip install -r requirements-browser.txt`, `playwright install chromium` (or an installed Chrome), and `CAREER_PAGE_RENDER_JS=true`. The Docker image does not include a browser.

## Crawl a careers page

Open **Crawl a page**, paste the link of a company's careers page and choose **Find jobs**. The app lists every job it finds there, scored against your latest search. In order, it tries:

1. The public job board the page uses (Greenhouse, Lever or Ashby).
2. The job links on the page, up to `CRAWL_MAX_PAGES` × 20 pages. Job data that the page publishes is preferred; otherwise the visible text is read.
3. The same in a headless browser, for pages that build their list with JavaScript. This is automatic when `requirements-browser.txt` and Chromium (or Chrome) are installed.

It obeys robots.txt, never opens sites that forbid automated access (such as LinkedIn, Indeed and Naukri), and cannot reach internal addresses.

## Use it from Claude

The app has a connector (a remote MCP server with OAuth sign-in), so you can use all its features from claude.ai, the Claude apps and Claude Code: search, crawl a careers page, read matches, track applications, and manage saved and automatic searches.

Claude connects from the internet, so the app needs a public https address:

- **On a server:** follow [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md), and set `PUBLIC_URL=https://jobs.example.com` in `.env`.
- **On your own computer:** run a tunnel to the API, for example `ngrok http 8000`, and set `PUBLIC_URL` to the https address it shows. Anyone who knows the address can then reach the API, so set `ALLOW_REGISTRATION=false` first. Claude can only use the app while the tunnel, the API and the worker are running.

Restart the app. Then, in Claude:

1. Open **Settings → Connectors**, add a custom connector and paste `https://jobs.example.com/mcp` (your address, with `/mcp`). Leave the client ID and secret empty.
2. Choose **Connect**, sign in with your JobHunter AI account, and choose **Allow**.
3. In a chat, ask for example: “Find Python backend jobs in India for 1–2 years of experience, and show the best five.”

In Claude Code: `claude mcp add --transport http jobhunter https://jobs.example.com/mcp`, then `/mcp` to sign in.

**Settings → Claude** in the app shows the address and the connected apps, and disconnects them. If `PUBLIC_URL` changes, add the connector again. Only Claude and apps on your own computer can connect; add other hosts to `OAUTH_REDIRECT_HOSTS`.

## HR contacts

After a search, the app looks for the HR email addresses and phone numbers of the companies with the best relevant jobs (up to `CONTACT_COMPANIES_PER_SEARCH`), and of the companies on a crawled careers page. **Find HR contact** on a job does the same for any other company. Results are kept for 30 days.

It reads the job posting, then finds the company's website and reads its contact, careers and about pages, up to 15 pages per company. Only published details are shown: addresses are never made up, and employees who have nothing to do with hiring are left out. The website comes from the listing or the job board when they name it. Otherwise likely addresses are tried from the company's name, and one is used only if its text matches the job postings; the job page says when that was the case. With `BRAVE_SEARCH_API_KEY`, web search helps to find it.

## Tests

The backend tests need PostgreSQL and Redis running (`scripts/local-services.sh start`). They create their own databases, and block all other network access.

```bash
cd backend && .venv/bin/python -m pytest -n 6 && .venv/bin/ruff check .
cd frontend && npm test && npm run build
```

## API

Interactive documentation is at http://localhost:8000/api/docs, and the schema at `/api/openapi.json`. The browser signs in with an HttpOnly cookie. Other clients can send the token from `POST /api/auth/login` as `Authorization: Bearer <token>`.

Lists of jobs, search results, applications and notifications have no page numbers. Each response has a `next_cursor`: send it back as `cursor`, with the same filters and sorting, to get the items that follow. It is `null` at the end. `limit` (1 to 100, normally 20) sets how many items come at a time.

| Area | Endpoints |
| --- | --- |
| Account | `POST /api/auth/register`, `/login`, `/logout`; `GET /api/auth/options`, `/me`; `PATCH /api/auth/me/notifications`; `GET` and `PUT /api/auth/me/profile`; `GET`, `PUT` and `DELETE /api/auth/me/resume`, `GET /api/auth/me/resume/file`; `POST /api/auth/me/password` |
| Search | `POST /api/search/start`, `/api/search/page` (one careers page); `GET /api/search`, `/api/search/{id}`, `/{id}/progress` (server-sent events), `/{id}/results` |
| Jobs | `GET /api/jobs`, `/api/jobs/{id}`, `/{id}/match`; `POST /api/jobs/{id}/contacts`; `POST` and `DELETE /api/jobs/{id}/save` |
| Profiles | `POST` and `GET /api/profiles`; `PATCH` and `DELETE /api/profiles/{id}` |
| Applications | `POST` and `GET /api/applications`; `PATCH` and `DELETE /api/applications/{id}` |
| Monitoring | `POST /api/monitoring/enable`; `PATCH` and `DELETE /api/monitoring/{profile_id}` |
| Claude | `/mcp` (MCP), `/authorize`, `/token`, `/register`, `/revoke`; `GET /api/oauth/connections`, `DELETE /api/oauth/connections/{id}` |
| Other | `GET /api/notifications`, `/api/sources`, `/api/skills`, `/api/config`, `/api/health` |

## How a search runs

1. `POST /api/search/start` stores a session and queues it. A Celery worker picks it up.
2. The worker reads up to six sources at once. Each source is one adapter with its own rate limit and time limit. If one fails, the rest continue and the search is reported as partial.
3. Listings that could fit are cleaned up, checked for duplicates and stored. The same job on several sources becomes one job with several links.
4. Rules score every job. With an OpenAI key, the best ones are also analysed by AI.
5. The browser receives real counts from the database as they change.

The scheduler (Celery beat) starts saved searches that are due, resumes searches whose worker died, and marks closed jobs as expired.

## Add a skill to the list

The skills on the profile page come from `backend/app/utils/skill_catalog.py`. Add the name to a group there, and other spellings to `EXTRA_ALIASES`. To also recognise it as a requirement in job postings, add it to `SKILLS` in `backend/app/utils/taxonomy.py`.

## Add a feature to the Claude connector

Each tool in `backend/app/connector/tools.py` calls the function of a REST endpoint. After adding an endpoint, add a tool there and to `FEATURES` in `backend/tests/test_connector.py`; the tests fail until you do.

## Add a source

Create a class in `backend/app/sources/` that inherits `SourceAdapter`, decorate it with `@register`, and implement `search_jobs` and `normalize_job` (plus `fetch_job_details` if the listing lacks the description). Modules in that folder are loaded automatically. Make requests through `self.fetcher`, which applies rate limits, retries, caching and the address checks. Read the source's terms and robots.txt first. `backend/app/sources/hacker_news.py` is a short example, and `backend/tests/test_sources.py` shows how to test one without network access.
