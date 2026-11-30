# ResearchPilot AI

Evidence-backed research reports from complex questions. See [blueprint.md](blueprint.md).

**Status: Phase 2 (web research).** Questions can be saved and web sources collected for them.
Planning, fact checking and reports do not run yet.
The app has no login and must stay on localhost until Phase 6.

## Setup (PowerShell)

Needs Docker Desktop, uv and Node 24.

```powershell
Copy-Item .env.example .env   # then add GROQ_API_KEY and TAVILY_API_KEY
docker compose up -d --wait
cd backend; uv sync; uv run alembic upgrade head; uv run python run.py
```

In a second terminal:

```powershell
cd frontend; npm install; npm run dev
```

Open http://localhost:3000.

## Checks

```powershell
cd backend; uv run ruff check .; uv run pytest
cd frontend; npm run lint; npm run build
```

Backend tests drop and recreate tables in `TEST_DATABASE_URL`, whose name must end in `_test`.
