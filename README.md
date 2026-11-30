# ResearchPilot AI

ResearchPilot AI is being built to turn a complex question into a research report whose findings can be traced to their sources. The planned system uses a supervisor and seven specialized agents to plan, research, analyze, fact-check, write and review.

The full design is in [blueprint.md](blueprint.md).

## Status

**Phase 3 of 6 is complete.** A planner splits your question into tasks, parallel researchers collect sources for each one, and a supervisor coordinates them. Fact checking and reports are not built yet.

| Phase | Scope | Status |
|---|---|---|
| 1. Foundation | API, database, language model connection, web interface | Done |
| 2. Web research | Search, page extraction, source metadata | Done |
| 3. Agent orchestration | Planner, parallel researchers, supervisor | Done |
| 4. Evidence intelligence | Documents, retrieval, claims, fact checking | Next |
| 5. Report generation | Report writer, reviewer, quality checks | Planned |
| 6. Production | Recovery, login, evaluation, deployment | Planned |

> **Run it on localhost only.** There is no login yet, and the default database password is for local development.

## What works now

- Save questions with a research depth, source limit and date range.
- Plan research tasks with Groq, including dependencies between tasks.
- Run up to three web researchers in parallel. A failed task skips only the tasks that depend on it.
- Watch progress live, cancel a run, or run it again. Events are saved and replayed after a reconnect.
- Search the web and news with Tavily, and extract the text of each page.
- Recognize duplicates by URL or identical text.
- Rank sources by relevance and a rough authority tier for the publisher.
- Reuse pages fetched in the last 24 hours to save search credits.
- Browse each source's passage, metadata, extracted text and original link.
- Test the connection to Groq.
- Compare the workflow with a single-search baseline on an evaluation set.

## Tech stack

| Part | Technology |
|---|---|
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS 4 |
| Backend | Python 3.13, FastAPI, SQLAlchemy, Alembic |
| Database | PostgreSQL 18 with pgvector, in Docker |
| Orchestration | LangGraph |
| Language model | Groq (`openai/gpt-oss-120b` by default) |
| Web search | Tavily |

Document retrieval, Redis and Langfuse belong to later phases.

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

Starting research sends your question to Groq and the planned searches to Tavily, and uses your quota with both.

## API

With the backend running, interactive documentation is at http://localhost:8000/docs.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/research` | Save a question |
| GET | `/api/research` | List questions |
| GET | `/api/research/{id}` | Get one question |
| POST | `/api/research/{id}/start` | Start or rerun research |
| POST | `/api/research/{id}/cancel` | Cancel a running job |
| GET | `/api/research/{id}/events` | Live events (SSE) |
| GET | `/api/research/{id}/agents` | Tasks and agent activity |
| GET | `/api/research/{id}/sources` | List sources |
| GET | `/api/research/{id}/sources/{source_id}` | Get a source with its full text |
| GET | `/api/system/status` | Check connections |
| POST | `/api/system/llm-test` | Make one small language model call |

## Project structure

```text
backend/
  app/
    agents/      Planner and supervisor
    api/         HTTP endpoints
    core/        Settings
    database/    Models and sessions
    graph/       LangGraph workflow, including the researchers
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
evaluation/      Question set and baseline comparison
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

## Evaluation

[evaluation/run.py](evaluation/run.py) compares one plain search with the planned, parallel workflow. **It makes real Groq and Tavily calls.** It writes to the test database, so do not run the tests at the same time.

```powershell
uv run --directory backend python ../evaluation/run.py --questions q01
```

Run the backend tests or migrations on the test database once before the first evaluation. The measures are simple (source counts, publishers, keyword coverage) and do not judge accuracy. One question has been measured so far, which is too few to say whether the workflow beats the baseline.

## Known limits

- Researchers search and extract without a language model. Judging evidence starts in Phase 4.
- A dependent task waits for its prerequisite but does not read its findings yet.
- Research runs inside the API process. If the API stops, the run is marked failed and must be started again.
- Running again replaces the previous plan and activity, keeps the saved sources, and can add new ones up to the limit.

- Author names are not collected, because Tavily does not provide them.
- Dates are Tavily's estimates and may be when a page was last updated. Undated pages are kept even when a date range is set.
- Authority tiers describe the kind of website, not the quality of an individual page.
- Extracted text can include menus, image links or paywall previews.
- Pages that cannot be extracted are not replaced, so a search can save fewer sources than its limit.

## License

Released under the [MIT License](LICENSE).
