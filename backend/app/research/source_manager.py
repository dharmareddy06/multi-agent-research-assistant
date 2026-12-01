"""URL normalization, classification and ranking. Pure functions, no I/O."""

import hashlib
import ipaddress
import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.tools.base import SearchHit

MAX_TEXT = 200_000
MIN_TEXT = 200

_TRACKING = {"fbclid", "gclid", "dclid", "msclkid", "igshid", "mc_cid", "mc_eid", "ref_src"}
_ACADEMIC = ("arxiv.org", "nature.com", "science.org", "sciencedirect.com", "springer.com",
             "ieeexplore.ieee.org", "dl.acm.org", "nber.org", "ssrn.com", "pubmed.ncbi.nlm.nih.gov")  # fmt: skip
_OFFICIAL = ("who.int", "worldbank.org", "imf.org", "oecd.org", "ilo.org", "un.org", "europa.eu")
_COMMUNITY = ("reddit.com", "quora.com", "medium.com", "facebook.com", "x.com", "twitter.com",
              "linkedin.com", "youtube.com", "substack.com", "stackexchange.com",
              "news.ycombinator.com", "gitconnected.com", "dev.to")  # fmt: skip
# Broad tiers from the kind of publisher. They do not judge an individual page.
AUTHORITY = {
    "government": "high",
    "academic": "high",
    "official": "high",
    "news": "medium",
    "web": "medium",
    "document": "medium",
    "community": "low",
}
_WEIGHT = {"high": 0.15, "medium": 0.0, "low": -0.15}


@dataclass(frozen=True)
class Candidate:
    hit: SearchHit
    canonical: str
    publisher: str
    source_type: str

    @property
    def rank(self) -> float:
        return self.hit.score + _WEIGHT[AUTHORITY[self.source_type]]


def canonicalize(url: str) -> str | None:
    """Key for recognizing the same page. None if the URL is not a public web page."""
    if len(url) > 2000 or re.search(r"[\x00-\x20\x7f]", url):
        return None
    try:
        parts = urlsplit(url)
        host, port = (parts.hostname or "").rstrip("."), parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or parts.username is not None or "." not in host:
        return None
    if host.endswith((".local", ".localhost", ".internal")):
        return None
    try:
        ipaddress.ip_address(host)
        return None
    except ValueError:
        pass
    if re.fullmatch(r"(www\.)?google\.[a-z.]+", host) and parts.path == "/url":
        return None  # redirect link, not a page
    netloc = host.removeprefix("www.")
    if port not in (None, 80, 443):
        netloc += f":{port}"
    query = sorted(
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING
    )
    return urlunsplit(("https", netloc, parts.path.rstrip("/") or "/", urlencode(query), ""))


def _within(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def classify(host: str, topic: str) -> str:
    if re.search(r"(^|\.)(gov|nic|gob|gouv|mil)(\.[a-z]{2})?$", host):
        return "government"
    if _within(host, _ACADEMIC) or re.search(r"(^|\.)(edu|ac)(\.[a-z]{2})?$", host):
        return "academic"
    if _within(host, _OFFICIAL):
        return "official"
    if _within(host, _COMMUNITY):
        return "community"
    return "news" if topic == "news" else "web"


def select(
    hits: list[SearchHit],
    *,
    known: set[str],
    allowed_types: set[str],
    start: date | None,
    end: date | None,
) -> list[Candidate]:
    """Unique candidates, best first. Pages with an unknown date are kept."""
    best: dict[str, Candidate] = {}
    for hit in hits:
        key = canonicalize(hit.url)
        if key is None or key in known:
            continue
        day = hit.published_at
        if day and ((start and day < start) or (end and day > end)):
            continue
        host = urlsplit(key).hostname or ""
        candidate = Candidate(hit, key, host, classify(host, hit.topic))
        if allowed_types and candidate.source_type not in allowed_types:
            continue
        if key not in best or candidate.rank > best[key].rank:
            best[key] = candidate
    return sorted(best.values(), key=lambda c: (-c.rank, c.canonical))


def clean_text(text: str) -> str:
    return text.replace("\x00", "").encode("utf-8", "replace").decode("utf-8").strip()[:MAX_TEXT]


def clean_markdown(text: str) -> str:
    """Removes page furniture. Runs once, before storage, so offsets refer to the result."""
    text = re.sub(r"!\[[^\]]*\]\([^)\s]*(?:\s+\"[^\"]*\")?\)", "", text)
    text = re.sub(r"\[([^\]\[]*)\]\([^)\s]*(?:\s+\"[^\"]*\")?\)", r"\1", text)
    text = re.sub(r"\*\*|__", "", text)
    lines = []
    for line in text.split("\n"):
        bare = line.strip()
        if bare and not re.search(r"\w", bare):  # rules, empty table rows, bullets
            continue
        if bare.lower() in ("skip to content", "skip to main content", "menu", "subscribe"):
            continue
        lines.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def content_hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest()
