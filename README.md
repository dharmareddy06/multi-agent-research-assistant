# ResearchPilot AI

ResearchPilot AI is being built to turn a complex question into a research report whose findings can be traced to their sources. The planned system uses a supervisor and seven specialized agents to plan, research, analyze, fact-check, write and review.

## Status

**Phase 5 of 6 is complete.** Agents plan the research, search the web and your documents, check each claim against exact passages from saved sources, and write a cited research report that a reviewer agent checks.

| Phase | Scope | Status |
|---|---|---|
| 1. Foundation | API, database, language model connection, web interface | Done |
| 2. Web research | Search, page extraction, source metadata | Done |
| 3. Agent orchestration | Planner, parallel researchers, supervisor | Done |
| 4. Evidence intelligence | Documents, retrieval, claims, fact checking | Done |
| 5. Report generation | Report writer, reviewer, quality checks | Done |
| 6. Production | Recovery, login, evaluation, deployment | Next |

> **Run it on localhost only.** There is no login yet, and the default database password is for local development.

## What works now

- Save questions with a research depth, source limit and date range.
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
- Compare the workflow with a single-search baseline on an evaluation set.

## Tech stack

| Part | Technology |
|---|---|
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS 4 |
| Backend | Python 3.13, FastAPI, SQLAlchemy, Alembic |
| Database | PostgreSQL 18 with pgvector, in Docker |
| Orchestration | LangGraph |
| Retrieval | Sentence Transformers (MiniLM embeddings and cross-encoder), run locally |
| Document parsing | PyMuPDF, python-docx |
| Language model | Groq (`openai/gpt-oss-120b` by default) |
| Web search | Tavily |

Redis and Langfuse belong to later phases.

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
| `GROQ_TOKENS_PER_MINUTE` | Your Groq limit. The app waits to stay under it |
| `RUN_TOKEN_BUDGET` | Most tokens one research run may use |
| `DATABASE_URL` | PostgreSQL connection |
| `TEST_DATABASE_URL` | Database for tests. Its name must end in `_test` |

Starting research sends your question to Groq and the planned searches to Tavily, and uses your quota with both. Passages from sources **and uploaded documents** are sent to Groq for analysis. Embedding and reranking happen on your computer.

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
| GET | `/api/research/{id}/evidence` | Claims with their exact passages |
| GET | `/api/research/{id}/report` | Latest report version |
| PATCH | `/api/research/{id}/report/sections/{section_id}` | Edit a section (new version) |
| POST | `/api/research/{id}/report/sections/{section_id}/regenerate` | Rewrite a section with AI (new version) |
| GET | `/api/research/{id}/report/export?format=md` | Download Markdown |
| POST | `/api/documents/upload` | Upload a document |
| GET | `/api/documents` | List documents |
| DELETE | `/api/documents/{id}` | Delete a document no question uses |
| GET | `/api/system/status` | Check connections |
| POST | `/api/system/llm-test` | Make one small language model call |

## Project structure

```text
backend/
  app/
    agents/      Planner, analyst, fact checker and supervisor
    api/         HTTP endpoints
    core/        Settings
    database/    Models and sessions
    graph/       LangGraph workflow, including the researchers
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
evaluation/      Question set and baseline comparison
infrastructure/  Database setup
```

## Checks

The backend tests need the database running. They use simulated Groq and Tavily responses, so they spend no credits. **They drop and recreate every table in `TEST_DATABASE_URL`.**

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

[evaluation/run.py](evaluation/run.py) compares one plain search with the planned, parallel workflow. **It makes real Groq and Tavily calls.** It writes to the test database, so do not run the tests at the same time.

```powershell
uv run --directory backend python ../evaluation/run.py --questions q01
```

Run the backend tests or migrations on the test database once before the first evaluation. Two more evaluations measure single parts:

```powershell
uv run --directory backend python ../evaluation/retrieval/run.py      # local, free
uv run --directory backend python ../evaluation/agents/fact_check.py  # real Groq calls
```

Both use small sets of invented passages, and the relevance threshold was tuned on the first, so their high scores do not predict results on real pages. The measures of the workflow comparison are simple (source counts, publishers, keyword coverage) and do not judge accuracy. One question has been measured so far, which is too few to say whether the workflow beats the baseline.

## How reports are written

The writer receives only verified and partly supported claims, and cites them as `[C3]`. Code turns those into numbered references and writes five sections itself from stored records: objectives, methodology, conflicting evidence, limitations and references.

Before review, code checks every written section. A section fails if it cites a claim that does not exist, has a paragraph without a citation, states a number that no cited claim states, or contains links or HTML. A failure prevents approval. The reviewer can ask for a rewrite, a fresh fact check of cited claims, or a new search. The report is revised at most twice, and unresolved issues are listed under Research limitations.

Edited and rewritten sections must pass the same check. PDF export uses the browser's print dialog.

## Known limits

- A standard run can take 15 to 20 minutes at 8,000 Groq tokens per minute.
- The first run downloads about 200 MB of models. Indexing many pages can take several minutes on a small computer.
- Scanned PDFs have no text and need OCR first. DOCX files have no page numbers.
- The citation check can only compare numbers and citations. It cannot tell whether a sentence matches the meaning of the claim it cites: that is the reviewer's job, and it can miss things.
- There is no report feedback yet.
- In real runs the reviewer has so far never approved a report: it still finds wording that is stronger than single-source evidence. Such reports finish as "completed with limitations" and list the unresolved issues.
- A paragraph needs attribution only once for all its partly supported claims, so one sentence in it can still sound more certain than its source.
- Sources that copy one another count as independent if their publishers differ.
- Text saved before Phase 4 was not cleaned, so old pages can be noisier.
- A dependent task waits for its prerequisite but does not read its findings yet.
- Research runs inside the API process. If the API stops, the run is marked failed and must be started again.
- Running again replaces the previous plan and activity, keeps the saved sources, and can add new ones up to the limit.

- Author names are not collected, because Tavily does not provide them.
- Dates are Tavily's estimates and may be when a page was last updated. Undated pages are kept even when a date range is set.
- Authority tiers describe the kind of website, not the quality of an individual page.
- Extracted text can include menus, image links or paywall previews.
- Pages that cannot be extracted are not replaced, so a search can save fewer sources than its limit.

## License

Released under the [MIT License](LICENSE). PyMuPDF, used to read PDFs, is licensed separately under the GNU AGPL or a commercial license.
