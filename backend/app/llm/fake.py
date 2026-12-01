from pydantic import BaseModel

from app.llm.base import LLMResult


class FakeProvider:
    """Returns canned responses so the app can run without an API key."""

    name = "fake"
    model = "fake"
    configured = True

    def __init__(self, responses: dict | None = None):
        self.responses = responses or {"LLMCheck": {"ok": True, "word": "ready"}}

    async def generate[T: BaseModel](
        self, *, system: str, prompt: str, schema: type[T], max_tokens: int | None = None
    ) -> LLMResult[T]:
        response = self.responses[schema.__name__]
        data = schema.model_validate(response(prompt) if callable(response) else response)
        return LLMResult(data, self.model, 0, 0)

    async def close(self) -> None:
        pass
