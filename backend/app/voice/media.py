"""Audio byte sniffing and bounded FFmpeg normalisation to 16 kHz mono PCM WAV."""

from __future__ import annotations

import asyncio
import contextlib
import io
import os
import shutil
import tempfile
import wave
from dataclasses import dataclass

MAX_AUDIO_BYTES = 2 * 1024 * 1024
MAX_DURATION_MS = 30_000
FFMPEG_TIMEOUT_SECONDS = 20
TARGET_RATE = 16_000

SUPPORTED_MIME = ("audio/webm", "audio/ogg", "audio/mp4", "audio/wav", "audio/mpeg", "audio/aac")


def sniff_audio(data: bytes) -> str | None:
    """Identify the container from magic bytes; the client-declared type is never trusted."""
    head = data[:64]
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "audio/webm"
    if head.startswith(b"OggS"):
        return "audio/ogg"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav"
    if head[4:8] == b"ftyp":
        return "audio/mp4"
    if head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        if len(head) > 1 and head[0] == 0xFF and (head[1] & 0xF6) == 0xF0:
            return "audio/aac"
        return "audio/mpeg"
    return None


class MediaError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


@dataclass(frozen=True)
class NormalisedAudio:
    wav: bytes
    duration_ms: int
    converted: bool


def _wav_info(data: bytes) -> tuple[int, int, int, int] | None:
    try:
        with wave.open(io.BytesIO(data)) as w:
            return w.getnchannels(), w.getframerate(), w.getsampwidth(), w.getnframes()
    except (wave.Error, EOFError):
        return None


def wav_duration_ms(data: bytes) -> int | None:
    info = _wav_info(data)
    if info is None or info[1] == 0:
        return None
    return int(info[3] * 1000 / info[1])


def find_ffmpeg(configured: str = "") -> str | None:
    if configured:
        return configured
    found = shutil.which("ffmpeg")
    if found:
        return found
    with contextlib.suppress(Exception):
        import imageio_ffmpeg  # type: ignore[import-untyped]

        return imageio_ffmpeg.get_ffmpeg_exe()
    return None


def _limit_resources() -> None:  # pragma: no cover - runs in the child process
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (FFMPEG_TIMEOUT_SECONDS + 5, FFMPEG_TIMEOUT_SECONDS + 5))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024 * 1024, 64 * 1024 * 1024))


def _write(path: str, data: bytes) -> None:
    with open(path, "wb") as fh:
        fh.write(data)


def _read(path: str) -> bytes | None:
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


async def normalise(data: bytes, mime: str, ffmpeg: str | None) -> NormalisedAudio:
    info = _wav_info(data) if mime == "audio/wav" else None
    if info is not None and info[0] == 1 and info[1] == TARGET_RATE and info[2] == 2:
        return NormalisedAudio(wav=data, duration_ms=int(info[3] * 1000 / info[1]), converted=False)
    if not ffmpeg:
        raise MediaError("ffmpeg_unavailable", "Audio conversion is not available on this server.", retryable=True)
    with tempfile.TemporaryDirectory(prefix="ts-audio-") as tmp:
        src = os.path.join(tmp, "input")
        dst = os.path.join(tmp, "output.wav")
        await asyncio.to_thread(_write, src, data)
        args = [
            ffmpeg,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            src,
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(TARGET_RATE),
            "-sample_fmt",
            "s16",
            "-t",
            "600",
            "-f",
            "wav",
            dst,
        ]
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            preexec_fn=_limit_resources if os.name == "posix" else None,
        )
        try:
            await asyncio.wait_for(proc.communicate(), timeout=FFMPEG_TIMEOUT_SECONDS)
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise MediaError("media_timeout", "Audio conversion took too long.", retryable=True) from exc
        wav = await asyncio.to_thread(_read, dst) if proc.returncode == 0 else None
        if not wav:
            raise MediaError("media_unreadable", "This audio could not be read. Please record it again.")
    duration = wav_duration_ms(wav)
    if duration is None:
        raise MediaError("media_unreadable", "This audio could not be read. Please record it again.")
    return NormalisedAudio(wav=wav, duration_ms=duration, converted=True)
