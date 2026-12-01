"""Compares retrieval methods on a small labelled set. Local models only: no API calls.

    uv run --directory backend python ../evaluation/retrieval/run.py
"""

import asyncio
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import Settings, corpus, database

from app.core.loop import new_event_loop
from app.retrieval.embeddings import LocalEmbedder
from app.retrieval.index import index_project
from app.retrieval.search import Retriever

K = 5


def measure(ranked: list[str], relevant: set[str]) -> dict[str, float]:
    hits = [name in relevant for name in ranked[:K]]
    ideal = sum(1 / math.log2(i + 2) for i in range(min(len(relevant), K)))
    return {
        "recall@5": sum(hits) / len(relevant),
        "precision@5": sum(hits) / K,
        "mrr": next((1 / (i + 1) for i, h in enumerate(hits) if h), 0.0),
        "ndcg@5": sum(h / math.log2(i + 2) for i, h in enumerate(hits)) / ideal,
    }


async def main():
    data = json.loads((Path(__file__).parent / "dataset.json").read_text("utf-8"))
    embedder = LocalEmbedder(Settings())
    results = {}
    async with database() as sessions, corpus(sessions, data["passages"]) as (project_id, names):
        await index_project(sessions, embedder, project_id)
        retriever = Retriever(sessions, embedder)
        for mode in ("vector", "keyword", "hybrid", "reranked"):
            rows = []
            for item in data["queries"]:
                found = await retriever.search(project_id, item["q"], limit=K, mode=mode)
                rows.append(measure([names[p.source_id] for p in found], set(item["relevant"])))
            results[mode] = {k: round(sum(r[k] for r in rows) / len(rows), 3) for k in rows[0]}
            print(f"{mode:9}", results[mode])
    summary = {"queries": len(data["queries"]), "passages": len(data["passages"])} | results
    (Path(__file__).parent / "results.json").write_text(json.dumps(summary, indent=2), "utf-8")


if __name__ == "__main__":
    asyncio.run(main(), loop_factory=new_event_loop)
