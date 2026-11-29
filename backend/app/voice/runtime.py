"""Provider wiring for the voice pipeline. Tests install labelled fakes through `override_providers`."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from app.config import Settings
from app.voice.media import find_ffmpeg
from app.voice.ports import Interpreter, SpeechToText


@dataclass
class Providers:
    stt: SpeechToText | None
    interpreter: Interpreter | None
    ffmpeg: str | None


_override: Providers | None = None
_cache: dict[int, Providers] = {}


def get_providers(settings: Settings) -> Providers:
    if _override is not None:
        return _override
    key = id(settings)
    if key not in _cache:
        stt: SpeechToText | None = None
        interpreter: Interpreter | None = None
        if settings.sarvam_api_key.get_secret_value():
            from app.voice.sarvam import SarvamSpeechToText

            stt = SarvamSpeechToText(
                settings.sarvam_api_key.get_secret_value(),
                model=settings.sarvam_stt_model,
                timeout=settings.sarvam_timeout_seconds,
            )
        if settings.gemini_api_key.get_secret_value():
            from app.voice.agent import AdkGeminiInterpreter

            interpreter = AdkGeminiInterpreter(
                settings.gemini_api_key.get_secret_value(),
                settings.database_url,
                model=settings.gemini_model,
                timeout=settings.gemini_timeout_seconds,
                thinking_level=settings.gemini_thinking_level,
            )
        _cache[key] = Providers(stt=stt, interpreter=interpreter, ffmpeg=find_ffmpeg(settings.ffmpeg_path))
    return _cache[key]


@contextmanager
def override_providers(providers: Providers) -> Iterator[Providers]:
    global _override
    previous = _override
    _override = providers
    try:
        yield providers
    finally:
        _override = previous
