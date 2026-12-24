# JobHunter AI: implementation report

23 December 2026

The app works from sign-up to application tracking, with real listings. In the last live search for “AI Developer”, 0–1 years, in India, all 16 sources that need no key succeeded: 23,453 listings read, 1,233 candidate jobs kept, 215 relevant and 57 high matches. It took 131 seconds with nothing cached.

Three things have not been tried for real: AI analysis with an OpenAI key, the three sources that need keys, and the Docker files.

## What was implemented

- **Search:** role and experience are required; skills, location, work mode, employment type, salary, posting date, industries and excluded companies are optional. Searches can be saved as profiles.
- **Discovery:** 21 source adapters, read in parallel, with rate limits, retries and caching. Live progress shows real counts. A failed source is named, and the search is then reported as partial.
- **Crawl a page:** paste the link of one careers page to list all the jobs on it, scored against the latest search. Tried live on 18 sites: 11 gave jobs, and the rest had no openings, blocked crawlers or showed their jobs in a way it cannot read.
- **HR contacts:** published email addresses and phone numbers of the company, from the job posting and the company's own website.
- **Duplicates:** the same job from several sources becomes one job that keeps every link.
- **Results:** summary cards, job cards, filters, sorting, paging, and a job page that shows how the score was reached.
- **Tracking:** saved jobs, and applications with status, notes and dates. The app opens the original listing; it never applies.
- **Resume:** one PDF or Word file per user (up to 5 MB) on the profile page, stored in the database. It is not read or sent anywhere.
- **Monitoring:** automatic searches every 6, 12 or 24 hours, notifications you can configure inside the app, and expiry of closed jobs. There are no email notifications.
- **Security:** Argon2 password hashing, HttpOnly cookies, rate limits, and API keys kept on the server. Requests to internal, private and cloud metadata addresses are blocked, also after redirects.

## Job sources

### Working now, no key needed

| Source | Listings read in the last live search | Note |
| --- | ---: | --- |
| Greenhouse company boards | 13,307 | 109 companies, in `GREENHOUSE_BOARDS` |
| Ashby company boards | 4,128 | 42 companies, in `ASHBY_BOARDS` |
| Lever company boards | 1,815 | 28 companies, in `LEVER_BOARDS` |
| Arbeitnow | 1,500 | Mostly Germany. Commercial use needs an agreement |
| 4 Day Week | 1,054 | Searched by country, so it covers on-site and hybrid jobs in India. Asks for a link back |
| Rippling company boards | 454 | 5 companies, in `RIPPLING_BOARDS` |
| Jobicy | 436 | Remote jobs |
| Himalayas | 249 | Remote jobs |
| Real Work From Anywhere | 146 | Remote jobs open to people anywhere |
| Hacker News “Who is hiring?” | 133 | Free text, so fields are often missing |
| Remote OK | 100 | Requires a visible link back |
| Working Nomads | 39 | Remote jobs, only the most recent |
| We Work Remotely | 38 | Remote jobs. Reads the feeds that fit the role |
| Hasjob | 21 | Indian start-up jobs |
| Python.org | 20 | Python jobs |
| Remotive | 13 | At most four requests a day, so results are cached for 6 hours |

The company lists were checked on 23 December 2026. Each new board listed jobs in India or open to remote applicants.

### Built, but need something from you

