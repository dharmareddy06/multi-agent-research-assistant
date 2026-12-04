# ResearchPilot AI

ResearchPilot AI is being built to turn a complex question into a research report whose findings can be traced to their sources. The planned system uses a supervisor and seven specialized agents to plan, research, analyze, fact-check, write and review.

## Status

**Phase 6 of 6 is complete, except deployment.** Agents plan the research, search the web and your documents, check each claim against exact passages from saved sources, and write a cited report that a reviewer agent checks. Research runs in a background worker, continues after a crash, and is private to each invited account.

| Phase | Scope | Status |
|---|---|---|
| 1. Foundation | API, database, language model connection, web interface | Done |
| 2. Web research | Search, page extraction, source metadata | Done |
| 3. Agent orchestration | Planner, parallel researchers, supervisor | Done |
| 4. Evidence intelligence | Documents, retrieval, claims, fact checking | Done |
| 5. Report generation | Report writer, reviewer, quality checks | Done |
| 6. Production | Recovery, worker, login, evaluation, observability | Done, except deployment |

> **Not ready for the public internet yet.** There is no deployment setup, the default database password is for local development, and cookies are only marked secure once you set `COOKIE_SECURE=true` behind HTTPS.

## What works now

- Sign in to an account you were invited to. Each account sees only its own questions and documents.
- Research runs in a background worker. If it stops mid-run, the next worker continues from the last finished step.
- See your success rate, run time, tokens, report ratings and per-agent failures and retries on the home page.
- Ask follow-up questions about a finished question. Answers come only from its saved sources, with checked quotes.
- See related findings from your earlier questions, labelled with the date they were checked and never mixed into a new report.
- Rate each report and say what should be better.
- Change your password or sign out everywhere on the Settings page.
- Save questions with a research depth, source limit, date range and allowed kinds of websites.
- Plan research tasks with Groq, including dependencies between tasks.
- Run up to three web researchers in parallel. A failed task skips only the tasks that depend on it.
- Upload PDF, DOCX, TXT and MD files, and research them alone or together with the web.
- Search all sources by meaning and by keyword, and rerank the results with models that run on your computer.
- Extract claims, each with a quote that must exist word for word in a saved source.
- Check every claim against all collected sources, and search again for questions left without support.
- Write a report in 11 sections with numbered citations, review it, and revise it up to twice.
- Read the report with a table of contents, follow each citation to its source, edit or rewrite sections, download Markdown, or print to PDF.
- Watch progress live, cancel a run, or run it again. Events are saved and replayed after a reconnect.
- Search the web and news with Tavily, and extract the text of each page.
- Recognize duplicates by URL or identical text.
- Rank sources by relevance and a rough authority tier for the publisher.
- Reuse pages fetched in the last 24 hours to save search credits.
- Browse each source's passage, metadata, extracted text and original link.
- Test the connection to Groq.
- Compare four designs on an evaluation set: one search, one researcher, parallel researchers, and the full pipeline.

## Tech stack

| Part | Technology |
|---|---|
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS 4 |
| Backend | Python 3.13, FastAPI, SQLAlchemy, Alembic |
| Database | PostgreSQL 18 with pgvector, in Docker |
| Orchestration | LangGraph, with checkpoints saved in PostgreSQL |
| Jobs and caching | Redis |
| Sign-in | Argon2 password hashes, httpOnly session cookies |
| Retrieval | Sentence Transformers (MiniLM embeddings and cross-encoder), run locally |
| Document parsing | pypdf, python-docx |
| Language model | Groq (`openai/gpt-oss-120b` by default) |
| Web search | Tavily |

Logs are JSON, with the question, run and agent on each line. Langfuse is not used.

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

**3. Start the database and Redis, and create the tables**

```powershell
docker compose up -d --wait
uv run --directory backend alembic upgrade head
```

**4. Create your account**

There is no sign-up page. Accounts are created here, and the password is typed at a hidden prompt.

```powershell
uv run --directory backend python -m app.cli create-user you@example.com --adopt-local-data
```

`--adopt-local-data` gives the new account the questions and documents made before login existed. Leave it out for other people's accounts.

**5. Start the backend and a worker**, each in its own terminal

```powershell
uv run --directory backend python run.py
```

```powershell
uv run --directory backend python -m app.worker
```

More workers can run at once. With `JOB_MODE=inline`, the API runs research itself and no worker or Redis is needed.

