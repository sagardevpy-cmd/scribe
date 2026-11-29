"""Ports for external speech/model providers; adapters live in sarvam.py and agent.py, fakes in tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from app.voice.tools import ToolScope


class ProviderError(Exception):
    def __init__(
        self, provider: str, message: str, *, retryable: bool, status: int | None = None, code: str | None = None
    ):
        super().__init__(message)
        self.provider = provider
        self.retryable = retryable
        self.status = status
        self.code = code or ("provider_unavailable" if retryable else "provider_rejected")


@dataclass(frozen=True)
class Transcript:
    text: str
    provider: str
    model: str
    language_code: str | None
    language_probability: float | None
    request_id: str | None
    latency_ms: int
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TurnInput:
    workspace_id: str
    actor_user_id: str
    conversation_id: str
    source_id: str
    text: str
    reply_to_draft_id: str | None = None
    context: str = ""


@dataclass
class Interpretation:
    reply_text: str
    model: str
    latency_ms: int
    raw: dict[str, Any] = field(default_factory=dict)


class SpeechToText(Protocol):
    async def transcribe(self, wav: bytes, *, language_hint: str = "unknown") -> Transcript: ...


class Interpreter(Protocol):
    async def interpret(self, turn: TurnInput, tools: ToolScope) -> Interpretation: ...
