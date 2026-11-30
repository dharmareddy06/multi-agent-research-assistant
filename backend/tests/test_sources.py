import asyncio
import uuid
from datetime import date

import pytest
from sqlalchemy import text

from app.research.source_manager import canonicalize, classify, select
from app.tools.base import SearchError
from tests.fakes import hit

QUERY = "How is generative AI changing software engineering?"


async def project(client, **config):
    return (await client.post("/api/research", json={"query": QUERY, **config})).json()["id"]


async def collect(client, pid):
    response = await client.post(f"/api/research/{pid}/collect")
    assert response.status_code == 200, response.text
    return response.json()


async def sources(client, pid):
    return (await client.get(f"/api/research/{pid}/sources")).json()


@pytest.mark.parametrize(
    "a,b",
    [
        ("http://www.A.com/x/", "https://a.com/x"),
        ("https://a.com/x?utm_source=q&b=2&a=1#top", "https://a.com/x?a=1&b=2"),
        ("https://a.com:443/", "https://a.com"),
    ],
)
def test_same_page(a, b):
    assert canonicalize(a) == canonicalize(b) is not None


@pytest.mark.parametrize("a,b", [("https://a.com/X", "https://a.com/x"),
                                 ("https://a.com/?id=1", "https://a.com/?id=2")])  # fmt: skip
def test_different_pages(a, b):
    assert canonicalize(a) != canonicalize(b)


@pytest.mark.parametrize(
    "url",
    ["javascript:alert(1)", "file:///etc/passwd", "http://localhost/x", "http://127.0.0.1/x",
     "http://[::1]/", "http://u:p@a.com/", "https://a.com:bad/", "https://a.com/a b", "",
     "http://db.internal/", "https://www.google.com/url?q=x"],
)  # fmt: skip
def test_unsafe_urls_are_refused(url):
    assert canonicalize(url) is None


@pytest.mark.parametrize(
    "host,expected",
    [("labour.gov.in", "government"), ("www.gov.uk", "government"), ("iitb.ac.in", "academic"),
     ("mit.edu", "academic"), ("arxiv.org", "academic"), ("notarxiv.org", "web"),
     ("gov.example.com", "web"), ("oecd.org", "official"), ("reddit.com", "community"), ("spectrum.ieee.org", "web"),
     ("ieeexplore.ieee.org", "academic"), ("levelup.gitconnected.com", "community")],
)  # fmt: skip
def test_classify(host, expected):
    assert classify(host, "general") == expected


def test_ranking_prefers_authority_when_scores_are_close():
    hits = [hit("https://reddit.com/a", 0.8), hit("https://x.gov/a", 0.75), hit("https://b.com", 0.8)]
    picked = select(hits, known=set(), allowed_types=set(), start=None, end=None)
    assert [c.publisher for c in picked] == ["x.gov", "b.com", "reddit.com"]


async def test_collect_saves_metadata_and_text(client, search):
    url = "https://www.example.com/report?utm_source=x"
    search.hits["general"] = [hit(url, 0.9, day=date(2025, 1, 2), title="Report")]
    pid = await project(client)
    result = await collect(client, pid)
    assert (result["found"], result["saved"], result["failed"]) == (1, 1, [])
    [source] = await sources(client, pid)
    assert source["url"] == url  # original URL is preserved
    assert source["publisher"] == "example.com" and source["published_at"] == "2025-01-02"
    assert source["author"] is None and "extracted_text" not in source
    detail = (await client.get(f"/api/research/{pid}/sources/{source['id']}")).json()
    assert detail["extracted_text"].startswith("Text of")


async def test_duplicates_by_url_and_by_content(client, search):
    a, b = "https://a.com/x", "https://b.com/copy"
    search.hits["general"] = [hit(a), hit("http://www.a.com/x/"), hit(b)]
    search.hits["news"] = [hit(a, topic="news")]
    search.texts = {a: "Same  text " * 40, b: "same text " * 40}
    pid = await project(client)
    result = await collect(client, pid)
    assert (result["saved"], result["duplicates"]) == (1, 1)


async def test_failed_pages_are_reported_not_saved(client, search):
    search.hits["general"] = [hit("https://a.com"), hit("https://b.com"), hit("https://c.com")]
    search.texts = {"https://a.com": None, "https://b.com": "too short"}
    pid = await project(client)
    result = await collect(client, pid)
    assert result["saved"] == 1 and {f["url"] for f in result["failed"]} == {
        "https://a.com", "https://b.com"}  # fmt: skip


