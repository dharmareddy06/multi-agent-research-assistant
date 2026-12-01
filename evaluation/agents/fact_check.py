"""Measures the fact checker on labelled claims. Makes real Groq calls (about 10,000 tokens).

    uv run --directory backend python ../evaluation/agents/fact_check.py
"""

import asyncio
import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import Settings

from app.agents.fact_checker import check, match_results
from app.core.loop import new_event_loop
from app.llm.factory import make_provider
from app.research.evidence_manager import Assessed, decide, locate
from app.retrieval.search import Passage

BATCH = 4


async def main():
    data = json.loads((Path(__file__).parent / "claims.json").read_text("utf-8"))
    settings = Settings()
    llm = make_provider(settings)
    passages = {
        name: Passage(
            uuid.uuid4(), uuid.uuid4(), text, 0, None, name, f"{name}.example", "web", None, None
        )
        for name, text in data["passages"].items()
    }
    rows, tokens, rejected = [], 0, 0
    try:
        for i in range(0, len(data["claims"]), BATCH):
            batch = data["claims"][i : i + BATCH]
            names = list(dict.fromkeys(n for c in batch for n in c["passages"]))
            ids = {n: f"P{k}" for k, n in enumerate(names, 1)}
            result = await check(
                llm,
                {f"C{n}": c["statement"] for n, c in enumerate(batch, 1)},
                {ids[n]: passages[n] for n in names},
                {f"C{n}": [ids[x] for x in c["passages"]] for n, c in enumerate(batch, 1)},
            )
            tokens += result.input_tokens + result.output_tokens
            answers = match_results(
                result.data, {f"C{n}": c["statement"] for n, c in enumerate(batch, 1)}
            )
            for n, c in enumerate(batch, 1):
                answer, assessed = answers.get(f"C{n}"), []
                for a in answer.assessments if answer else []:
                    name = next((x for x in c["passages"] if ids[x] == a.passage), None)
                    if name is None or a.stance == "irrelevant":
                        continue
                    span = locate(a.quote, passages[name].content)
                    if span is None:
                        rejected += 1
                        continue
                    quote = passages[name].content[slice(*span)]
                    assessed.append(Assessed(a.stance, quote, name, "medium", None))
                status = "unchecked"
                if answer:
                    status, _ = decide(
                        c["statement"],
                        assessed,
                        overstated=answer.overstated,
                        today=datetime.now(UTC).date(),
                    )
                ok = status in c["expected"]
                rows.append({"statement": c["statement"], "expected": c["expected"],
                             "got": status, "correct": ok})  # fmt: skip
                print("ok  " if ok else "MISS", f"{status:20}", c["statement"][:80])
    finally:
        await llm.close()
    usable = ("verified", "partially_supported")
    false = [r for r in rows if r["got"] in usable and not set(r["expected"]) & set(usable)]
    should_fail = [r for r in rows if not set(r["expected"]) & set(usable)]
    summary = {
        "model": llm.model,
        "claims": len(rows),
        "correct": sum(r["correct"] for r in rows),
        "false_verifications": len(false),
        "claims_that_should_not_pass": len(should_fail),
        "quotes_rejected": rejected,
        "tokens": tokens,
        "rows": rows,
    }
    print({k: v for k, v in summary.items() if k != "rows"})
    (Path(__file__).parent / "results.json").write_text(json.dumps(summary, indent=2), "utf-8")


if __name__ == "__main__":
    asyncio.run(main(), loop_factory=new_event_loop)
