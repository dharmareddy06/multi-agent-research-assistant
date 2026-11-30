from types import SimpleNamespace
from typing import Literal

import groq
import httpx
import pytest
from groq.types.chat import ChatCompletion
from pydantic import BaseModel, Field
from tenacity import wait_none

from app.core.config import Settings
from app.llm.base import LLMError, LLMTransientError
from app.llm.groq import GroqProvider
from app.llm.schema import strict_schema

REQUEST = httpx.Request("POST", "https://api.groq.com")


class Answer(BaseModel):
    value: int = Field(1, ge=0)


def reply(text, finish="stop"):
    return ChatCompletion.model_validate(
        {
            "id": "x", "created": 1, "model": "m", "object": "chat.completion",
            "choices": [
                {"index": 0, "finish_reason": finish, "logprobs": None,
                 "message": {"role": "assistant", "content": text}}
            ],
            "usage": {"prompt_tokens": 7, "completion_tokens": 9, "total_tokens": 16},
        }
    )  # fmt: skip


def api_error(code, headers=None, body=None):
    response = httpx.Response(code, headers=headers, request=REQUEST)
    return groq.APIStatusError("secret", response=response, body=body)


class Completions:
    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def provider(completions):
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    settings = Settings(_env_file=None, groq_api_key="k", groq_model="m")
    return GroqProvider(settings, client=client, wait=wait_none())


async def run(completions):
    return await provider(completions).generate(system="s", prompt="p", schema=Answer)


async def test_structured_result_and_usage():
    completions = Completions(reply('{"value": 4}'))
    result = await run(completions)
    assert (result.data.value, result.input_tokens, result.output_tokens) == (4, 7, 9)
    call = completions.calls[0]
    spec = call["response_format"]["json_schema"]
    assert spec["strict"] is True and spec["schema"] == strict_schema(Answer)
    assert [m["role"] for m in call["messages"]] == ["system", "user"]


@pytest.mark.parametrize(
    "failure",
    [
        api_error(429),
        api_error(503),
        api_error(400, body={"error": {"code": "json_validate_failed"}}),
        api_error(400, body={"code": "json_validate_failed"}),
        groq.APIConnectionError(request=REQUEST),
        groq.APITimeoutError(REQUEST),
        reply("not json"),
        reply('{"value": -1}'),
        reply(None),
    ],
)
async def test_transient_failures_are_retried(failure):
    completions = Completions(failure, reply('{"value": 1}'))
    assert (await run(completions)).data.value == 1
    assert len(completions.calls) == 2


async def test_retries_are_capped():
    completions = Completions(*[api_error(429)] * 5)
    with pytest.raises(LLMTransientError):
        await run(completions)
    assert len(completions.calls) == 3


async def test_short_retry_after_is_honoured():
    llm = provider(Completions())
    error = LLMTransientError("x")
    error.retry_after = 12.0
    state = SimpleNamespace(outcome=SimpleNamespace(exception=lambda: error))
    assert llm._wait(state) == 12.0


@pytest.mark.parametrize(
    "failure",
    [
        api_error(400),
        api_error(401),
        api_error(404),
        api_error(413),
        api_error(429, headers={"retry-after": "3600"}),
        reply('{"val', "length"),
    ],
)
async def test_permanent_failures_are_not_retried(failure):
    completions = Completions(failure)
    with pytest.raises(LLMError) as caught:
        await run(completions)
    assert len(completions.calls) == 1
    assert "secret" not in str(caught.value)


async def test_missing_key():
    llm = GroqProvider(Settings(_env_file=None, groq_api_key=""))
    assert llm.configured is False
    with pytest.raises(LLMError, match="GROQ_API_KEY"):
        await llm.generate(system="s", prompt="p", schema=Answer)


def test_key_is_not_printed():
    assert "hunter2" not in repr(Settings(_env_file=None, groq_api_key="hunter2"))


def test_strict_schema():
    class Child(BaseModel):
        kind: Literal["only"]

    class Parent(BaseModel):
        title: str = Field("x", min_length=1)  # same name as a schema keyword
        child: Child | None = None
        children: list[Child] = []

    schema = strict_schema(Parent)
    assert schema["required"] == ["title", "child", "children"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["title"] == {"type": "string"}
    assert schema["$defs"]["Child"]["properties"]["kind"]["enum"] == ["only"]
    assert schema["$defs"]["Child"]["additionalProperties"] is False


def test_open_ended_dict_is_refused():
    class Bad(BaseModel):
        data: dict[str, str]

    with pytest.raises(TypeError):
        strict_schema(Bad)