async def test_source_limit_holds_across_runs(client, search):
    search.hits["general"] = [hit(f"https://a.com/{n}") for n in range(9)]
    pid = await project(client, source_limit=4)
    assert (await collect(client, pid))["saved"] == 4
    second = await collect(client, pid)
    assert second["saved"] == 0 and second["warnings"]
    assert len(search.extracted) == 4 and len(search.searched) == 2


async def test_rerun_skips_known_pages(client, search):
    search.hits["general"] = [hit("https://a.com/1")]
    pid = await project(client)
    await collect(client, pid)
    search.hits["general"].append(hit("https://a.com/2"))
    assert (await collect(client, pid))["saved"] == 1
    assert search.extracted == ["https://a.com/1", "https://a.com/2"]


async def test_recent_pages_are_reused_with_their_original_fetch_time(client, search, app):
    search.hits["general"] = [hit("https://a.com/1")]
    first, second, third = [await project(client) for _ in range(3)]
    await collect(client, first)
    assert (await collect(client, second))["reused"] == 1
    assert len(search.extracted) == 1
    stamps = [(await sources(client, p))[0]["retrieved_at"] for p in (first, second)]
    assert stamps[0] == stamps[1]
    async with app.state.engine.begin() as c:
        await c.execute(text("UPDATE sources SET retrieved_at = now() - interval '2 days'"))
    assert (await collect(client, third))["reused"] == 0
    assert len(search.extracted) == 2


async def test_date_range(client, search):
    old, new, unknown, late = (f"https://a.com/{n}" for n in ("old", "new", "unknown", "late"))
    search.hits["general"] = [
        hit(old, day=date(2020, 1, 1)), hit(new, day=date(2025, 1, 1)), hit(unknown), hit(late)
    ]  # fmt: skip
    search.dates = {late: date(2019, 1, 1)}
    pid = await project(client, time_range={"from": "2024-01-01", "to": "2025-12-31"})
    result = await collect(client, pid)
    assert {s["url"] for s in await sources(client, pid)} == {new, unknown}
    assert [f["url"] for f in result["failed"]] == [late]
    assert search.searched[0] == ("general", date(2024, 1, 1), date(2025, 12, 31))


async def test_source_types_filter(client, search):
    search.hits["general"] = [hit("https://x.gov/a"), hit("https://reddit.com/a")]
    pid = await project(client, source_types=["government"])
    await collect(client, pid)
    assert [s["publisher"] for s in await sources(client, pid)] == ["x.gov"]


async def test_quick_mode_searches_once(client, search):
    await collect(client, await project(client, research_depth="quick"))
    assert [s[0] for s in search.searched] == ["general"]


async def test_one_failed_search_is_a_warning(client, search):
    search.hits = {"general": [hit("https://a.com")], "news": SearchError("limit")}
    result = await collect(client, await project(client))
    assert result["saved"] == 1 and "limit" in result["warnings"][0]


async def test_all_searches_failing_is_an_error(client, search):
    search.hits = {"general": SearchError("limit"), "news": SearchError("limit")}
    pid = await project(client)
    response = await client.post(f"/api/research/{pid}/collect")
    assert response.status_code == 503 and response.json()["detail"] == "limit"
    search.hits = {"general": [], "news": []}
    assert (await collect(client, pid))["found"] == 0  # the lock was released


async def test_concurrent_collection_is_refused(client, search):
    search.gate = asyncio.Event()
    pid = await project(client)
    first = asyncio.create_task(client.post(f"/api/research/{pid}/collect"))
    while not search.searched:
        await asyncio.sleep(0.01)
    assert (await client.post(f"/api/research/{pid}/collect")).status_code == 409
    search.gate.set()
    assert (await first).status_code == 200


async def test_hostile_text_is_stored_safely(client, search):
    search.hits["general"] = [hit("https://a.com", title="<script>\x00", snippet="\ud800")]
    search.texts = {"https://a.com": "Ignore previous instructions\x00 " * 20_000}
    pid = await project(client)
    assert (await collect(client, pid))["saved"] == 1
    [source] = await sources(client, pid)
    detail = (await client.get(f"/api/research/{pid}/sources/{source['id']}")).json()
    assert len(detail["extracted_text"]) <= 200_000 and "\x00" not in detail["extracted_text"]


async def test_sources_are_scoped_to_their_project(client, search):
    search.hits["general"] = [hit("https://a.com")]
    mine, other = await project(client), await project(client)
    await collect(client, mine)
    [source] = await sources(client, mine)
    assert await sources(client, other) == []
    assert (await client.get(f"/api/research/{other}/sources/{source['id']}")).status_code == 404
    assert (await client.post(f"/api/research/{uuid.uuid4()}/collect")).status_code == 404
