"""Locating quotes and deciding verification statuses. Pure functions, no I/O.

The model proposes; these rules decide. A quote that is not in the source does not exist.
"""

import re
from dataclasses import dataclass
from datetime import date

MIN_QUOTE = 20
MAX_QUOTE = 700
OUTDATED_YEARS = 2
_SAME = str.maketrans(
    {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2010": "-", "\u2011": "-",
     "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u00a0": " ", "\u202f": " "}
)  # fmt: skip


def locate(quote: str, text: str) -> tuple[int, int] | None:
    """Offsets of the quote in the text, ignoring only case, spacing and typographic variants."""
    words = quote.translate(_SAME).strip().strip("\"'").split()
    if len(words) < 4 or not MIN_QUOTE <= len(" ".join(words)) <= MAX_QUOTE:
        return None
    pattern = r"\s+".join(re.escape(w) for w in words)
    # Every replacement above is one character long, so offsets still match.
    match = re.search(pattern, text.translate(_SAME), re.IGNORECASE)
    return match.span() if match else None


def numbers(text: str) -> set[str]:
    found = re.findall(r"(?<![\w.])\d[\d,]*(?:\.\d+)?", text)
    return {n.replace(",", "").rstrip(".") for n in found}


@dataclass(frozen=True)
class Assessed:
    stance: str  # supports, contradicts or context
    quote: str  # exactly as it appears in the source
    origin: str  # what counts as one independent voice
    authority: str
    published_at: date | None


def decide(
    statement: str, evidence: list[Assessed], *, overstated: bool, today: date
) -> tuple[str, list[str]]:
    """Verification status and the reasons for it."""
    supports = [e for e in evidence if e.stance == "supports"]
    contradicts = [e for e in evidence if e.stance == "contradicts"]
    issues = []
    if contradicts:
        issues.append(
            "Sources disagree." if supports else "The evidence found contradicts this claim."
        )
    if not supports:
        if not contradicts:
            issues.append("No passage found supports this claim.")
        return ("contradicted" if contradicts else "unsupported"), issues

    missing = numbers(statement) - set().union(*(numbers(e.quote) for e in supports))
    if missing:
        issues.append(f"Not stated in the supporting passages: {', '.join(sorted(missing))}.")
    if overstated:
        issues.append("The claim is broader or stronger than its evidence.")
    dates = [e.published_at for e in supports if e.published_at]
    if len(dates) == len(supports) and (today - max(dates)).days > 365 * OUTDATED_YEARS:
        issues.append(f"All supporting sources are more than {OUTDATED_YEARS} years old.")
    origins = {e.origin for e in supports if e.authority != "low"}
    if contradicts:
        return "contradicted", issues
    if missing or overstated:
        return "needs_revision", issues
    if len(origins) >= 2:
        return "verified", issues
    issues.append(
        "Supported by only one independent source."
        if origins
        else "Supported only by community or social sources."
    )
    return "partially_supported", issues
