from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel


class LLMError(Exception):
    """Message is safe to show to the user."""


class LLMTransientError(LLMError):
    """Worth retrying."""


@dataclass(frozen=True)
class LLMResult[T: BaseModel]:
    data: T
    model: str
    input_tokens: int
    output_tokens: int


class LLMProvider(Protocol):
    name: str
    model: str
    configured: bool

    async def generate[T: BaseModel](
        self, *, system: str, prompt: str, schema: type[T], max_tokens: int | None = None
    ) -> LLMResult[T]: ...

    async def close(self) -> None: ...
