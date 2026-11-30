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
