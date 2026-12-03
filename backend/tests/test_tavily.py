import json
from datetime import date

import httpx
import pytest
from tenacity import wait_none

from app.core.config import Settings
from app.tools.base import SearchError, SearchTransientError
from app.tools.tavily import TavilyProvider, parse_date, shorten


def provider(*outcomes, key="tvly-k"):
    calls, queue = [], list(outcomes)

    def handle(request):
        calls.append(request)
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    settings = Settings(_env_file=None, tavily_api_key=key)
    return TavilyProvider(settings, httpx.MockTransport(handle), wait_none()), calls


def ok(**data):
    return httpx.Response(200, json=data)


async def search(p, **kw):
    args = {"topic": "general", "limit": 50, "start": None, "end": None} | kw
    return await p.search("question", **args)


async def test_search_request_and_result():
    item = {"url": "https://a.com/x", "title": "T", "content": "C", "score": 0.8,
            "published_date": "Tue, 11 Mar 2025 17:00:00 GMT"}  # fmt: skip
    bad = [{"title": "no url"}, "junk", {"url": "https://b.com", "score": "high"}]
    p, calls = provider(ok(results=[item, *bad]))
    hits = await search(p, start=date(2025, 1, 1), end=date(2025, 12, 31))
    assert [h.url for h in hits] == ["https://a.com/x", "https://b.com"]
    assert hits[0].published_at == date(2025, 3, 11) and hits[1].score == 0
    body = json.loads(calls[0].content)
    assert (body["start_date"], body["end_date"]) == ("2025-01-01", "2025-12-31")
    assert body["max_results"] == 20
    assert calls[0].headers["authorization"] == "Bearer tvly-k"


async def test_extract_batches_and_ignores_unrequested_urls():
    urls = [f"https://a.com/{n}" for n in range(25)]
    p, calls = provider(
        ok(
            results=[
                {"url": urls[0], "raw_content": "x"},
                {"url": "https://evil", "raw_content": "y"},
            ]
        ),
        ok(results=[{"url": urls[24], "raw_content": "z", "published_date": "2025-01-02"}]),
    )
    result = await p.extract(urls)
    assert [len(json.loads(c.content)["urls"]) for c in calls] == [20, 5]
    assert result.pages == {urls[0]: "x", urls[24]: "z"}
    assert result.dates == {urls[24]: date(2025, 1, 2)}


async def test_later_batch_failure_keeps_earlier_pages():
    urls = [f"https://a.com/{n}" for n in range(25)]
    p, _ = provider(ok(results=[{"url": urls[0], "raw_content": "x"}]), httpx.Response(432))
    assert (await p.extract(urls)).pages == {urls[0]: "x"}


@pytest.mark.parametrize(
    "failure",
    [
        httpx.Response(429),
        httpx.Response(500),
        httpx.ConnectTimeout("x"),
        httpx.Response(200, text="nope"),
        httpx.Response(200, json=[]),
    ],
)
async def test_transient_failures_are_retried(failure):
    p, calls = provider(failure, ok(results=[]))
    assert await search(p) == [] and len(calls) == 2


async def test_retries_are_capped():
    p, calls = provider(*[httpx.Response(503) for _ in range(5)])
    with pytest.raises(SearchTransientError):
        await search(p)
    assert len(calls) == 3


@pytest.mark.parametrize("code", [400, 401, 422, 432, 433])
async def test_permanent_failures_are_not_retried(code):
    p, calls = provider(httpx.Response(code, text="secret"))
    with pytest.raises(SearchError) as caught:
        await search(p)
    assert len(calls) == 1 and "secret" not in str(caught.value)


async def test_long_rate_limit_is_not_waited_for():
    p, calls = provider(httpx.Response(429, headers={"retry-after": "3600"}))
    with pytest.raises(SearchError, match="3600"):
        await search(p)
    assert len(calls) == 1


async def test_no_key_sends_nothing():
    p, calls = provider(key="")
    with pytest.raises(SearchError, match="TAVILY_API_KEY"):
        await search(p)
    assert calls == []


def test_helpers():
    assert parse_date("junk") is None and parse_date(None) is None and parse_date(5) is None
    assert parse_date("2025-02-03T10:00:00Z") == date(2025, 2, 3)
    assert len(shorten("word " * 500)) <= 400
