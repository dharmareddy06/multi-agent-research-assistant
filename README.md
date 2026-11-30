# ResearchPilot AI

ResearchPilot AI is being built to turn a complex question into a research report whose findings can be traced to their sources. The planned system uses a supervisor and seven specialized agents to plan, research, analyze, fact-check, write and review.

The full design is in [blueprint.md](blueprint.md).

## Status

**Phase 2 of 6 is complete.** You can save a research question and collect web sources for it. The agents and reports are not built yet.

| Phase | Scope | Status |
|---|---|---|
| 1. Foundation | API, database, language model connection, web interface | Done |
| 2. Web research | Search, page extraction, source metadata | Done |
| 3. Agent orchestration | Planner, parallel researchers, supervisor | Next |
| 4. Evidence intelligence | Documents, retrieval, claims, fact checking | Planned |
| 5. Report generation | Report writer, reviewer, quality checks | Planned |
| 6. Production | Recovery, login, evaluation, deployment | Planned |

> **Run it on localhost only.** There is no login yet, and the default database password is for local development.

## What works now

- Save questions with a research depth, source limit and date range.
- Search the web and news with Tavily, and extract the text of each page.
- Recognize duplicates by URL or identical text.
- Rank sources by relevance and a rough authority tier for the publisher.
- Reuse pages fetched in the last 24 hours to save search credits.
- Browse each source's passage, metadata, extracted text and original link.
- Test the connection to Groq. It returns structured output, but research does not use it yet.

## Tech stack

| Part | Technology |
|---|---|
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS 4 |
| Backend | Python 3.13, FastAPI, SQLAlchemy, Alembic |
| Database | PostgreSQL 18 with pgvector, in Docker |
| Language model | Groq (`openai/gpt-oss-120b` by default) |
| Web search | Tavily |

LangGraph, document retrieval, Redis and Langfuse belong to later phases.

## Setup

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/), [uv](https://docs.astral.sh/uv/), Node.js 24, a [Groq](https://console.groq.com/) API key and a [Tavily](https://app.tavily.com/) API key. Commands are for PowerShell.

**1. Get the code**

```powershell
git clone https://github.com/dharmareddy06/multi-agent-research-assistant.git
cd multi-agent-research-assistant
```

**2. Create your settings file**

```powershell
Copy-Item .env.example .env
```

Add `GROQ_API_KEY` and `TAVILY_API_KEY` to `.env`. Git ignores this file. Never commit it.

**3. Start the database and create its tables**

```powershell
docker compose up -d --wait
uv run --directory backend alembic upgrade head
```

**4. Start the backend**

```powershell
uv run --directory backend python run.py
```

**5. Start the frontend** in a second terminal, from the project folder

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev
```

**6. Open http://localhost:3000.** Use `localhost` rather than `127.0.0.1`, because the API accepts browser requests only from that address.

To stop, press `Ctrl+C` in both terminals and run `docker compose stop`. Your data is kept. `docker compose down -v` deletes it.

## Settings

Set these in `.env`. [.env.example](.env.example) lists them all.

| Setting | Purpose |
|---|---|
| `GROQ_API_KEY` | Language model access |
| `GROQ_MODEL` | Groq model to use. It must support strict structured output |
| `TAVILY_API_KEY` | Web search access. Without it, nothing is sent to Tavily |
| `LLM_PROVIDER` | `groq`, or `fake` for canned answers without a key |
| `DATABASE_URL` | PostgreSQL connection |
| `TEST_DATABASE_URL` | Database for tests. Its name must end in `_test` |

Finding sources sends your question to Tavily and uses your Tavily credits.

## API

With the backend running, interactive documentation is at http://localhost:8000/docs.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/research` | Save a question |
| GET | `/api/research` | List questions |
| GET | `/api/research/{id}` | Get one question |
| POST | `/api/research/{id}/collect` | Find and save web sources |
| GET | `/api/research/{id}/sources` | List sources |
| GET | `/api/research/{id}/sources/{source_id}` | Get a source with its full text |
| GET | `/api/system/status` | Check connections |
| POST | `/api/system/llm-test` | Make one small language model call |

## Project structure

```text
backend/
  app/
    api/         HTTP endpoints
    core/        Settings
    database/    Models and sessions
    llm/         Language model providers
    research/    Source matching, classification and ranking
    schemas/     Request and response formats
    services/    Application logic
    tools/       Web search provider
  migrations/    Database migrations
  tests/
frontend/src/
  app/           Pages
  components/    Interface components
  hooks/
  services/      API client
  types/
infrastructure/  Database setup
blueprint.md     Full design
```

## Checks

The backend tests need the database running. They use simulated Groq and Tavily responses, so they spend no credits. **They drop and recreate every table in `TEST_DATABASE_URL`.**

```powershell
uv run --directory backend ruff check .
uv run --directory backend pytest
npm --prefix frontend run lint
npm --prefix frontend run build
```

## Known limits

- Author names are not collected, because Tavily does not provide them.
- Dates are Tavily's estimates and may be when a page was last updated. Undated pages are kept even when a date range is set.
- Authority tiers describe the kind of website, not the quality of an individual page.
- Extracted text can include menus, image links or paywall previews.
- Pages that cannot be extracted are not replaced, so a search can save fewer sources than its limit.
