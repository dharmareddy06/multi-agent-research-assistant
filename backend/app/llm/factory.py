from app.core.config import Settings
from app.llm.base import LLMProvider
from app.llm.fake import FakeProvider
from app.llm.groq import GroqProvider


def make_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "fake":
        return FakeProvider()
    return GroqProvider(settings)
