"""Password hashing port (argon2id) and password/email policy for email sign-in (D38)."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from functools import cached_property
from typing import Protocol

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

PASSWORD_MIN = 8
PASSWORD_MAX = 128
EMAIL_MAX = 254

_EMAIL = re.compile(
    r"^[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)


class PasswordHasherPort(Protocol):
    async def hash(self, password: str) -> str: ...

    async def verify(self, stored_hash: str | None, password: str) -> bool:
        """Constant-work check; a missing hash still runs a full dummy verification."""
        ...

    def needs_rehash(self, stored_hash: str) -> bool: ...


@dataclass
class Argon2Passwords:
    time_cost: int = 3
    memory_cost: int = 65536
    parallelism: int = 4

    @cached_property
    def _ph(self) -> PasswordHasher:
        return PasswordHasher(time_cost=self.time_cost, memory_cost=self.memory_cost, parallelism=self.parallelism)

    @cached_property
    def _dummy(self) -> str:
        return self._ph.hash("dummy-password-for-timing-equalisation")

    async def hash(self, password: str) -> str:
        return await asyncio.to_thread(self._ph.hash, password)

    def _verify_sync(self, stored_hash: str | None, password: str) -> bool:
        target = stored_hash or self._dummy
        try:
            ok = self._ph.verify(target, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            ok = False
        return ok and stored_hash is not None

    async def verify(self, stored_hash: str | None, password: str) -> bool:
        return await asyncio.to_thread(self._verify_sync, stored_hash, password)

    def needs_rehash(self, stored_hash: str) -> bool:
        try:
            return self._ph.check_needs_rehash(stored_hash)
        except InvalidHashError:
            return True


def normalize_email(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    email = raw.strip().lower()
    if len(email) > EMAIL_MAX or not _EMAIL.match(email) or len(email.split("@", 1)[0]) > 64:
        return None
    return email


def password_problem(password: object, email: str | None) -> str | None:
    if not isinstance(password, str):
        return "Enter a password."
    if len(password) < PASSWORD_MIN:
        return f"Use at least {PASSWORD_MIN} characters."
    if len(password) > PASSWORD_MAX:
        return f"Use at most {PASSWORD_MAX} characters."
    if not password.strip():
        return "A password cannot be only spaces."
    if email and password.strip().lower() == email:
        return "Do not use your email address as your password."
    return None


def mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"
