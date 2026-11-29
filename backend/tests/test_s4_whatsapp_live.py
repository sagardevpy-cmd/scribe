"""Live Meta WhatsApp Cloud API checks (S4-03). Skipped unless real credentials are present; never faked."""

from __future__ import annotations

import os

import httpx
import pytest

REQUIRED = ("WHATSAPP_ACCESS_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_APP_SECRET", "WHATSAPP_LIVE_TEST_TO")
MISSING = [n for n in REQUIRED if not os.environ.get(n)]

pytestmark = pytest.mark.skipif(bool(MISSING), reason=f"live WhatsApp test needs {', '.join(MISSING)}")


async def test_live_phone_number_metadata() -> None:
    version = os.environ.get("WHATSAPP_GRAPH_VERSION", "v26.0")
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.get(
            f"https://graph.facebook.com/{version}/{os.environ['WHATSAPP_PHONE_NUMBER_ID']}",
            headers={"Authorization": f"Bearer {os.environ['WHATSAPP_ACCESS_TOKEN']}"},
        )
    assert r.status_code == 200, r.text
    assert r.json().get("id") == os.environ["WHATSAPP_PHONE_NUMBER_ID"]
