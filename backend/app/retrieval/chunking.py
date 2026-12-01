import re
from dataclasses import dataclass

SIZE = 900  # characters; the embedding model reads about 1,000
OVERLAP = 120
MAX_CHUNKS = 150


@dataclass(frozen=True)
class Chunk:
    start: int
    end: int
    page: int | None


def _readable(text: str) -> bool:
    """False for menus, link lists and other text that cannot hold evidence."""
    if len(text) < 60 or len(text.split()) < 10:
        return False
    letters = sum(c.isalpha() or c.isspace() for c in text)
    return letters / len(text) > 0.6 and text.count("](") < len(text) / 120


def _cut(text: str, start: int, limit: int) -> int:
    """The best end at or before start + SIZE: a paragraph, a sentence, then a word."""
    end = start + SIZE
    if end >= limit:
        return limit
    floor = start + SIZE // 2
    for pattern in (r"\n\n", r"[.!?][\"')\]]?\s", r"\s"):
        ends = [m.end() for m in re.finditer(pattern, text[floor:end])]
        if ends:
            return floor + ends[-1]
    return end


def chunk(text: str, page_starts: list[int] | None = None) -> list[Chunk]:
    """Pieces of the text by offset. None crosses a page boundary."""
    starts = page_starts or [0]
    bounds = [*starts, len(text)]
    chunks: list[Chunk] = []
    for n in range(len(starts)):
        at, limit = bounds[n], bounds[n + 1]
        while at < limit and len(chunks) < MAX_CHUNKS:
            end = _cut(text, at, limit)
            piece = text[at:end]
            left = at + len(piece) - len(piece.lstrip())
            right = at + len(piece.rstrip())
            if left < right and _readable(text[left:right]):
                chunks.append(Chunk(left, right, n + 1 if page_starts else None))
            if end >= limit:
                break
            # Overlap, starting on a word.
            back = text.find(" ", end - OVERLAP, end)
            at = back + 1 if back > at else end
    return chunks
