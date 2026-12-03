"""Agent measures across every account: completion, failures, retries, time and tokens.

Read-only, and makes no API calls. From the project folder:

    uv run --directory backend python ../evaluation/agents/metrics.py           # saved research
    uv run --directory backend python ../evaluation/agents/metrics.py --test    # test database
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import Settings

from app.core.loop import new_event_loop
from app.database.session import make_engine
from app.services.metrics import compute


async def main(test: bool) -> None:
    settings = Settings()
    engine = make_engine(settings.test_database_url if test else settings.database_url)
    try:
        async with engine.connect() as connection:
            from sqlalchemy.ext.asyncio import AsyncSession

            async with AsyncSession(bind=connection) as session:
                result = await compute(session, None)
    finally:
        await engine.dispose()
    print(json.dumps(result, indent=2))
    (Path(__file__).parent / "metrics.json").write_text(json.dumps(result, indent=2), "utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true", help="read TEST_DATABASE_URL instead")
    asyncio.run(main(parser.parse_args().test), loop_factory=new_event_loop)
