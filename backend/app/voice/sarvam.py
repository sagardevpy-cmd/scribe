"""Sarvam speech-to-text adapter (POST https://api.sarvam.ai/speech-to-text, model saaras:v4)."""

from __future__ import annotations

import time

import httpx

from app.voice.ports import ProviderError, Transcript

SARVAM_URL = "https://api.sarvam.ai/speech-to-text"
SARVAM_MODEL = "saaras:v4"


class SarvamSpeechToText:
    def __init__(
        self,
        api_key: str,
        *,
        model: str = SARVAM_MODEL,
        timeout: float = 30.0,
        url: str = SARVAM_URL,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._key = api_key
        self.model = model
        self.timeout = timeout
        self.url = url
        self._transport = transport

    async def transcribe(self, wav: bytes, *, language_hint: str = "unknown") -> Transcript:
        started = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self._transport) as client:
                resp = await client.post(
                    self.url,
                    headers={"api-subscription-key": self._key},
                    files={"file": ("note.wav", wav, "audio/wav")},
                    data={"model": self.model, "language_code": language_hint},
                )
        except httpx.TimeoutException as exc:
            raise ProviderError("sarvam", "Speech service timed out.", retryable=True) from exc
        except httpx.HTTPError as exc:
            message = f"Speech service unreachable ({type(exc).__name__})."
            raise ProviderError("sarvam", message, retryable=True) from exc
        latency = int((time.monotonic() - started) * 1000)
        if resp.status_code == 429 or resp.status_code >= 500:
            raise ProviderError(
                "sarvam", f"Speech service busy ({resp.status_code}).", retryable=True, status=resp.status_code
            )
        if resp.status_code in (401, 402, 403):
            raise ProviderError(
                "sarvam",
                f"Speech provider credentials/credits problem ({resp.status_code}); ask the administrator to check "
                "the Sarvam API key and account balance. The recording is kept.",
                retryable=False,
                status=resp.status_code,
                code="provider_unavailable",
            )
        if resp.status_code != 200:
            raise ProviderError(
                "sarvam",
                f"Speech service rejected the audio ({resp.status_code}). Please record again or type the entry.",
                retryable=False,
                status=resp.status_code,
                code="audio_rejected",
            )
        body = resp.json()
        text = body.get("transcript")
        if not isinstance(text, str):
            raise ProviderError("sarvam", "Speech service returned no transcript.", retryable=True)
        prob = body.get("language_probability")
        return Transcript(
            text=text.strip(),
            provider="sarvam",
            model=self.model,
            language_code=body.get("language_code"),
            language_probability=float(prob) if isinstance(prob, int | float) else None,
            request_id=body.get("request_id"),
            latency_ms=latency,
            raw={
                k: v
                for k, v in body.items()
                if k in ("request_id", "transcript", "language_code", "language_probability", "timestamps")
            },
        )
