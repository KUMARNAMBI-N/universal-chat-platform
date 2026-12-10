"""AI model & embedding provider abstractions (OpenAI-compatible / OpenRouter)."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, Protocol

ProviderKind = Literal["openai", "openrouter", "openai_compatible"]


@dataclass(frozen=True)
class ModelConfig:
    provider: ProviderKind
    model: str
    base_url: str
    temperature: float = 0.2
    max_tokens: int = 1024


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant", "tool"]
    content: str


@dataclass(frozen=True)
class LLMResponse:
    content: str
    model: str
    prompt_tokens: int
    completion_tokens: int


class LLMProvider(Protocol):
    async def complete(
        self,
        messages: list[ChatMessage],
        config: ModelConfig,
    ) -> LLMResponse: ...

    def stream(
        self,
        messages: list[ChatMessage],
        config: ModelConfig,
    ) -> AsyncIterator[str]: ...


class EmbeddingProvider(Protocol):
    async def embed_texts(self, texts: list[str], model: str) -> list[list[float]]: ...

    async def embed_query(self, text: str, model: str) -> list[float]: ...