| Source | Needs | Tested |
| --- | --- | --- |
| Adzuna | `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | Simulated responses only |
| Jooble | `JOOBLE_API_KEY` | Simulated responses only |
| Web search (Brave) | `BRAVE_SEARCH_API_KEY` | Simulated responses only |
| Workable company boards | `WORKABLE_BOARDS`, for example `apna` | Simulated responses only. Workable blocked this computer for a while after many wrong company names were tried, so it is off by default |
| Career pages (Scrapy) | `CAREER_PAGE_URLS` | Live on one public careers page (6 jobs), and one that needs JavaScript (4 jobs) |

Adzuna is the most useful one to add. The sources that work now are mainly technology companies and remote jobs, so smaller Indian employers and other fields are thinly covered.

### Not available

- **LinkedIn, Indeed, Naukri and Glassdoor** are not searched, and the crawler refuses to open them. To my knowledge they have no job search API open to an app like this, and their terms forbid scraping. I did not open them to check.
- **SmartRecruiters** has many jobs in India, but its robots.txt admits only LinkedIn's crawler.
- **Landing.jobs and VueJobs** exclude their job feeds in robots.txt. **Jobspresso** allows personal viewing only, and **CryptoJobsList** gives API access to public projects only.
- **The Muse, Startup.jobs and RemoteFirstJobs** refused automated requests, so they were left out.

### Terms to know about

The app is built for private use. Remotive forbids putting its listings behind a sign-up, so turn it off before opening the app to the public. Its robots.txt also disallows the address of the API that it documents and offers publicly; the app follows the API documentation. Lever and Remote OK state in robots.txt that content may be used for search but not for AI training. They say nothing about AI analysis, which the app does if you add a key.

## How matching works

1. **Rules score every job** on skills (35%), experience (25%), role (20%), location and work mode (10%), employment type (5%) and other preferences (5%). The weights can be changed.
2. **Missing facts are not treated as a match.** If a listing does not state something, that part gets half its points and is shown as unknown.
3. **Clear conflicts limit the total.** If the stated experience, location or role does not fit, the score cannot exceed 55. A loosely related role cannot exceed 70.
4. **AI reads the best jobs, if you add a key.** It judges up to 40 jobs per search that scored at least 45. A change to a score is accepted only with a quote that is really in the job description. The app always calculates the final number itself.
5. **Results are cached,** so an unchanged job is not analysed twice. If AI fails or the credit runs out, the rule scores remain and the search says so.

60 and above counts as relevant, 75 and above as a high match.

## How to run it

```bash
cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt -c requirements.lock
cd ../frontend && npm ci && cd ..
scripts/dev.sh
```

Open http://localhost:5173. [README.md](../README.md) has the details, and [DEPLOYMENT.md](DEPLOYMENT.md) covers a server.

## Environment variables

Only `JWT_SECRET` is required, and `scripts/dev.sh` creates it. Add `OPENAI_API_KEY` for AI analysis and the Adzuna keys for more jobs. On a server, also set `ENVIRONMENT=production`, `COOKIE_SECURE=true` and `POSTGRES_PASSWORD`. [backend/.env.example](../backend/.env.example) lists every setting.

## Tests

| Check | Result |
| --- | --- |
| Backend tests | 147 passed |
| Frontend tests | 17 passed |
| Code style, type check, production build | No errors |
| Database migrations match the models | Yes |
| Install from the documented steps in an empty folder | Works, and tests pass there |
| Live search | 16 of 16 available sources succeeded |
| Live scheduled search | Started by the scheduler within a minute |
| Worker killed during a live search | The search resumed by itself after 6 minutes and finished with all 10 sources |
| Screens in light, dark and mobile sizes | No overflow or browser errors |

The automated tests use a real PostgreSQL and Redis, simulated job sources and simulated AI. They make no outside requests and spend no AI credit.

## Remaining limitations

- **AI is untested with a real key.** The request format and error handling are tested against a simulated server. Try one search and check the cost before relying on it. `AI_MAX_JOBS_PER_SEARCH` limits it.
- **Docker is untested.** It was not available on this computer, so the images have never been built.
- **Company boards are a fixed list.** Only the listed companies are searched, not everyone who uses Greenhouse, Lever, Ashby, Rippling or Workable.
- **Crawling a page depends on the page.** Jobs must have their own links. Roles shown only in a dropdown or as text on one page are missed, and a page without published job data may give a wrong or missing location.
- **HR contacts are often not published.** When no listing names the company's website, it is found from the company's name and checked against the job postings. A different company with the same name can still slip through, and some companies get no website at all.
- **Rules can misread unusual wording.** Skills, salaries and experience are recognised by patterns, mostly in English.
- **A crash can cost some minutes.** An interrupted search resumes about 5 to 7 minutes later.
- **No password reset or email verification,** because the app sends no email.
- **`scripts/local-services.sh` works on Linux x86-64 only.** Elsewhere, use Docker or your own PostgreSQL and Redis.