**6. Start the frontend** in another terminal, from the project folder

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev
```

**7. Open http://localhost:3000** and sign in. Use `localhost` rather than `127.0.0.1`, because the API accepts browser requests only from that address.

To stop, press `Ctrl+C` in each terminal and run `docker compose stop`. A worker stopped mid-run hands the run back, and the next worker continues it. Your data is kept. `docker compose down -v` deletes it.

## Settings

Set these in `.env`. [.env.example](.env.example) lists them all.

| Setting | Purpose |
|---|---|
| `GROQ_API_KEY` | Language model access |
| `GROQ_MODEL` | Groq model to use. It must support strict structured output |
| `TAVILY_API_KEY` | Web search access. Without it, nothing is sent to Tavily |
| `LLM_PROVIDER` | `groq`, or `fake` for canned answers without a key |
| `GROQ_TOKENS_PER_MINUTE` | Your Groq limit. The app waits to stay under it |
| `RUN_TOKEN_BUDGET` | Most tokens one research run may use |
| `JOB_MODE` | `worker` (research runs in `app.worker`) or `inline` (the API runs it) |
| `REDIS_URL` | Redis for the job queue, live events and the search cache |
| `WORKER_CONCURRENCY` | Runs one worker handles at once |
| `MAX_RESUMES` | How often a stopped run is continued automatically before it waits for you |
| `SEARCH_CACHE_HOURS` | How long search results are reused. 0 turns the cache off |
| `COOKIE_SECURE` | `true` when served over HTTPS |
| `LOG_LEVEL` | `INFO` by default |
| `DATABASE_URL` | PostgreSQL connection |
| `TEST_DATABASE_URL` | Database for tests. Its name must end in `_test` |

Starting research sends your question to Groq and the planned searches to Tavily, and uses your quota with both. Passages from sources **and uploaded documents** are sent to Groq for analysis. Embedding and reranking happen on your computer.

## API

With the backend running, interactive documentation is at http://localhost:8000/docs. Every endpoint except signing in needs the session cookie.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/auth/login` | Sign in |
| POST | `/api/auth/logout` | Sign out |
| GET | `/api/auth/me` | The signed-in account |
| POST | `/api/research` | Save a question |
| GET | `/api/research` | List questions |
| GET | `/api/research/{id}` | Get one question |
| POST | `/api/research/{id}/start` | Start or rerun research |
| POST | `/api/research/{id}/resume` | Continue an interrupted run from its last step |
| POST | `/api/research/{id}/cancel` | Cancel a running job |
| GET | `/api/research/{id}/events` | Live events (SSE) |
| GET | `/api/research/{id}/agents` | Tasks and agent activity |
| GET | `/api/research/{id}/sources` | List sources |
| GET | `/api/research/{id}/sources/{source_id}` | Get a source with its full text |
| GET | `/api/research/{id}/evidence` | Claims with their exact passages |
| GET | `/api/research/{id}/report` | Latest report version |
| PATCH | `/api/research/{id}/report/sections/{section_id}` | Edit a section (new version) |
| POST | `/api/research/{id}/report/sections/{section_id}/regenerate` | Rewrite a section with AI (new version) |
| GET | `/api/research/{id}/report/export?format=md` | Download Markdown |
| POST | `/api/documents/upload` | Upload a document |
| GET | `/api/documents` | List documents |
| DELETE | `/api/documents/{id}` | Delete a document no question uses |
| GET | `/api/research/{id}/conversation` | Your questions and answers about this research |
| POST | `/api/research/{id}/conversation/messages` | Ask a question, answered from this research's sources |
| DELETE | `/api/research/{id}/conversation` | Clear the conversation |
| GET | `/api/research/{id}/related` | Checked findings from your other questions |
| GET, POST | `/api/research/{id}/feedback` | Your rating of the latest report |
| POST | `/api/auth/password` | Change your password and sign out other browsers |
| POST | `/api/auth/logout-all` | Sign out everywhere |
| GET | `/api/metrics` | Your runs and agents: success, time, tokens, failures, retries |
| GET | `/api/system/status` | Check connections |
| POST | `/api/system/llm-test` | Make one small language model call |

## Project structure

```text
backend/
  app/
    agents/      Planner, analyst, fact checker and supervisor
    api/         HTTP endpoints
    cli.py       Account administration
    worker.py    Background worker
    core/        Settings, logging, passwords
    database/    Models and sessions
    graph/       LangGraph workflow and its checkpoints
    llm/         Language model providers
    research/    Source matching, classification and ranking
    retrieval/   Chunking, embeddings and hybrid search
    schemas/     Request and response formats
    services/    Application logic
    tools/       Web search provider and document parser
  migrations/    Database migrations
  tests/
frontend/src/
  app/           Pages
  components/    Interface components
  hooks/
  services/      API client
  types/
evaluation/      Design comparison, retrieval, fact checking, agent metrics, report quality
infrastructure/  Database setup
```

## Checks

