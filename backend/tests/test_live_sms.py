"""Live Twilio Verify check. Runs only when real credentials and a verified trial recipient are provided:
TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_VERIFY_SERVICE_SID, LIVE_SMS_TEST_PHONE."""

from __future__ import annotations

import os

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.sms import TwilioVerifyAdapter

REQUIRED = ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_VERIFY_SERVICE_SID", "LIVE_SMS_TEST_PHONE")


@pytest.mark.skipif(not all(os.environ.get(k) for k in REQUIRED), reason="live SMS credentials not provided")
async def test_live_twilio_verify_send_and_reject_wrong_code() -> None:
    settings = Settings(
        sms_otp_provider="twilio",
        twilio_account_sid=os.environ["TWILIO_ACCOUNT_SID"],
        twilio_auth_token=SecretStr(os.environ["TWILIO_AUTH_TOKEN"]),
        twilio_verify_service_sid=os.environ["TWILIO_VERIFY_SERVICE_SID"],
    )
    adapter = TwilioVerifyAdapter(settings)
    phone = os.environ["LIVE_SMS_TEST_PHONE"]
    await adapter.send(phone, None)
    assert await adapter.check(phone, "000000") is False
