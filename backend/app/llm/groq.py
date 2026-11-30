import logging

import groq
from pydantic import BaseModel, ValidationError
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_random_exponential,
)

from app.core.config import Settings
from app.llm.base import LLMError, LLMResult, LLMTransientError
from app.llm.schema import strict_schema

log = logging.getLogger(__name__)

MAX_RETRY_AFTER = 60.0


class GroqProvider:
    name = "groq"

    def __init__(self, settings: Settings, client=None, wait=None):
        key = settings.groq_api_key.get_secret_value().strip()
        self.model = settings.groq_model
        self.configured = bool(key)
        self._max_attempts = settings.llm_max_attempts
        self._max_tokens = settings.llm_max_output_tokens
        self._effort = settings.groq_reasoning_effort
        self._backoff = wait or wait_random_exponential(multiplier=1, max=20)
        self._client = client
        if client is None and key:
            # max_retries=0: retries are handled here, not also inside the SDK.
            self._client = groq.AsyncGroq(
                api_key=key, timeout=settings.llm_timeout_seconds, max_retries=0
            )

    def _wait(self, retry_state) -> float:
        hint = getattr(retry_state.outcome.exception(), "retry_after", None)
        return max(hint or 0.0, self._backoff(retry_state))

    async def generate[T: BaseModel](
        self, *, system: str, prompt: str, schema: type[T]
    ) -> LLMResult[T]:
        if self._client is None:
            raise LLMError("No Groq API key. Add GROQ_API_KEY to .env, then restart the API.")
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(self._max_attempts),
            wait=self._wait,
            retry=retry_if_exception_type(LLMTransientError),
            reraise=True,
        ):
            with attempt:
                return await self._call(system, prompt, schema)
        raise AssertionError("unreachable")

    async def _call[T: BaseModel](
        self, system: str, prompt: str, schema: type[T]
    ) -> LLMResult[T]:
        try:
            response = await self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema.__name__,
                        "strict": True,
                        "schema": strict_schema(schema),
                    },
                },
                reasoning_effort=self._effort,
                max_completion_tokens=self._max_tokens,
            )
        except groq.APIStatusError as exc:
            # Provider text can echo the request, so only the status is logged.
            log.warning("groq error status=%s", exc.status_code)
            raise _translate(exc, self.model) from exc
        except groq.APIConnectionError as exc:  # includes timeouts
            raise LLMTransientError("Could not reach Groq.") from exc
        if not response.choices:
            raise LLMTransientError("Groq returned an empty answer.")
        choice = response.choices[0]
        if choice.finish_reason == "length":
            raise LLMError("Groq's answer was cut off. Raise LLM_MAX_OUTPUT_TOKENS.")
        try:
            data = schema.model_validate_json(choice.message.content or "")
        except ValidationError as exc:
            raise LLMTransientError("Groq returned data in the wrong format.") from exc
        usage = response.usage
        return LLMResult(
            data=data,
            model=self.model,
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,  # includes reasoning
        )

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()


def _translate(exc: groq.APIStatusError, model: str) -> LLMError:
    code = exc.status_code
    if code == 429:
        try:
            seconds = float(exc.response.headers.get("retry-after", ""))
        except ValueError:
            seconds = 0.0
        if seconds > MAX_RETRY_AFTER:
            # Usually a daily limit. Waiting here would only hang the request.
            return LLMError(f"Groq's usage limit was reached. Try again in {seconds:.0f} seconds.")
        error = LLMTransientError("Groq's rate limit was reached. Try again in a minute.")
        error.retry_after = seconds
        return error
    if code >= 500 or code in (408, 498):
        return LLMTransientError("Groq is temporarily unavailable.")
    if code in (401, 403):
        return LLMError("Groq rejected the API key. Check GROQ_API_KEY in .env.")
    if code == 404:
        return LLMError(f"Groq model {model!r} was not found. Check GROQ_MODEL in .env.")
    if code == 413:
        return LLMError("The request is too large for your Groq limit. Send less text at once.")
    body = exc.body if isinstance(exc.body, dict) else {}
    detail = body.get("error", body)
    if code == 400 and isinstance(detail, dict) and detail.get("code") == "json_validate_failed":
        return LLMTransientError("Groq returned data in the wrong format.")
    return LLMError(f"Groq rejected the request (HTTP {code}). Check GROQ_MODEL in .env.")
