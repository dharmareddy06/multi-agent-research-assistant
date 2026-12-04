import json
import math
import re
import zlib

from app.llm.fake import FakeProvider
from app.tools.base import Extraction, SearchHit


def hit(url, score=0.5, topic="general", day=None, title="Title", snippet="Snippet"):
    return SearchHit(url, title, snippet, score, day, topic)


class FakeSearch:
    name = "fake"
    configured = True

    def __init__(self):
        self.hits = {"general": [], "news": []}  # a list, or an exception to raise
        self.texts = {}  # url -> text; None means extraction failed
        self.dates = {}
        self.searched, self.extracted = [], []
        self.gate = None

    async def search(self, query, *, topic, limit, start, end):
        self.searched.append((topic, start, end))
        if self.gate:
            await self.gate.wait()
        if isinstance(self.hits[topic], Exception):
            raise self.hits[topic]
        return self.hits[topic]

    async def extract(self, urls):
        self.extracted += urls
        pages = {u: self.texts.get(u, f"Text of {u}. " * 30) for u in urls}
        return Extraction({u: t for u, t in pages.items() if t is not None}, self.dates)

    async def close(self):
        pass


class FakeEmbedder:
    """Bag-of-words vectors, so shared words mean similar text."""

    def __init__(self):
        self.embedded = 0
        self.fail = None

    async def embed(self, texts):
        if self.fail:
            raise self.fail
        self.embedded += len(texts)
        result = []
        for t in texts:
            vector = [0.0] * 384
            words = ["offtopic"] if "offtopic" in t else _words(t)
            for word in words:
                vector[zlib.crc32(word.encode()) % 384] += 1.0
            norm = math.sqrt(sum(v * v for v in vector)) or 1.0
            result.append([v / norm for v in vector])
        return result

    async def rerank(self, query, texts):
        q = set(_words(query))
        return [-10.0 if "offtopic" in t else float(len(q & set(_words(t)))) for t in texts]


def _words(text):
    return re.findall(r"\w+", text.lower())


def first_words(text, n=8):
    return " ".join(text.split()[:n])


def auto_analysis(prompt):
    p = json.loads(prompt)["passages"][0]
    quote = first_words(p["text"])
    return {
        "claims": [
            {
                "statement": "A claim",
                "kind": "fact",
                "evidence": [{"passage": p["id"], "quote": quote}],
            }
        ],
        "contradictions": [],
        "gaps": [],
    }


def auto_check(prompt):
    data = json.loads(prompt)
    text = {p["id"]: p["text"] for p in data["passages"]}
    return {
        "results": [
            {
                "claim_id": c["id"],
                "assessments": [
                    {"passage": i, "stance": "supports", "quote": first_words(text[i])}
                    for i in c["passages"]
                ],
                "overstated": False,
                "issues": [],
            }
            for c in data["claims"]
        ]
    }


def auto_llm():
    return FakeProvider(
        {
            "LLMCheck": {"ok": True, "word": "ready"},
            "Analysis": auto_analysis,
            "FactCheck": auto_check,
            "FollowupPlan": {"queries": []},
            "SectionDraft": auto_section,
            "SynthesisDraft": auto_synthesis,
            "ReviewDraft": {"approved": True, "issues": []},
            "ChatAnswer": auto_chat,
        }
    )


FINISHED = ("completed", "completed_with_limitations")


def _first_claim(prompt):
    data = json.loads(prompt)
    return data["claims"][0]["id"] if data["claims"] else "C1"


def auto_section(prompt):
    return {"text": f"One source reports this finding [{_first_claim(prompt)}]."}


def auto_synthesis(prompt):
    token = _first_claim(prompt)
    return {k: f"One source reports the {k} points to the evidence [{token}]." for k in
            ("summary", "background", "comparative", "outlook", "conclusion")}  # fmt: skip


def auto_chat(prompt):
    p = json.loads(prompt)["passages"][0]
    return {
        "answer": f"One source says this [{p['id']}].",
        "citations": [{"passage": p["id"], "quote": first_words(p["text"])}],
    }
