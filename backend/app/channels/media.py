"""Bounded WhatsApp media retrieval: GET /{version}/{media_id} for a short-lived URL, then an authenticated,
size-limited download. Always called outside database transactions."""

from __future__ import annotations

import httpx

from app.config import Settings

MAX_MEDIA_BYTES = 16 * 1024 * 1024  # WhatsApp audio limit; the intake pipeline applies its own tighter bound


class MediaError(RuntimeError):
    pass


async def download_media(settings: Settings, media_id: str, transport: httpx.AsyncBaseTransport | None = None) -> bytes:
    if not settings.whatsapp_outbound_configured:
        raise MediaError("media download unavailable: WhatsApp access token not configured")
    if not media_id or len(media_id) > 200 or not media_id.replace("_", "").replace("-", "").isalnum():
        raise MediaError("invalid media id")
    headers = {"Authorization": f"Bearer {settings.whatsapp_access_token.get_secret_value()}"}
    base = f"{settings.whatsapp_graph_base_url.rstrip('/')}/{settings.whatsapp_graph_version}"
    try:
        async with httpx.AsyncClient(
            transport=transport, timeout=settings.whatsapp_send_timeout_seconds, follow_redirects=False
        ) as client:
            meta = await client.get(f"{base}/{media_id}", headers=headers)
            if meta.status_code != 200:
                raise MediaError(f"media lookup failed ({meta.status_code})")
            info = meta.json()
            url = info.get("url")
            declared = int(info.get("file_size") or 0)
            if not isinstance(url, str) or not url.startswith("https://"):
                raise MediaError("media lookup returned no https url")
            if declared > MAX_MEDIA_BYTES:
                raise MediaError("media too large")
            chunks: list[bytes] = []
            size = 0
            async with client.stream("GET", url, headers=headers) as resp:
                if resp.status_code != 200:
                    raise MediaError(f"media download failed ({resp.status_code})")
                async for chunk in resp.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_MEDIA_BYTES:
                        raise MediaError("media too large")
                    chunks.append(chunk)
    except httpx.HTTPError as exc:
        raise MediaError(f"media download error: {type(exc).__name__}") from exc
    except ValueError as exc:
        raise MediaError("media lookup returned invalid JSON") from exc
    data = b"".join(chunks)
    if not data:
        raise MediaError("empty media")
    return data
