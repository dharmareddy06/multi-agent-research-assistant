"""The deterministic check every written section must pass, and citation numbering.

No I/O. The writer may only cite claims it was given, and may only state numbers those claims state.
"""

import re

from app.research.evidence_manager import numbers

TOKEN = re.compile(r"\[(C\d{1,4})\]")
RUN = re.compile(r"(?:\[C\d{1,4}\])+")
_BAD_REF = re.compile(r"\[(?:\d+|C\d+)(?:\s*,\s*(?:\d+|C\d+))+\]|\[\d{1,3}\]")
MAX_SECTION = 6000


def blocks(text: str) -> list[str]:
    """Paragraphs and list items."""
    parts = re.split(r"\n\s*\n|\n(?=\s*(?:[-*+]|\d+[.)])\s)", text)
    return [p.strip() for p in parts if p.strip()]


HEDGE = re.compile(
    r"\b(?:one|single) (?:independent )?(?:source|study|survey|report|publisher)s?\b"
    r"|\bpartly\b|\bpartially\b|\baccording to\b"
    r"|\b(?:says?|said|reports?|reported|notes?|noted|estimates?|estimated|suggests?|"
    r"indicates?|expects?|plans?|predicts?|may|might|could)\b",
    re.IGNORECASE,
)


STRONG = re.compile(
    r"\b(?:robust|strong(?:ly)?|clear(?:ly)?|exploding|fundamental(?:ly)?|prove[sd]?|"
    r"definitive(?:ly)?|undeniabl[ey]|certain(?:ly)?|most)\b",
    re.IGNORECASE,
)


def check_section(
    text: str,
    claims: dict[str, str],
    question: str,
    *,
    needs_citations: bool,
    statuses: dict[str, str] | None = None,
) -> list[str]:
    """Problems with the section, as plain sentences. Empty means it passes."""
    problems: list[str] = []
    if not text.strip():
        return ["The section is empty."]
    if len(text) > MAX_SECTION:
        problems.append(f"The section is longer than {MAX_SECTION} characters.")
    if unknown := sorted(set(TOKEN.findall(text)) - set(claims)):
        problems.append(f"Cites claims that do not exist: {', '.join(unknown)}.")
    if _BAD_REF.search(TOKEN.sub("", text)):
        problems.append("Cite claims one at a time as [C1], not with numbers or lists.")
    if re.search(r"\]\(|https?://|www\.|<[a-z/!]", text, re.IGNORECASE):
        problems.append("The section contains links or HTML. Sources are cited only as [C1].")
    if re.search(r"^\s*#", text, re.MULTILINE):
        problems.append("The section contains headings. Write paragraphs or lists only.")
    allowed = numbers(question)
    for block in blocks(text):
        cited = TOKEN.findall(block)
        if needs_citations and not cited:
            problems.append(f'A paragraph cites no claim: "{_short(block)}"')
        stated = set().union(*(numbers(claims[c]) for c in cited if c in claims)) | allowed
        if extra := numbers(TOKEN.sub("", block)) - stated:
            problems.append(
                f"States {', '.join(sorted(extra))} without a cited claim that states it: "
                f'"{_short(block)}"'
            )
        known = [c for c in cited if statuses and statuses.get(c)]
        if (
            known
            and all(statuses[c] == "partially_supported" for c in known)
            and not HEDGE.search(block)
        ):
            problems.append(
                f"Presents a partly supported claim as settled, without saying where it comes "
                f'from: "{_short(block)}"'
            )
        if (
            known
            and all(statuses[c] == "partially_supported" for c in known)
            and STRONG.search(block)
        ):
            problems.append(f'Overstates a partly supported claim: "{_short(block)}"')
    return problems


def _short(text: str, size: int = 80) -> str:
    text = " ".join(TOKEN.sub("", text).split())
    return text if len(text) <= size else text[:size].rsplit(" ", 1)[0] + "…"


def number_sources(order: list[str], sources_of: dict[str, list[str]]) -> dict[str, int]:
    """Reference numbers by source, in order of first citation."""
    numbered: dict[str, int] = {}
    for token in order:
        for source in sources_of.get(token, []):
            numbered.setdefault(source, len(numbered) + 1)
    return numbered


def link_citations(text: str, sources_of: dict[str, list[str]], numbered: dict[str, int]) -> str:
    """A run of tokens like [C3][C5] becomes [[2]](#ref-2)[[4]](#ref-4), each number once."""

    def replace(match: re.Match) -> str:
        refs = sorted(
            {
                numbered[s]
                for token in TOKEN.findall(match[0])
                for s in sources_of.get(token, [])
                if s in numbered
            }
        )
        return "".join(f"[[{n}]](#ref-{n})" for n in refs)

    return RUN.sub(replace, text)
