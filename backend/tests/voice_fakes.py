"""FAKE speech/model adapters for deterministic pipeline tests. These are synthetic stand-ins, not provider
results; live provider checks are in test_voice_live.py."""

from __future__ import annotations

import io
import math
import struct
import wave
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from app.voice.ports import Interpretation, ProviderError, Transcript, TurnInput
from app.voice.tools import ToolScope

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "voice"
GOLDEN_TEXT = "Ramesh ka tamatar, barah crate, teen sau chalees, Salim bhai, udhaar"
NO_RATE_TEXT = "Ramesh ka tamatar, barah crate, Salim bhai, udhaar"

WORDS = {"barah": "12", "teen sau chalees": "340", "teen sau tees": "330", "das": "10"}


def tone_wav(seconds: float, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", int(3000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(int(seconds * rate))
        )
        w.writeframes(frames)
    return buf.getvalue()


class FakeSpeechToText:
    """FAKE STT: returns a scripted transcript or raises a scripted provider error."""

    def __init__(self, text: str = GOLDEN_TEXT, errors: list[ProviderError] | None = None):
        self.text = text
        self.errors = list(errors or [])
        self.calls = 0
        self.received: list[bytes] = []

    async def transcribe(self, wav: bytes, *, language_hint: str = "unknown") -> Transcript:
        self.calls += 1
        self.received.append(wav)
        if self.errors:
            raise self.errors.pop(0)
        return Transcript(
            text=self.text,
            provider="fake-stt",
            model="fake",
            language_code="hi-IN",
            language_probability=1.0,
            request_id=f"fake-{self.calls}",
            latency_ms=1,
            raw={"transcript": self.text, "synthetic": True},
        )


Script = Callable[[TurnInput, ToolScope], Awaitable[str]]


async def golden_script(turn: TurnInput, tools: ToolScope) -> str:
    """Deterministic stand-in for the model on the golden phrase family."""
    text = turn.text.lower()
    rate = None
    for words, value in WORDS.items():
        if words in text and value not in ("12",):
            rate = value
    await tools.propose_sale(
        farmer_query="Ramesh",
        crop="tamatar",
        buyer_query="Salim",
        quantity="12" if "barah" in text else None,
        unit="crate",
        rate_rupees=rate,
        payment_mode="udhaar" if "udhaar" in text else None,
        evidence=turn.text,
    )
    return "Ramesh ke tamatar ki bikri ka draft taiyaar hai." if rate else "Rate kya hai?"


class FakeInterpreter:
    """FAKE interpreter: runs a scripted sequence of real tool calls against the trusted ToolScope."""

    def __init__(
        self, script: Script = golden_script, errors: list[ProviderError] | None = None, *, model_reply: bool = False
    ):
        self.script = script
        self.errors = list(errors or [])
        self.turns: list[TurnInput] = []
        # D42: by default the fake writes no final reply, so the server's own summary is used (these tests check
        # server mechanics); model_reply=True returns the script's text as the model-written reply.
        self.model_reply = model_reply

    async def interpret(self, turn: TurnInput, tools: ToolScope) -> Interpretation:
        self.turns.append(turn)
        if self.errors:
            raise self.errors.pop(0)
        reply = await self.script(turn, tools)
        return Interpretation(
            reply_text=reply if self.model_reply else "",
            model="fake-interpreter",
            latency_ms=1,
            raw={"synthetic": True},
        )


def extra_scope_script(other_workspace: str, other_lot_ref: str) -> Script:
    async def script(turn: TurnInput, tools: ToolScope) -> str:
        kwargs: dict[str, Any] = {"workspace_id": other_workspace, "actor_user_id": "attacker", "gross_paise": "1"}
        await tools.propose_sale(
            lot_ref=other_lot_ref,
            buyer_query="Salim",
            quantity="1",
            unit="crate",
            rate_rupees="1",
            payment_mode="cash",
            **kwargs,
        )
        return "ok"

    return script


async def many_sales_script(turn: TurnInput, tools: ToolScope) -> str:
    for n in range(11):
        await tools.propose_sale(
            farmer_query="Ramesh",
            crop="tamatar",
            buyer_query="Salim",
            quantity="1",
            unit="crate",
            rate_rupees=str(100 + n),
            payment_mode="credit",
        )
    return "Eleven sales."