The backend tests need the database running, and the worker tests need Redis (they are skipped without it and use Redis database 15). They use simulated Groq and Tavily responses, so they spend no credits. **They drop and recreate every table in `TEST_DATABASE_URL`.**

```powershell
uv run --directory backend ruff check .
uv run --directory backend pytest
npm --prefix frontend run lint
npm --prefix frontend run build
```

## How claims are judged

The language model proposes quotes and stances. Code decides the status:

| Status | Meaning |
|---|---|
| Verified | Two or more independent sources support it, not counting community or social sites |
| Partly supported | Only one independent source supports it, or only community sources do |
| Needs revision | The claim is broader than its evidence, or states a number its passages do not |
| Sources disagree | A passage contradicts it |
| Unsupported | No passage supports it |
| Not checked | The check did not finish |

A quote that is not in the stored source is discarded. Verified does not mean true: sources can share an error or copy each other, and the model can misjudge a passage.

## Evaluation

[evaluation/run.py](evaluation/run.py) compares the blueprint's four designs: one search, one researcher, parallel researchers, and the full pipeline with checking and review. **It makes real Groq and Tavily calls.** The full pipeline uses about 60,000 tokens per question, so it runs only when named. It writes to the test database, so do not run the tests at the same time.

```powershell
uv run --directory backend python ../evaluation/run.py --questions q01
uv run --directory backend python ../evaluation/run.py --questions q01 --modes full
```

Two more read your saved research and make no API calls:

```powershell
uv run --directory backend python ../evaluation/agents/metrics.py   # agent failures, retries, time, tokens
uv run --directory backend python ../evaluation/reports/check.py    # citations, checks and review of each report
```

Run the backend tests or migrations on the test database once before the first evaluation. Two more evaluations measure single parts:

```powershell
uv run --directory backend python ../evaluation/retrieval/run.py      # local, free
uv run --directory backend python ../evaluation/agents/fact_check.py  # real Groq calls
```

Both use small sets of invented passages, and the relevance threshold was tuned on the first, so their high scores do not predict results on real pages. The measures of the workflow comparison are simple (source counts, publishers, keyword coverage) and do not judge accuracy. Only one question has been measured, which is too few to say which design is better.

## How reports are written

The writer receives only verified and partly supported claims, and cites them as `[C3]`. Code turns those into numbered references and writes five sections itself from stored records: objectives, methodology, conflicting evidence, limitations and references.

Before review, code checks every written section. A section fails if it cites a claim that does not exist, has a paragraph without a citation, states a number that no cited claim states, or contains links or HTML. A failure prevents approval. The reviewer can ask for a rewrite, a fresh fact check of cited claims, or a new search. The report is revised at most twice, and unresolved issues are listed under Research limitations.

Edited and rewritten sections must pass the same check. PDF export uses the browser's print dialog.

## Known limits

- A standard run can take 15 to 20 minutes at 8,000 Groq tokens per minute.
- The first run downloads about 200 MB of models. Indexing many pages can take several minutes on a small computer.
- Scanned PDFs have no text and need OCR first. DOCX files have no page numbers.
- The citation check can only compare numbers and citations. It cannot tell whether a sentence matches the meaning of the claim it cites: that is the reviewer's job, and it can miss things.
- Follow-up answers and earlier findings are found by meaning, so a loosely related finding can appear, and a relevant one can be missed.
- PDF export uses the browser's print dialog: there is no server-side PDF.
- Feedback belongs to one report version, so running the research again starts without ratings.
- In real runs the reviewer has so far never approved a report: it still finds wording that is stronger than single-source evidence. Such reports finish as "completed with limitations" and list the unresolved issues.
- A paragraph needs attribution only once for all its partly supported claims, so one sentence in it can still sound more certain than its source.
- Sources that copy one another count as independent if their publishers differ.
- Text saved before Phase 4 was not cleaned, so old pages can be noisier.
- A dependent task waits for its prerequisite but does not read its findings yet.
- A step cut off by a crash runs again from its start, so its model call is paid twice.
- A crashed worker's runs are continued once its heartbeat has been silent for 45 seconds.
- Agent metrics describe each question's latest run, because a new run replaces the previous one's activity.
- Sign-in attempts are limited per process, so several API processes would each allow their own attempts.
- There is no deployment setup, password reset by email, or way to delete an account from the app.
- Running again replaces the previous plan and activity, keeps the saved sources, and can add new ones up to the limit.

- Author names are not collected, because Tavily does not provide them.
- Dates are Tavily's estimates and may be when a page was last updated. Undated pages are kept even when a date range is set.
- Authority tiers describe the kind of website, not the quality of an individual page.
- Extracted text can include menus, image links or paywall previews.
- Pages that cannot be extracted are not replaced, so a search can save fewer sources than its limit.

## License

Released under the [MIT License](LICENSE).
