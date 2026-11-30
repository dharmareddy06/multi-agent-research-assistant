from pydantic import BaseModel

from app.llm.base import LLMResult


class FakeProvider:
    """Returns canned responses so the app can run without an API key."""

    name = "fake"
    model = "fake"
    configured = True

    def __init__(self, responses: dict[str, dict] | None = None):
        self.responses = responses or {"LLMCheck": {"ok": True, "word": "ready"}}

    async def generate[T: BaseModel](
        self, *, system: str, prompt: str, schema: type[T]
    ) -> LLMResult[T]:
        data = schema.model_validate(self.responses[schema.__name__])
        return LLMResult(data, self.model, 0, 0)

    async def close(self) -> None:
        pass
